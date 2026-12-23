"""Runtime settings.

Defaults come from config.json at the project root, then environment variables
(SPILLWAY_*). Tunable values can also be changed while running through
PUT /api/settings; in AWS mode that call also updates the SQS queue itself.
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

DEFAULTS = {
    # "local" = built-in SQS/DynamoDB emulation (no AWS account needed)
    # "aws"   = real SQS + DynamoDB through boto3
    "mode": "local",
    "region": "ap-south-1",
    "queue_url": "",
    "dlq_url": "",
    "table_name": "spillway-jobs",
    "local_db": str(ROOT / "data" / "spillway.db"),
    # Queue behaviour (the values the project asks you to tune)
    "visibility_timeout_s": 10,      # how long a received message stays hidden
    "max_receive_count": 4,          # deliveries before SQS moves it to the DLQ
    "backoff_base_s": 1,             # retry delay = base * 2^(attempt-1) ...
    "backoff_max_s": 30,             # ... capped here
    "long_poll_s": 1,                # ReceiveMessage WaitTimeSeconds (20 in AWS)
    "batch_size": 5,                 # messages per receive
    # Elastic worker pool (EC2 / local runner)
    "workers_min": 1,
    "workers_max": 8,
    "backlog_per_worker": 4,         # target visible messages per worker
    "scale_interval_s": 1,
    # Extend visibility + lease while a long job runs (1 = on). Turn it off to
    # watch a slow job get delivered twice and the idempotency lease step in.
    "heartbeat": 1,
    # Chaos: extra random failure rate applied to every job (0..1)
    "failure_injection": 0.0,
    # API
    "host": "0.0.0.0",
    "port": 8080,
    "max_payload_bytes": 65536,
    "submit_rate_per_s": 200,        # per client IP, token bucket
    "job_ttl_days": 7,
    "run_workers_in_api": True,      # local demo: API process also runs the pool
}

TUNABLE = {
    "visibility_timeout_s": (1, 43200),
    "max_receive_count": (1, 1000),
    "backoff_base_s": (0, 900),
    "backoff_max_s": (0, 900),
    "workers_min": (0, 64),
    "workers_max": (1, 64),
    "backlog_per_worker": (1, 1000),
    "failure_injection": (0.0, 1.0),
    "batch_size": (1, 10),
    "heartbeat": (0, 1),
}


class Settings:
    def __init__(self, path: Path | None = None):
        self._lock = threading.Lock()
        self._data = dict(DEFAULTS)
        path = path or Path(os.environ.get("SPILLWAY_CONFIG", ROOT / "config.json"))
        if path.exists():
            self._data.update(json.loads(path.read_text()))
        for key, default in DEFAULTS.items():
            env = os.environ.get("SPILLWAY_" + key.upper())
            if env is None:
                continue
            if isinstance(default, bool):
                self._data[key] = env.lower() in ("1", "true", "yes")
            elif isinstance(default, int):
                self._data[key] = int(env)
            elif isinstance(default, float):
                self._data[key] = float(env)
            else:
                self._data[key] = env

    def __getitem__(self, key):
        with self._lock:
            return self._data[key]

    def get(self, key, default=None):
        with self._lock:
            return self._data.get(key, default)

    def snapshot(self) -> dict:
        with self._lock:
            return dict(self._data)

    def update(self, changes: dict) -> dict:
        """Validate and apply tunable changes. Raises ValueError on bad input."""
        clean = {}
        for key, value in changes.items():
            if key not in TUNABLE:
                raise ValueError(f"'{key}' cannot be changed at runtime")
            lo, hi = TUNABLE[key]
            value = float(value) if isinstance(lo, float) else int(value)
            if not lo <= value <= hi:
                raise ValueError(f"{key} must be between {lo} and {hi}")
            clean[key] = value
        with self._lock:
            merged = {**self._data, **clean}
            if merged["workers_min"] > merged["workers_max"]:
                raise ValueError("workers_min cannot be larger than workers_max")
            self._data = merged
        return clean

    def public(self) -> dict:
        s = self.snapshot()
        keys = ["mode", "region", "table_name"] + list(TUNABLE) + ["long_poll_s"]
        out = {k: s[k] for k in keys}
        out["queue"] = s["queue_url"].rsplit("/", 1)[-1] if s["queue_url"] else "local:spillway-jobs"
        out["dlq"] = s["dlq_url"].rsplit("/", 1)[-1] if s["dlq_url"] else "local:spillway-jobs-dlq"
        return out
