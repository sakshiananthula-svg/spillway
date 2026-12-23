# Spillway: Elastic Asynchronous Task Execution & Dead-Letter Queue Orchestrator

**Project 12** · Amazon SQS · Amazon DynamoDB · AWS Lambda · Amazon EC2 · AWS IAM

Clients submit work and get **202 Accepted** with a tracking id in milliseconds. **SQS** buffers the burst
durably, **idempotent workers** (Lambda, or an elastic EC2 pool running the same code) drain it, every job's
lifecycle is tracked in **DynamoDB**, and anything that keeps failing is isolated in a **dead-letter queue**
for triage and redrive. A live dashboard shows all of it, and a burst load tester proves the queue drains.

> The name: a dam's reservoir absorbs a flood (the queue), turbines work through it (the workers),
> and the spillway carries off what the dam can't handle (the DLQ).

---

## Problem statement

Long-running or unpredictable batch jobs, run inside a web request, exhaust request timeouts and starve the
threads interactive users need. Reliable distributed execution needs **durable queue buffering**,
**visibility-timeout tuning** and **isolated failure triage**.

## Objectives → where they live

| # | Objective | Implementation | See it |
|---|-----------|----------------|--------|
| 1 | Async submission contract returning tracking IDs | `POST /api/jobs` → `202` + `job_id` + `Location`; `Idempotency-Key` header | Console |
| 2 | Buffer bursty workloads durably in SQS | Standard queue, long polling, small id-only messages | Load test |
| 3 | Stateless, idempotent Lambda workers | `lambda/handler.py` + `spillway/worker.py`: conditional claim, lease, one result | Console |
| 4 | Tune visibility timeouts, retries, DLQ isolation | Live tuning, exponential backoff via `ChangeMessageVisibility`, redrive policy, permanent-error routing | Tuning, Dead letters |
| 5 | Track lifecycle, duration, failure reasons | DynamoDB job record: status, attempts, queue wait, run time, end-to-end, history, reasons | Console (job drawer) |
| 6 | Synthetic burst load tests | Dashboard load tester + `loadtest/burst.py` over real HTTP | Load test |

---

## Run it on your laptop (no AWS needed)

Local mode uses built-in stand-ins for SQS and DynamoDB (one SQLite file) that copy the behaviour that matters:
visibility timeout, receive counts, delays, long polling, redrive to the DLQ, and conditional writes.

```bash
cd spillway
python3 -m spillway.api                 # Python 3.9+, standard library only
# open http://localhost:8080
```

The built website is already in `web/out`. To change the website:

```bash
cd web
npm install
npm run dev            # http://localhost:3000, forwards /api to the Python API on :8080
npm run build          # writes web/out, which the API serves
```

### A two-minute demo
1. **Console** → submit a `thumbnail` job: note the instant `HTTP 202` and watch the drawer go QUEUED → RUNNING → SUCCEEDED.
2. Submit `email` twice with the same **Idempotency-Key**: the second reply is `200` with the same `job_id`.
3. Submit `flaky` (fail_rate 0.6): the event stream shows retries with growing backoff.
4. Submit `poison`: after 4 deliveries it lands in the **DLQ** (redrive policy). Submit `invalid`: it goes there at once (permanent error).
5. **Load test** → *Flash burst*: backlog spikes to ~300, workers scale out to 8, the queue drains; read drain time and p95.
6. **Dead letters** → open a message, see every attempt and the reason, then **Redrive** or **Discard**.
7. **Tuning** → set heartbeat 0 and visibility 5 s, submit `slow`: it is delivered twice, and the lease makes sure only one result is recorded.

---

## How it works

```
client ──POST /api/jobs──▶ API (EC2) ──PutItem (QUEUED)──▶ DynamoDB  spillway-jobs
                              │                                ▲
                              └──SendMessage {job_id}──▶ SQS spillway-jobs
                                                          │  visibility timeout, long poll
                                     ┌────────────────────┘
                                     ▼
                       Lambda workers (or EC2 elastic pool)
                       1 claim  : conditional write  QUEUED|RETRYING → RUNNING (lease)
                       2 run    : job handler
                       3 record : conditional write  RUNNING(mine) → SUCCEEDED, delete message
                         transient error → RETRYING, ChangeMessageVisibility(backoff)
                         receives ≥ maxReceiveCount → redrive policy → SQS spillway-jobs-dlq
                         permanent error → SendMessage to DLQ now, no retries
```

**Idempotency, three times**
- *Submission*: `Idempotency-Key` is a put-if-absent item; the same key always returns the same job.
- *Execution*: a worker can only claim a job that is QUEUED/RETRYING, or RUNNING with an expired lease. Finished jobs are never run again; duplicate deliveries are acknowledged and counted.
- *Completion*: the result is written only if this worker and this attempt still hold the lease.

**Retries**: `delay = random(0.5..1) × min(cap, base × 2^(attempt−1))`, applied with `ChangeMessageVisibility`,
so the message simply reappears later. After `maxReceiveCount` deliveries SQS moves it to the DLQ.

**Visibility heartbeat**: while a long job runs, the EC2/local worker extends the message visibility and the
job lease every `visibility/2` seconds. On Lambda the function timeout (50 s) is kept below the visibility
timeout (60 s) instead.

**Elasticity**: the EC2/local pool runs `ceil(backlog / backlog_per_worker)` workers, within min/max, every
second. On Lambda the SQS event source mapping scales automatically up to `MaximumConcurrency`.

### Job types (stand-ins for real batch work)
| type | behaviour |
|------|-----------|
| `thumbnail` | 0.2-0.8 s, returns thumbnail size |
| `report` | CPU work + 0.5-1.5 s |
| `email` | fast |
| `flaky` | fails transiently with probability `fail_rate` |
| `slow` | sleeps `seconds` (default 15): longer than the visibility timeout |
| `poison` | always fails transiently → DLQ after max receives |
| `invalid` | permanent error → DLQ immediately |

---

## API

| Method | Path | Notes |
|--------|------|-------|
| POST | `/api/jobs` | body `{type, payload, delay_s?}`, header `Idempotency-Key`. `202` new, `200` repeat key, `429` rate limit |
| GET | `/api/jobs/{id}` | full record and history |
| GET | `/api/jobs?status=&limit=&batch_id=` | list |
| GET | `/api/stats` · `/api/metrics` · `/api/events` | dashboard feeds |
| GET | `/api/dlq` | DLQ messages joined with job records |
| POST | `/api/dlq/redrive` `{handles}` or `{all:true}` · `/api/dlq/discard` `{handles}` | admin |
| GET / PUT | `/api/settings` | admin for PUT; in AWS mode also calls `SetQueueAttributes` |
| POST / GET | `/api/loadtests` · `/api/loadtests/{id}` | admin to start |
| POST | `/api/admin/reset` | local mode only |

Admin calls need `X-Admin-Token` when the API is started with `SPILLWAY_ADMIN_TOKEN` (always set on AWS).
Submissions are public but rate limited per IP. Payloads are capped at 64 KB; messages carry only the job id.

```bash
curl -s -X POST localhost:8080/api/jobs -H 'Content-Type: application/json' \
     -H 'Idempotency-Key: order-1042' -d '{"type":"report","payload":{"rows":50000}}'
# {"job_id": "…", "status": "QUEUED", "created": true, "tracking_url": "/api/jobs/…"}
```

---

## Tests

```bash
pip install -r requirements-dev.txt     # boto3, moto, cfn-lint (only for the AWS tests)
tests/run-tests.sh                       # 29 tests
cfn-lint infra/cloudformation.yaml
python3 loadtest/burst.py --jobs 300 --concurrency 40     # real HTTP burst; results in loadtest/results/
```

- `test_worker_local.py`: success, retries + backoff, poison → DLQ via redrive policy, permanent errors,
  duplicate delivery, concurrent claims, slow job without heartbeat (one result), redrive, discard, queue semantics.
- `test_api.py`: 202 contract, Idempotency-Key, validation, security headers, DLQ over HTTP, admin token, rate limit, burst drain.
- `test_aws_moto.py`: the **real boto3 code** against moto's SQS/DynamoDB, including `SetQueueAttributes`
  and the **Lambda handler's partial batch failures**.

---

## Deploy to AWS (later)

Everything is in `infra/`. Step by step: **[docs/DEPLOY-AWS.md](docs/DEPLOY-AWS.md)**. Short version, in CloudShell:

```bash
CODE_BUCKET=spillway-code-<yourname> ADMIN_TOKEN='<12+ char secret>' infra/scripts/deploy.sh
```

| Resource | Name | Key settings |
|----------|------|--------------|
| SQS | `spillway-jobs` | visibility 60 s, long poll 20 s, redrive → DLQ after 4, SSE, TLS-only |
| SQS | `spillway-jobs-dlq` | 14-day retention, CloudWatch alarm when not empty |
| DynamoDB | `spillway-jobs` | on-demand, GSIs `status-created_at` + `batch_id-created_at`, TTL, PITR |
| Lambda | `spillway-worker` | Python 3.12, 50 s timeout, batch 5, ReportBatchItemFailures, max concurrency 10 |
| EC2 | `spillway-api` | t3.micro, port 80 only, IMDSv2, encrypted gp3, Session Manager instead of SSH |
| IAM | `spillway-api-role`, `spillway-worker-role` | least privilege, see `infra/iam/` |

`infra/scripts/teardown.sh` deletes it all.

---

## Project layout

```
spillway/            Python package (stdlib; boto3 only in aws mode)
  api.py             HTTP API + static site
  service.py         submit, track, DLQ triage, settings, metrics, load tests
  worker.py          idempotent message processing (shared by Lambda and EC2)
  runner.py          elastic worker pool + autoscaler
  pool_main.py       run only the pool (worker EC2)
  jobs.py            job types, transient vs permanent errors
  backends/          local.py (SQLite SQS/DynamoDB stand-ins) · aws.py (boto3) · conditions.py
lambda/handler.py    SQS → Lambda entry point (partial batch responses)
web/                 Next.js 16 dashboard (static export in web/out)
infra/               CloudFormation, IAM JSON, systemd units, package/deploy/teardown scripts
loadtest/burst.py    HTTP burst load tester
tests/               unit, API and moto-based AWS tests
config.json          local defaults (env vars SPILLWAY_* override)
```

Team names and roles are in `web/lib/project.ts` (shown on the Blueprint page). Edit them before you present.
