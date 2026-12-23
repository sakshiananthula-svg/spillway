"""The worker: process one SQS message, idempotently.

Same code path for the Lambda handler (lambda/handler.py) and the EC2/local
elastic runner (runner.py). The rules:

1. A job may be delivered more than once (SQS is at-least-once, and a slow job
   can outlive its visibility timeout). Before running, the worker CLAIMS the
   job with a conditional write: only a QUEUED/RETRYING job, or a RUNNING job
   whose lease has expired, can be claimed. Duplicates are skipped.
2. Results are written with a condition too (this worker, this attempt still
   holds the lease), so a job can only ever record one result.
3. Transient errors -> message stays in the queue; its visibility is set to an
   exponential backoff. After max_receive_count deliveries SQS's redrive policy
   moves it to the dead-letter queue.
4. Permanent errors -> sent straight to the DLQ with the reason attached.
"""
from __future__ import annotations

import json
import logging
import random
import threading
import time

from . import jobs

log = logging.getLogger("spillway.worker")

TERMINAL = ("SUCCEEDED", "DEAD_LETTERED", "DISCARDED")


def backoff_seconds(attempt: int, base: float, cap: float) -> float:
    """Exponential backoff with full jitter: random(0.5..1) * min(cap, base*2^(n-1))."""
    raw = min(cap, base * (2 ** max(0, attempt - 1)))
    return round(raw * random.uniform(0.5, 1.0), 2)


class _Heartbeat(threading.Thread):
    """Extends the message visibility and the job lease while a long job runs."""

    def __init__(self, queue, store, receipt, job_id, worker_id, attempt, vt):
        super().__init__(daemon=True)
        self.queue, self.store, self.receipt = queue, store, receipt
        self.job_id, self.worker_id, self.attempt, self.vt = job_id, worker_id, attempt, vt
        self.stop = threading.Event()
        self.beats = 0

    def run(self):
        interval = max(0.5, self.vt / 2)
        while not self.stop.wait(interval):
            self.queue.change_visibility(self.receipt, self.vt)
            self.store.update_job(
                self.job_id,
                {"lease_until": time.time() + self.vt},
                {"status_in": ["RUNNING"], "worker_id": self.worker_id, "attempt": self.attempt},
            )
            self.beats += 1


def process_message(msg, queue, store, settings, worker_id, deadline=None, manage_delete=True, on_event=None):
    """Returns (outcome, job_id). Outcomes:
    succeeded | retry | dead_lettered | duplicate_skipped | in_progress_elsewhere | lost_lease
    """
    emit = on_event or (lambda *a, **k: None)
    now = time.time()
    vt = settings["visibility_timeout_s"]
    max_rc = settings["max_receive_count"]

    try:
        body = json.loads(msg.body)
        job_id = body["job_id"]
    except (ValueError, KeyError, TypeError):
        queue.send_dlq(json.dumps({"raw": msg.body, "_dlq": {"reason": "unreadable message body", "kind": "permanent", "at": now}}))
        if manage_delete:
            queue.delete(msg.receipt)
        emit("dead_lettered", None, "Unreadable message moved to DLQ")
        return "dead_lettered", None

    job = store.get_job(job_id)
    if job is None:
        queue.send_dlq(json.dumps({**body, "_dlq": {"reason": "no job record for this message", "kind": "permanent", "at": now}}))
        if manage_delete:
            queue.delete(msg.receipt)
        emit("dead_lettered", job_id, "Orphan message (no job record) moved to DLQ")
        return "dead_lettered", job_id

    if job["status"] in TERMINAL:
        # Already finished: this is a duplicate delivery. Acknowledge and move on.
        if manage_delete:
            queue.delete(msg.receipt)
        store.update_job(job_id, {"duplicates_skipped": job.get("duplicates_skipped", 0) + 1})
        emit("duplicate", job_id, f"Duplicate delivery skipped (job already {job['status']})")
        return "duplicate_skipped", job_id

    attempt = job.get("attempts", 0) + 1
    claim = {
        "status": "RUNNING",
        "worker_id": worker_id,
        "attempts": attempt,
        "lease_until": now + vt,
        "last_started_at": now,
        "receive_count": msg.receive_count,
        "_append_history": {"at": now, "event": "started", "attempt": attempt, "worker": worker_id,
                            "receive_count": msg.receive_count},
    }
    if not job.get("started_at"):
        claim["started_at"] = now
        claim["queue_wait_ms"] = int((now - job["created_at"]) * 1000)
    ok, current = store.update_job(
        job_id, claim, {"status_in": ["QUEUED", "RETRYING"], "lease_expired_before": now}
    )
    if not ok:
        if current and current["status"] in TERMINAL:
            if manage_delete:
                queue.delete(msg.receipt)
            emit("duplicate", job_id, "Duplicate delivery skipped")
            return "duplicate_skipped", job_id
        # Another worker holds a live lease: hide the message until that lease ends.
        remaining = max(1, (current or {}).get("lease_until", now + vt) - now)
        queue.change_visibility(msg.receipt, remaining)
        emit("duplicate", job_id, "Duplicate delivery while another worker is still running it")
        return "in_progress_elsewhere", job_id

    emit("started", job_id, f"{job['type']} attempt {attempt} on {worker_id}")
    hb = None
    if settings.get("heartbeat", 1) and manage_delete:
        hb = _Heartbeat(queue, store, msg.receipt, job_id, worker_id, attempt, vt)
        hb.start()
    started = time.time()
    try:
        result = jobs.run(job["type"], job.get("payload") or {}, deadline, settings["failure_injection"])
        error, kind = None, None
    except jobs.PermanentError as e:
        error, kind, result = str(e), "permanent", None
    except jobs.TransientError as e:
        error, kind, result = str(e), "transient", None
    except Exception as e:  # unexpected bug in a handler -> treat as transient
        error, kind, result = f"{type(e).__name__}: {e}", "transient", None
    finally:
        if hb:
            hb.stop.set()
    end = time.time()
    run_ms = int((end - started) * 1000)
    mine = {"status_in": ["RUNNING"], "worker_id": worker_id, "attempt": attempt}

    if error is None:
        ok, _ = store.update_job(
            job_id,
            {
                "status": "SUCCEEDED", "finished_at": end, "duration_ms": run_ms,
                "total_ms": int((end - job["created_at"]) * 1000), "result": result, "last_error": None,
                "_append_history": {"at": end, "event": "succeeded", "attempt": attempt, "ms": run_ms},
            },
            mine,
        )
        if not ok:
            # Our lease expired and another delivery took over. Do not record a
            # second result; leave the message so the new owner finishes it.
            emit("lost_lease", job_id, "Finished after losing the lease: result discarded (idempotency)")
            return "lost_lease", job_id
        if manage_delete:
            queue.delete(msg.receipt)
        emit("succeeded", job_id, f"{job['type']} succeeded in {run_ms} ms (attempt {attempt})")
        return "succeeded", job_id

    error_entry = {"at": end, "event": "failed", "attempt": attempt, "kind": kind, "error": error, "ms": run_ms}

    if kind == "permanent":
        queue.send_dlq(json.dumps({**body, "_dlq": {"reason": error, "kind": "permanent", "attempt": attempt, "at": end}}))
        if manage_delete:
            queue.delete(msg.receipt)
        store.update_job(job_id, {
            "status": "DEAD_LETTERED", "finished_at": end, "duration_ms": run_ms, "last_error": error,
            "failure_kind": "permanent", "dead_letter_reason": f"Permanent error: {error}",
            "_append_history": error_entry,
        }, mine)
        emit("dead_lettered", job_id, f"Permanent error, sent to DLQ: {error}")
        return "dead_lettered", job_id

    # Transient failure
    if msg.receive_count >= max_rc:
        # This was the last delivery the redrive policy allows. Make it visible
        # now; SQS moves it to the DLQ on the next receive.
        queue.change_visibility(msg.receipt, 0)
        store.update_job(job_id, {
            "status": "DEAD_LETTERED", "finished_at": end, "duration_ms": run_ms, "last_error": error,
            "failure_kind": "transient",
            "dead_letter_reason": f"Still failing after {msg.receive_count} deliveries (maxReceiveCount={max_rc}): {error}",
            "_append_history": error_entry,
        }, mine)
        emit("dead_lettered", job_id, f"Max receives reached ({max_rc}); moving to DLQ")
        return "dead_lettered", job_id

    delay = backoff_seconds(attempt, settings["backoff_base_s"], settings["backoff_max_s"])
    queue.change_visibility(msg.receipt, delay)
    store.update_job(job_id, {
        "status": "RETRYING", "last_error": error, "failure_kind": "transient",
        "next_retry_at": end + delay, "lease_until": 0,
        "_append_history": {**error_entry, "retry_in_s": delay},
    }, mine)
    emit("retry", job_id, f"Attempt {attempt} failed ({error}); retry in {delay}s")
    return "retry", job_id
