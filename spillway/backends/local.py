"""Local stand-ins for SQS and DynamoDB, backed by one SQLite file.

They copy the behaviour that matters for this project, so everything can be
built and tested before touching AWS:

* LocalQueue: visibility timeout, ApproximateReceiveCount, delay (backoff),
  long polling, and a redrive policy that moves a message to the DLQ once it
  has been received max_receive_count times without being deleted.
* LocalStore: conditional writes (the DynamoDB ConditionExpression pattern)
  for idempotent submission and idempotent job claims.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from pathlib import Path

from .conditions import condition_ok


class _DB:
    _shared: dict = {}

    @classmethod
    def get(cls, path: str):
        if path not in cls._shared:
            if path != ":memory:":
                Path(path).parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.row_factory = sqlite3.Row
            cls._shared[path] = (conn, threading.RLock())
        return cls._shared[path]


class Message:
    __slots__ = ("message_id", "body", "receipt", "receive_count", "sent_ts", "first_receive_ts")

    def __init__(self, message_id, body, receipt, receive_count, sent_ts, first_receive_ts=None):
        self.message_id = message_id
        self.body = body
        self.receipt = receipt
        self.receive_count = receive_count
        self.sent_ts = sent_ts
        self.first_receive_ts = first_receive_ts


class LocalQueue:
    MAIN, DLQ = "main", "dlq"

    def __init__(self, settings):
        self.settings = settings
        self.conn, self.lock = _DB.get(settings["local_db"])
        self.wake = threading.Condition()
        with self.lock:
            self.conn.execute(
                """CREATE TABLE IF NOT EXISTS messages(
                    message_id TEXT PRIMARY KEY, queue TEXT, body TEXT,
                    sent_ts REAL, visible_ts REAL, receive_count INTEGER DEFAULT 0,
                    receipt TEXT, first_receive_ts REAL, dlq_ts REAL)"""
            )
            self.conn.execute("CREATE INDEX IF NOT EXISTS ix_vis ON messages(queue, visible_ts)")

    # -- producer side ---------------------------------------------------------
    def send(self, body: str, delay_s: float = 0, queue: str = MAIN) -> str:
        if len(body.encode()) > 262144:
            raise ValueError("message larger than the 256 KB SQS limit")
        mid = str(uuid.uuid4())
        now = time.time()
        with self.lock:
            self.conn.execute(
                "INSERT INTO messages(message_id,queue,body,sent_ts,visible_ts) VALUES(?,?,?,?,?)",
                (mid, queue, body, now, now + max(0, delay_s)),
            )
        with self.wake:
            self.wake.notify_all()
        return mid

    def send_dlq(self, body: str) -> str:
        return self.send(body, queue=self.DLQ)

    # -- consumer side ---------------------------------------------------------
    def receive(self, max_n: int = 10, wait_s: float = 0, visibility_s: float | None = None) -> list:
        visibility_s = self.settings["visibility_timeout_s"] if visibility_s is None else visibility_s
        end = time.time() + wait_s
        while True:
            msgs = self._receive_once(max_n, visibility_s)
            if msgs or time.time() >= end:
                return msgs
            with self.wake:
                self.wake.wait(timeout=min(0.25, max(0.01, end - time.time())))

    def _receive_once(self, max_n, visibility_s):
        now = time.time()
        max_rc = self.settings["max_receive_count"]
        out = []
        with self.lock:
            rows = self.conn.execute(
                "SELECT * FROM messages WHERE queue='main' AND visible_ts<=? ORDER BY visible_ts LIMIT ?",
                (now, max_n * 3),
            ).fetchall()
            for r in rows:
                if r["receive_count"] >= max_rc:
                    # Redrive policy: already delivered max times -> DLQ
                    self.conn.execute(
                        "UPDATE messages SET queue='dlq', visible_ts=?, dlq_ts=?, receipt=NULL WHERE message_id=?",
                        (now, now, r["message_id"]),
                    )
                    continue
                if len(out) >= max_n:
                    break
                receipt = r["message_id"] + ":" + uuid.uuid4().hex[:12]
                rc = r["receive_count"] + 1
                first = r["first_receive_ts"] or now
                self.conn.execute(
                    "UPDATE messages SET visible_ts=?, receive_count=?, receipt=?, first_receive_ts=? WHERE message_id=?",
                    (now + visibility_s, rc, receipt, first, r["message_id"]),
                )
                out.append(Message(r["message_id"], r["body"], receipt, rc, r["sent_ts"], first))
        return out

    def delete(self, receipt: str) -> bool:
        with self.lock:
            cur = self.conn.execute("DELETE FROM messages WHERE receipt=? AND queue='main'", (receipt,))
        return cur.rowcount == 1

    def change_visibility(self, receipt: str, seconds: float) -> bool:
        with self.lock:
            cur = self.conn.execute(
                "UPDATE messages SET visible_ts=? WHERE receipt=? AND queue='main'",
                (time.time() + max(0, seconds), receipt),
            )
        return cur.rowcount == 1

    # -- attributes ------------------------------------------------------------
    def depth(self) -> dict:
        now = time.time()
        with self.lock:
            row = self.conn.execute(
                """SELECT
                    SUM(CASE WHEN queue='main' AND visible_ts<=? THEN 1 ELSE 0 END) AS visible,
                    SUM(CASE WHEN queue='main' AND visible_ts>? AND receive_count>0 THEN 1 ELSE 0 END) AS in_flight,
                    SUM(CASE WHEN queue='main' AND visible_ts>? AND receive_count=0 THEN 1 ELSE 0 END) AS delayed,
                    SUM(CASE WHEN queue='dlq' THEN 1 ELSE 0 END) AS dlq
                   FROM messages""",
                (now, now, now),
            ).fetchone()
        return {k: int(row[k] or 0) for k in ("visible", "in_flight", "delayed", "dlq")}

    def apply_settings(self):
        """Nothing to push locally: receive() reads settings on every call."""
        return {"applied": "local"}

    # -- DLQ inspection --------------------------------------------------------
    def dlq_list(self, limit: int = 100) -> list:
        with self.lock:
            rows = self.conn.execute(
                "SELECT * FROM messages WHERE queue='dlq' ORDER BY COALESCE(dlq_ts, sent_ts) DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [
            {
                "handle": r["message_id"],
                "message_id": r["message_id"],
                "body": r["body"],
                "receive_count": r["receive_count"],
                "sent_ts": r["sent_ts"],
                "dlq_ts": r["dlq_ts"] or r["sent_ts"],
            }
            for r in rows
        ]

    def dlq_delete(self, handle: str) -> bool:
        with self.lock:
            cur = self.conn.execute("DELETE FROM messages WHERE message_id=? AND queue='dlq'", (handle,))
        return cur.rowcount == 1

    def dlq_redrive(self, handle: str) -> bool:
        """Move a DLQ message back to the main queue with a fresh receive count."""
        now = time.time()
        with self.lock:
            cur = self.conn.execute(
                """UPDATE messages SET queue='main', visible_ts=?, receive_count=0, receipt=NULL,
                   first_receive_ts=NULL, dlq_ts=NULL WHERE message_id=? AND queue='dlq'""",
                (now, handle),
            )
        with self.wake:
            self.wake.notify_all()
        return cur.rowcount == 1

    def purge(self):
        with self.lock:
            self.conn.execute("DELETE FROM messages")


class LocalStore:
    def __init__(self, settings):
        self.settings = settings
        self.conn, self.lock = _DB.get(settings["local_db"])
        with self.lock:
            self.conn.execute(
                """CREATE TABLE IF NOT EXISTS jobs(
                    job_id TEXT PRIMARY KEY, status TEXT, created_at REAL, batch_id TEXT,
                    data TEXT)"""
            )
            self.conn.execute("CREATE INDEX IF NOT EXISTS ix_status ON jobs(status, created_at)")
            self.conn.execute("CREATE INDEX IF NOT EXISTS ix_batch ON jobs(batch_id)")
            self.conn.execute("CREATE TABLE IF NOT EXISTS idem(key TEXT PRIMARY KEY, job_id TEXT, created_at REAL)")

    def _row(self, row):
        return json.loads(row["data"]) if row else None

    def put_job(self, job: dict):
        with self.lock:
            self.conn.execute(
                "INSERT INTO jobs(job_id,status,created_at,batch_id,data) VALUES(?,?,?,?,?)",
                (job["job_id"], job["status"], job["created_at"], job.get("batch_id"), json.dumps(job)),
            )

    def get_job(self, job_id: str):
        with self.lock:
            return self._row(self.conn.execute("SELECT data FROM jobs WHERE job_id=?", (job_id,)).fetchone())

    def claim_idempotency_key(self, key: str, job_id: str):
        """Atomic put-if-absent. Returns the existing job_id, or None if we won."""
        with self.lock:
            try:
                self.conn.execute("INSERT INTO idem(key,job_id,created_at) VALUES(?,?,?)", (key, job_id, time.time()))
                return None
            except sqlite3.IntegrityError:
                return self.conn.execute("SELECT job_id FROM idem WHERE key=?", (key,)).fetchone()["job_id"]

    def release_idempotency_key(self, key: str):
        with self.lock:
            self.conn.execute("DELETE FROM idem WHERE key=?", (key,))

    def update_job(self, job_id: str, changes: dict, condition=None):
        """Read-modify-write under one lock: the local version of a DynamoDB
        conditional write. Returns (ok, job_after_or_current)."""
        with self.lock:
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                job = self._row(self.conn.execute("SELECT data FROM jobs WHERE job_id=?", (job_id,)).fetchone())
                if job is None:
                    self.conn.execute("COMMIT")
                    return False, None
                if condition is not None and not condition_ok(job, condition):
                    self.conn.execute("COMMIT")
                    return False, job
                history_add = changes.pop("_append_history", None)
                job.update(changes)
                if history_add:
                    job.setdefault("history", []).append(history_add)
                    job["history"] = job["history"][-30:]
                self.conn.execute(
                    "UPDATE jobs SET status=?, data=? WHERE job_id=?", (job["status"], json.dumps(job), job_id)
                )
                self.conn.execute("COMMIT")
                return True, job
            except Exception:
                self.conn.execute("ROLLBACK")
                raise

    def list_jobs(self, status=None, batch_id=None, limit=50):
        sql, args = "SELECT data FROM jobs", []
        where = []
        if status:
            where.append("status=?")
            args.append(status)
        if batch_id:
            where.append("batch_id=?")
            args.append(batch_id)
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY created_at DESC LIMIT ?"
        args.append(limit)
        with self.lock:
            return [self._row(r) for r in self.conn.execute(sql, args).fetchall()]

    def counts(self) -> dict:
        with self.lock:
            rows = self.conn.execute("SELECT status, COUNT(*) AS n FROM jobs GROUP BY status").fetchall()
        return {r["status"]: r["n"] for r in rows}

    def purge(self):
        with self.lock:
            self.conn.execute("DELETE FROM jobs")
            self.conn.execute("DELETE FROM idem")
