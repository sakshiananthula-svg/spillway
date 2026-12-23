import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from spillway.config import Settings  # noqa: E402


def fast_settings(**over):
    """Settings tuned so retries and timeouts happen in seconds, not minutes."""
    s = Settings()
    db = Path(tempfile.mkdtemp()) / "test.db"
    s._data.update({
        "mode": "local", "local_db": str(db), "visibility_timeout_s": 2, "max_receive_count": 3,
        "backoff_base_s": 0.2, "backoff_max_s": 1, "long_poll_s": 0.2, "workers_min": 1,
        "workers_max": 4, "scale_interval_s": 0.2, "heartbeat": 1, "failure_injection": 0.0,
        "run_workers_in_api": True,
    })
    s._data.update(over)
    return s


def wait_for(fn, timeout=20, every=0.1):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(every)
    raise AssertionError("condition not met within %ss" % timeout)


def drain(queue, store, settings, worker="test-w", rounds=40):
    """Run the worker by hand until the queue is empty (no threads)."""
    from spillway.worker import process_message
    outcomes = []
    for _ in range(rounds):
        msgs = queue.receive(10, 0)
        for m in msgs:
            outcomes.append(process_message(m, queue, store, settings, worker)[0])
        d = queue.depth()
        if not msgs and d["visible"] + d["in_flight"] + d["delayed"] == 0:
            break
        if not msgs:
            time.sleep(0.25)
    return outcomes


os.environ.setdefault("AWS_DEFAULT_REGION", "ap-south-1")
