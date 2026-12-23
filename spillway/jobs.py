"""Job types the workers know how to run.

They are small stand-ins for real batch work, chosen so every queue behaviour
can be shown on demand: quick success, slow work, random transient failure,
work that outlives the visibility timeout, and poison messages.
"""
from __future__ import annotations

import hashlib
import random
import time


class TransientError(Exception):
    """Worth retrying: the message goes back to the queue with backoff."""


class PermanentError(Exception):
    """Retrying cannot help: the job is dead-lettered immediately."""


def _sleep(seconds: float, deadline: float | None):
    # Never sleep past the deadline we were given (Lambda remaining time etc.)
    if deadline is not None:
        seconds = min(seconds, max(0.0, deadline - time.time()))
    time.sleep(max(0.0, seconds))


def thumbnail(payload, deadline):
    w, h = int(payload.get("width", 1920)), int(payload.get("height", 1080))
    if w <= 0 or h <= 0:
        raise PermanentError("width and height must be positive")
    _sleep(random.uniform(0.2, 0.8), deadline)
    scale = 320 / max(w, h)
    return {"thumb": [round(w * scale), round(h * scale)], "source": payload.get("key", "upload.jpg")}


def report(payload, deadline):
    rows = int(payload.get("rows", 20000))
    if rows > 2_000_000:
        raise PermanentError("rows over the 2,000,000 limit")
    digest = hashlib.sha256()
    total = 0
    for i in range(rows):
        total += (i * 2654435761) % 97
        if i % 5000 == 0:
            digest.update(str(total).encode())
    _sleep(random.uniform(0.5, 1.5), deadline)
    return {"rows": rows, "checksum": digest.hexdigest()[:16], "total": total}


def email(payload, deadline):
    to = str(payload.get("to", "customer@example.com"))
    if "@" not in to:
        raise PermanentError(f"invalid address: {to}")
    _sleep(random.uniform(0.05, 0.3), deadline)
    return {"delivered_to": to, "provider_id": hashlib.md5(to.encode()).hexdigest()[:10]}


def flaky(payload, deadline):
    rate = float(payload.get("fail_rate", 0.5))
    _sleep(random.uniform(0.1, 0.5), deadline)
    if random.random() < rate:
        raise TransientError(f"upstream returned 503 (simulated, fail_rate={rate})")
    return {"ok": True}


def slow(payload, deadline):
    # Runs longer than the visibility timeout on purpose -> SQS delivers it again
    # while it is still running. The idempotency lease stops double processing.
    _sleep(float(payload.get("seconds", 15)), deadline)
    return {"slept": payload.get("seconds", 15)}


def poison(payload, deadline):
    _sleep(0.1, deadline)
    raise TransientError("handler crashed: KeyError 'customer_id' (poison message)")


def invalid(payload, deadline):
    raise PermanentError("payload failed schema validation: missing 'order_id'")


HANDLERS = {
    "thumbnail": thumbnail,
    "report": report,
    "email": email,
    "flaky": flaky,
    "slow": slow,
    "poison": poison,
    "invalid": invalid,
}

DESCRIPTIONS = {
    "thumbnail": "Resize an image (0.2-0.8 s)",
    "report": "Crunch rows into a report (CPU + 0.5-1.5 s)",
    "email": "Send a notification (fast)",
    "flaky": "Upstream fails at random; retried with backoff",
    "slow": "Outlives the visibility timeout; shows duplicate delivery",
    "poison": "Always crashes; lands in the DLQ after max receives",
    "invalid": "Bad payload; permanent error, dead-lettered at once",
}


def run(job_type: str, payload: dict, deadline: float | None = None, failure_injection: float = 0.0):
    handler = HANDLERS.get(job_type)
    if handler is None:
        raise PermanentError(f"unknown job type '{job_type}'")
    if failure_injection and random.random() < failure_injection:
        raise TransientError("injected failure (chaos setting)")
    return handler(payload, deadline)
