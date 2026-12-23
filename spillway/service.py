"""Spillway service: job submission, tracking, DLQ triage, metrics, load tests.

The HTTP API (api.py) is a thin layer over this class.
"""
from __future__ import annotations

import json
import random
import threading
import time
import uuid
from collections import deque

from . import jobs
from .backends import make_backends
from .runner import ElasticPool

STATUSES = ["QUEUED", "RUNNING", "RETRYING", "SUCCEEDED", "DEAD_LETTERED", "DISCARDED"]


def pct(values, p):
    if not values:
        return None
    v = sorted(values)
    k = (len(v) - 1) * p / 100
    lo = int(k)
    hi = min(lo + 1, len(v) - 1)
    return round(v[lo] + (v[hi] - v[lo]) * (k - lo))


class Spillway:
    def __init__(self, settings, start_workers=None):
        self.settings = settings
        self.queue, self.store = make_backends(settings)
        self.events = deque(maxlen=500)
        self._seq = 0
        self._ev_lock = threading.Lock()
        self.samples = deque(maxlen=900)  # 15 min at 1 s
        self.loadtests: dict[str, dict] = {}
        self.started_at = time.time()
        run = settings["run_workers_in_api"] if start_workers is None else start_workers
        self.pool = ElasticPool(self.queue, self.store, settings, on_event=self.event) if run else None
        if self.pool:
            self.pool.start()
        threading.Thread(target=self._sampler, daemon=True, name="sampler").start()

    # -- events ---------------------------------------------------------------
    def event(self, kind, job_id, text):
        with self._ev_lock:
            self._seq += 1
            self.events.append({"seq": self._seq, "at": time.time(), "kind": kind, "job_id": job_id, "text": text})

    def events_since(self, seq=0, limit=100):
        with self._ev_lock:
            out = [e for e in self.events if e["seq"] > seq]
        return out[-limit:]

    # -- submission -----------------------------------------------------------
    def submit(self, job_type, payload=None, idempotency_key=None, batch_id=None, delay_s=0):
        if job_type not in jobs.HANDLERS:
            raise ValueError(f"unknown type '{job_type}'. Valid: {', '.join(jobs.HANDLERS)}")
        payload = payload or {}
        if not isinstance(payload, dict):
            raise ValueError("payload must be a JSON object")
        if len(json.dumps(payload)) > self.settings["max_payload_bytes"]:
            raise ValueError("payload too large")
        if idempotency_key is not None:
            idempotency_key = str(idempotency_key).strip()
            if not (1 <= len(idempotency_key) <= 128):
                raise ValueError("Idempotency-Key must be 1-128 characters")
        job_id = str(uuid.uuid4())
        if idempotency_key:
            existing = self.store.claim_idempotency_key(idempotency_key, job_id)
            if existing:
                job = self.store.get_job(existing)
                if job is not None:
                    return job, False
        now = time.time()
        job = {
            "job_id": job_id, "type": job_type, "payload": payload, "status": "QUEUED",
            "created_at": now, "attempts": 0, "idempotency_key": idempotency_key, "batch_id": batch_id,
            "history": [{"at": now, "event": "queued"}],
        }
        self.store.put_job(job)
        try:
            body = json.dumps({"job_id": job_id, "type": job_type, "submitted_at": now})
            job["message_id"] = self.queue.send(body, delay_s)
        except Exception as e:
            self.store.update_job(job_id, {"status": "DISCARDED", "last_error": f"enqueue failed: {e}"})
            if idempotency_key:
                self.store.release_idempotency_key(idempotency_key)
            raise
        if not batch_id:
            self.event("queued", job_id, f"{job_type} queued")
        return job, True

    # -- reads ----------------------------------------------------------------
    def get(self, job_id):
        return self.store.get_job(job_id)

    def list(self, status=None, limit=50, batch_id=None):
        if status and status not in STATUSES:
            raise ValueError("unknown status")
        return self.store.list_jobs(status=status, batch_id=batch_id, limit=min(max(1, limit), 500))

    def stats(self):
        depth = self.queue.depth()
        counts = {s: 0 for s in STATUSES}
        counts.update(self.store.counts())
        recent = [j for j in self.store.list_jobs(status="SUCCEEDED", limit=300) if j.get("total_ms") is not None]
        total = [j["total_ms"] for j in recent]
        run = [j.get("duration_ms", 0) for j in recent]
        wait = [j.get("queue_wait_ms", 0) for j in recent if j.get("queue_wait_ms") is not None]
        return {
            "now": time.time(),
            "queue": depth,
            "jobs": counts,
            "pool": self.pool.status() if self.pool else None,
            "latency_ms": {
                "sample": len(recent),
                "end_to_end_p50": pct(total, 50), "end_to_end_p95": pct(total, 95),
                "run_p50": pct(run, 50), "run_p95": pct(run, 95),
                "queue_wait_p50": pct(wait, 50), "queue_wait_p95": pct(wait, 95),
            },
            "settings": self.settings.public(),
        }

    # -- DLQ triage -----------------------------------------------------------
    def dlq(self, limit=100):
        out = []
        for m in self.queue.dlq_list(limit):
            try:
                body = json.loads(m["body"])
            except ValueError:
                body = {"raw": m["body"]}
            job = self.store.get_job(body.get("job_id")) if body.get("job_id") else None
            meta = body.get("_dlq") or {}
            out.append({
                **{k: m[k] for k in ("handle", "message_id", "receive_count", "sent_ts", "dlq_ts")},
                "job_id": body.get("job_id"),
                "type": body.get("type") or (job or {}).get("type"),
                "route": "sent by worker (permanent error)" if meta.get("kind") == "permanent"
                else "SQS redrive policy (maxReceiveCount)",
                "reason": (job or {}).get("dead_letter_reason") or meta.get("reason") or "unknown",
                "last_error": (job or {}).get("last_error"),
                "attempts": (job or {}).get("attempts"),
                "payload": (job or {}).get("payload"),
                "history": (job or {}).get("history", [])[-8:],
            })
        return out

    def redrive(self, handles=None):
        items = self.dlq(500)
        if handles:
            items = [i for i in items if i["handle"] in set(handles)]
        done = 0
        for i in items:
            if i["job_id"]:
                self.store.update_job(i["job_id"], {
                    "status": "QUEUED", "lease_until": 0, "redriven": True,
                    "_append_history": {"at": time.time(), "event": "redriven from DLQ"},
                })
            if self.queue.dlq_redrive(i["handle"]):
                done += 1
        if done:
            self.event("redrive", None, f"Redrove {done} message(s) from the DLQ to the main queue")
        return done

    def discard(self, handles):
        items = [i for i in self.dlq(500) if i["handle"] in set(handles)]
        for i in items:
            self.queue.dlq_delete(i["handle"])
            if i["job_id"]:
                self.store.update_job(i["job_id"], {
                    "status": "DISCARDED",
                    "_append_history": {"at": time.time(), "event": "discarded from DLQ"},
                })
        if items:
            self.event("discard", None, f"Discarded {len(items)} DLQ message(s)")
        return len(items)

    # -- settings / admin -----------------------------------------------------
    def update_settings(self, changes):
        clean = self.settings.update(changes)
        applied = self.queue.apply_settings()
        self.event("settings", None, "Settings changed: " + ", ".join(f"{k}={v}" for k, v in clean.items()))
        return {"changed": clean, "queue": applied}

    def reset(self):
        if self.settings["mode"] != "local":
            raise ValueError("reset only works in local mode")
        self.queue.purge()
        self.store.purge()
        self.samples.clear()
        self.loadtests.clear()
        if self.pool:
            self.pool.outcomes.clear()
        self.event("reset", None, "Local queue and job table cleared")

    # -- metrics --------------------------------------------------------------
    def _sampler(self):
        while True:
            try:
                d = self.queue.depth()
                p = self.pool.status() if self.pool else {}
                self.samples.append({
                    "t": round(time.time(), 1), **d,
                    "workers": p.get("workers", 0), "busy": p.get("busy", 0),
                    "done": sum(p.get("outcomes", {}).values()) if p else 0,
                })
            except Exception:
                pass
            time.sleep(1)

    def metrics(self, since=0):
        return [s for s in list(self.samples) if s["t"] > since]

    # -- synthetic burst load test --------------------------------------------
    def start_loadtest(self, count=200, mix=None, rate=0, label=None):
        count = int(count)
        if not 1 <= count <= 5000:
            raise ValueError("count must be 1-5000")
        mix = mix or {"thumbnail": 40, "email": 30, "report": 15, "flaky": 12, "poison": 3}
        for t in mix:
            if t not in jobs.HANDLERS:
                raise ValueError(f"unknown type in mix: {t}")
        rate = float(rate or 0)
        lt_id = "lt-" + uuid.uuid4().hex[:8]
        lt = {"id": lt_id, "label": label or f"{count} jobs" + (f" at {rate:g}/s" if rate else " burst"),
              "count": count, "mix": mix, "rate": rate, "status": "submitting", "submitted": 0,
              "started_at": time.time(), "samples": [], "summary": None}
        self.loadtests[lt_id] = lt
        threading.Thread(target=self._run_loadtest, args=(lt,), daemon=True).start()
        self.event("loadtest", None, f"Load test {lt_id} started: {lt['label']}")
        return lt

    def _run_loadtest(self, lt):
        types = list(lt["mix"])
        weights = [max(0, float(w)) for w in lt["mix"].values()]
        t0 = time.time()

        def sampler():
            while lt["status"] != "done":
                try:
                    self._sample_lt(lt)
                except Exception:
                    pass
                time.sleep(0.5)

        threading.Thread(target=sampler, daemon=True).start()
        for i in range(lt["count"]):
            jt = random.choices(types, weights)[0]
            payload = {"seq": i}
            if jt == "flaky":
                payload["fail_rate"] = 0.5
            try:
                self.submit(jt, payload, batch_id=lt["id"])
                lt["submitted"] += 1
            except Exception as e:
                lt.setdefault("errors", []).append(str(e))
            if lt["rate"]:
                time.sleep(max(0, (i + 1) / lt["rate"] - (time.time() - t0)))
        lt["submit_s"] = round(time.time() - t0, 2)
        lt["status"] = "draining"
        deadline = time.time() + 900
        while time.time() < deadline:
            jl = self.store.list_jobs(batch_id=lt["id"], limit=lt["count"])
            if jl and all(j["status"] in ("SUCCEEDED", "DEAD_LETTERED", "DISCARDED") for j in jl) \
                    and len(jl) >= lt["submitted"]:
                break
            time.sleep(1)
        jl = self.store.list_jobs(batch_id=lt["id"], limit=lt["count"])
        ok = [j for j in jl if j["status"] == "SUCCEEDED"]
        dead = [j for j in jl if j["status"] == "DEAD_LETTERED"]
        last = max([j.get("finished_at") or 0 for j in jl] or [time.time()])
        drain = max(0.01, last - lt["started_at"])
        totals = [j["total_ms"] for j in ok if j.get("total_ms") is not None]
        waits = [j.get("queue_wait_ms") for j in jl if j.get("queue_wait_ms") is not None]
        retried = [j for j in jl if j.get("attempts", 0) > 1]
        lt["summary"] = {
            "submitted": lt["submitted"], "succeeded": len(ok), "dead_lettered": len(dead),
            "retried": len(retried), "unfinished": len([j for j in jl if j["status"] in ("QUEUED", "RUNNING", "RETRYING")]),
            "duplicates_skipped": sum(j.get("duplicates_skipped", 0) for j in jl),
            "drain_s": round(drain, 1), "throughput_per_s": round(len(ok) / drain, 2),
            "e2e_p50_ms": pct(totals, 50), "e2e_p95_ms": pct(totals, 95), "e2e_p99_ms": pct(totals, 99),
            "queue_wait_p95_ms": pct(waits, 95),
            "peak_backlog": max([s["backlog"] for s in lt["samples"]] or [0]),
            "peak_workers": max([s["workers"] for s in lt["samples"]] or [0]),
        }
        lt["status"] = "done"
        self.event("loadtest", None,
                   f"Load test {lt['id']} drained in {lt['summary']['drain_s']} s: "
                   f"{len(ok)} ok, {len(dead)} in DLQ")

    def _sample_lt(self, lt):
        d = self.queue.depth()
        p = self.pool.status() if self.pool else {}
        lt["samples"].append({
            "t": round(time.time() - lt["started_at"], 1), "backlog": d["visible"] + d["delayed"],
            "in_flight": d["in_flight"], "dlq": d["dlq"], "workers": p.get("workers", 0),
            "submitted": lt["submitted"],
        })
        lt["samples"] = lt["samples"][-1200:]

    def loadtest_view(self, lt_id):
        lt = self.loadtests.get(lt_id)
        if not lt:
            return None
        return lt

    def loadtest_list(self):
        return [{k: v for k, v in lt.items() if k != "samples"} for lt in
                sorted(self.loadtests.values(), key=lambda x: x["started_at"], reverse=True)]
