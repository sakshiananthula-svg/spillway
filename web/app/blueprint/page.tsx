import { Card, Code, PageHead, Pre } from "@/components/ui";
import { PROJECT, TEAM } from "@/lib/project";

const RESOURCES = [
  ["SQS queue", "spillway-jobs", "Standard queue · VisibilityTimeout 60 s · ReceiveMessageWaitTimeSeconds 20 · RedrivePolicy maxReceiveCount 4 → DLQ · SSE-SQS encryption"],
  ["SQS DLQ", "spillway-jobs-dlq", "MessageRetentionPeriod 14 days · RedriveAllowPolicy: only spillway-jobs · CloudWatch alarm when > 0"],
  ["DynamoDB", "spillway-jobs", "PK job_id · GSI status-created_at · GSI batch_id-created_at · TTL on ttl · on-demand · PITR"],
  ["Lambda", "spillway-worker", "Python 3.12 · timeout 50 s (< visibility 60 s) · SQS trigger BatchSize 5 · ReportBatchItemFailures · MaximumConcurrency 10"],
  ["EC2", "spillway-api", "t3.micro · Amazon Linux 2023 · systemd service on port 80 · IMDSv2 required · SSM access, no SSH key"],
  ["IAM role", "spillway-api-role", "sqs:SendMessage/GetQueueAttributes/SetQueueAttributes/ChangeMessageVisibility on the queue, Receive/Delete/Send on the DLQ, DynamoDB read/write on the table"],
  ["IAM role", "spillway-worker-role", "sqs:ReceiveMessage/DeleteMessage/ChangeMessageVisibility/GetQueueAttributes on the queue, SendMessage on the DLQ, GetItem/PutItem on the table, CloudWatch Logs"],
];

const API = [
  ["POST", "/api/jobs", "Submit. Body {type, payload, delay_s?}. Header Idempotency-Key. 202 + {job_id, tracking_url}; 200 with the same job if the key was seen."],
  ["GET", "/api/jobs/{id}", "Status, attempts, timings, last error, result, full history."],
  ["GET", "/api/jobs?status=&limit=", "List jobs (status GSI)."],
  ["GET", "/api/stats", "Queue depth, job counts, workers, latency percentiles."],
  ["GET", "/api/dlq", "DLQ messages joined with their job records."],
  ["POST", "/api/dlq/redrive · /api/dlq/discard", "Triage actions (admin)."],
  ["GET/PUT", "/api/settings", "Read / tune visibility, retries, pool size (admin)."],
  ["POST", "/api/loadtests", "Start a synthetic burst (admin)."],
];

const WORKER_POLICY = `{
  "Version": "2012-10-17",
  "Statement": [
    { "Sid": "ConsumeMainQueue", "Effect": "Allow",
      "Action": ["sqs:ReceiveMessage", "sqs:DeleteMessage",
                 "sqs:ChangeMessageVisibility", "sqs:GetQueueAttributes"],
      "Resource": "arn:aws:sqs:REGION:ACCOUNT:spillway-jobs" },
    { "Sid": "PermanentErrorsToDlq", "Effect": "Allow",
      "Action": "sqs:SendMessage",
      "Resource": "arn:aws:sqs:REGION:ACCOUNT:spillway-jobs-dlq" },
    { "Sid": "JobTable", "Effect": "Allow",
      "Action": ["dynamodb:GetItem", "dynamodb:PutItem"],
      "Resource": "arn:aws:dynamodb:REGION:ACCOUNT:table/spillway-jobs" }
  ]
}`;

const MESSAGE = `{
  "job_id": "3f6c2a1e-8d1b-4b7a-9a52-0c4f1e2d7b10",
  "type": "thumbnail",
  "submitted_at": 1766391234.52
}`;

const ITEM = `{
  "job_id": "3f6c2a1e-…",            // partition key
  "status": "SUCCEEDED",              // GSI status-created_at
  "created_at": 1766391234.52,
  "version": 4,                       // optimistic lock
  "ttl": 1766996034,                  // auto-delete after 7 days
  "doc": "{ type, payload, attempts, worker_id, lease_until,
           queue_wait_ms, duration_ms, total_ms, last_error,
           dead_letter_reason, result, history[] }"
}`;

export default function Blueprint() {
  return (
    <>
      <PageHead kicker="Blueprint" title="AWS resources, contract and least-privilege IAM">
        Everything in <Code>infra/cloudformation.yaml</Code>, the API contract the dashboard uses, and what each role may do.
      </PageHead>
      <div className="mx-auto mt-8 grid max-w-7xl gap-6 px-6">
        <Card title="AWS resources">
          <table className="w-full text-sm">
            <tbody>
              {RESOURCES.map(([k, n, d]) => (
                <tr key={n + k} className="border-t border-line/60 first:border-0">
                  <td className="py-3 pr-4 font-mono text-xs text-water">{k}</td>
                  <td className="pr-4 font-mono text-xs">{n}</td>
                  <td className="text-mist">{d}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
        <div className="grid gap-6 lg:grid-cols-2">
          <Card title="API contract">
            <table className="w-full text-sm">
              <tbody>
                {API.map(([m, p, d]) => (
                  <tr key={p} className="border-t border-line/60 first:border-0 align-top">
                    <td className="py-2 pr-3 font-mono text-xs text-tide">{m}</td>
                    <td className="pr-3 font-mono text-xs">{p}</td>
                    <td className="text-xs text-mist">{d}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>
          <Card title="Worker role policy (least privilege)"><Pre>{WORKER_POLICY}</Pre></Card>
          <Card title="SQS message (small on purpose)">
            <Pre>{MESSAGE}</Pre>
            <p className="mt-3 text-sm text-mist">The message carries only the id. The payload lives in DynamoDB, so messages stay far under the 256 KB limit and the job record is the single source of truth.</p>
          </Card>
          <Card title="DynamoDB job item"><Pre>{ITEM}</Pre></Card>
        </div>
        <Card title="Team">
          <div className="grid gap-4 md:grid-cols-5">
            {TEAM.map((m) => (
              <div key={m.name} className="rounded-xl border border-line bg-deep/60 p-4">
                <div className="font-semibold">{m.name}</div>
                <div className="font-mono text-xs text-water">{m.role}</div>
                <p className="mt-2 text-xs text-mist">{m.owns}</p>
              </div>
            ))}
          </div>
          <p className="mt-4 text-xs text-mist">{PROJECT.college}</p>
        </Card>
      </div>
    </>
  );
}
