#!/usr/bin/env python3
"""Synthetic burst load test over real HTTP (works against local or AWS).

    python3 loadtest/burst.py --url http://localhost:8080 --jobs 500 --concurrency 50
    python3 loadtest/burst.py --url http://<ec2-dns> --jobs 1000 --mix email=70,thumbnail=30

It fires the jobs as fast as the client threads allow, records how long each
202 took, then polls until every job is finished and prints drain time,
throughput, latency percentiles and DLQ counts. Results go to loadtest/results/.
"""
import argparse
import json
import random
import statistics
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

TERMINAL = {"SUCCEEDED", "DEAD_LETTERED", "DISCARDED"}


def req(url, method="GET", body=None):
    r = urllib.request.Request(url, data=json.dumps(body).encode() if body else None, method=method,
                               headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(r, timeout=30) as resp:
        return resp.status, json.loads(resp.read())


def pct(v, p):
    if not v:
        return None
    v = sorted(v)
    return round(v[min(len(v) - 1, int(len(v) * p / 100))], 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:8080")
    ap.add_argument("--jobs", type=int, default=300)
    ap.add_argument("--concurrency", type=int, default=40)
    ap.add_argument("--mix", default="thumbnail=40,email=30,report=15,flaky=12,poison=3")
    ap.add_argument("--timeout", type=int, default=900)
    a = ap.parse_args()
    mix = {k: float(v) for k, v in (p.split("=") for p in a.mix.split(","))}
    types, weights = list(mix), list(mix.values())

    throttled = [0]

    def submit(i):
        t = random.choices(types, weights)[0]
        for attempt in range(20):
            t0 = time.perf_counter()
            try:
                code, body = req(a.url + "/api/jobs", "POST", {"type": t, "payload": {"seq": i}})
                return code, (time.perf_counter() - t0) * 1000, body["job_id"], t
            except urllib.error.HTTPError as e:
                if e.code != 429:
                    raise
                throttled[0] += 1  # API rate limit: back off and try again
                time.sleep(0.05 * (attempt + 1) + random.random() * 0.05)
        raise RuntimeError("still throttled after 20 tries")

    print(f"Submitting {a.jobs} jobs to {a.url} with {a.concurrency} threads ...")
    start = time.time()
    with ThreadPoolExecutor(a.concurrency) as ex:
        sent = list(ex.map(submit, range(a.jobs)))
    submit_s = time.time() - start
    ack = [s[1] for s in sent]
    print(f"  all accepted in {submit_s:.2f}s  ({a.jobs / submit_s:.0f} req/s)  "
          f"202 latency p50 {pct(ack, 50)} ms  p95 {pct(ack, 95)} ms  codes {sorted({s[0] for s in sent})}  "
          f"429 retries {throttled[0]}")

    ids = [s[2] for s in sent]
    pending, final, peak = set(ids), {}, 0
    while pending and time.time() - start < a.timeout:
        _, stats = req(a.url + "/api/stats")
        peak = max(peak, stats["queue"]["visible"] + stats["queue"]["delayed"])
        with ThreadPoolExecutor(a.concurrency) as ex:
            for job in ex.map(lambda j: req(f"{a.url}/api/jobs/{j}")[1], list(pending)[:400]):
                if job["status"] in TERMINAL:
                    final[job["job_id"]] = job
                    pending.discard(job["job_id"])
        print(f"  t={time.time() - start:5.1f}s  backlog {stats['queue']['visible']:4d}  in-flight "
              f"{stats['queue']['in_flight']:3d}  dlq {stats['queue']['dlq']:3d}  finished {len(final)}/{a.jobs}")
        time.sleep(1)

    done = list(final.values())
    ok = [j for j in done if j["status"] == "SUCCEEDED"]
    drain = max([j.get("finished_at", 0) for j in done] or [time.time()]) - start
    totals = [j["total_ms"] for j in ok if j.get("total_ms") is not None]
    result = {
        "url": a.url, "jobs": a.jobs, "concurrency": a.concurrency, "mix": mix,
        "submit_s": round(submit_s, 2), "throttled_429": throttled[0], "ack_p50_ms": pct(ack, 50), "ack_p95_ms": pct(ack, 95),
        "drain_s": round(drain, 1), "succeeded": len(ok),
        "dead_lettered": sum(j["status"] == "DEAD_LETTERED" for j in done),
        "unfinished": len(pending), "retried": sum(j.get("attempts", 0) > 1 for j in done),
        "throughput_per_s": round(len(ok) / max(drain, 0.01), 2),
        "e2e_p50_ms": pct(totals, 50), "e2e_p95_ms": pct(totals, 95), "e2e_p99_ms": pct(totals, 99),
        "e2e_mean_ms": round(statistics.mean(totals), 1) if totals else None, "peak_backlog": peak,
    }
    out = Path(__file__).parent / "results"
    out.mkdir(exist_ok=True)
    f = out / f"burst-{time.strftime('%Y%m%d-%H%M%S')}.json"
    f.write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))
    print(f"saved {f}")


if __name__ == "__main__":
    main()
