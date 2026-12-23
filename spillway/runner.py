"""Elastic worker pool for EC2 (and for local runs).

A small autoscaler watches the queue every scale_interval_s and keeps
    workers = clamp(ceil(backlog / backlog_per_worker), workers_min, workers_max)
where backlog = visible + delayed messages. Each worker thread long-polls SQS,
processes a batch, and goes back for more. Scaling down is graceful: a worker
finishes its current batch before it exits.

On Lambda the same scaling is done by the SQS event source mapping
(MaximumConcurrency); this module is not used there.
"""
from __future__ import annotations

import math
import socket
import threading
import time
from collections import Counter

from .worker import process_message


class ElasticPool:
    def __init__(self, queue, store, settings, on_event=None):
        self.queue, self.store, self.settings = queue, store, settings
        self.on_event = on_event
        self.host = socket.gethostname().split(".")[0][:12] or "worker"
        self.threads: dict[int, threading.Thread] = {}
        self.stop_flags: dict[int, threading.Event] = {}
        self.busy: set[int] = set()
        self.outcomes = Counter()
        self.processed_times: list[float] = []
        self.lock = threading.Lock()
        self.target = 0
        self.scale_events: list[dict] = []
        self._next_id = 1
        self._running = threading.Event()

    # -- public ---------------------------------------------------------------
    def start(self):
        self._running.set()
        threading.Thread(target=self._autoscale, daemon=True, name="autoscaler").start()

    def shutdown(self):
        self._running.clear()
        for f in self.stop_flags.values():
            f.set()

    def status(self) -> dict:
        with self.lock:
            now = time.time()
            self.processed_times = [t for t in self.processed_times if t > now - 60]
            return {
                "workers": sum(1 for w in self.threads if not self.stop_flags[w].is_set()),
                "busy": len(self.busy),
                "target": self.target,
                "outcomes": dict(self.outcomes),
                "per_min": len(self.processed_times),
                "scale_events": self.scale_events[-20:],
            }

    # -- internals ------------------------------------------------------------
    def _desired(self) -> int:
        d = self.queue.depth()
        backlog = d["visible"] + d["delayed"]
        busy = len(self.busy)
        want = math.ceil(backlog / max(1, self.settings["backlog_per_worker"])) + busy
        return max(self.settings["workers_min"], min(self.settings["workers_max"], want)), backlog

    def _autoscale(self):
        while self._running.is_set():
            try:
                want, backlog = self._desired()
                with self.lock:
                    # forget finished threads
                    for wid in [w for w, t in self.threads.items() if not t.is_alive()]:
                        self.threads.pop(wid, None)
                        self.stop_flags.pop(wid, None)
                    have = sum(1 for w in self.threads if not self.stop_flags[w].is_set())
                    self.target = want
                    if want > have:
                        for _ in range(want - have):
                            self._spawn()
                        self._log_scale(have, want, backlog)
                    elif want < have:
                        idle = [w for w in self.threads if w not in self.busy and not self.stop_flags[w].is_set()]
                        for wid in idle[: have - want]:
                            self.stop_flags[wid].set()
                        self._log_scale(have, want, backlog)
            except Exception as e:  # keep scaling even if one depth call fails
                if self.on_event:
                    self.on_event("error", None, f"autoscaler: {e}")
            time.sleep(self.settings["scale_interval_s"])

    def _log_scale(self, have, want, backlog):
        ev = {"at": time.time(), "from": have, "to": want, "backlog": backlog}
        self.scale_events.append(ev)
        self.scale_events = self.scale_events[-100:]
        if self.on_event:
            self.on_event("scale", None, f"Workers {have} -> {want} (backlog {backlog})")

    def _spawn(self):
        wid = self._next_id
        self._next_id += 1
        flag = threading.Event()
        t = threading.Thread(target=self._work, args=(wid, flag), daemon=True, name=f"worker-{wid}")
        self.threads[wid] = t
        self.stop_flags[wid] = flag
        t.start()

    def _work(self, wid, flag):
        name = f"{self.host}-w{wid}"
        while not flag.is_set() and self._running.is_set():
            try:
                msgs = self.queue.receive(self.settings["batch_size"], self.settings["long_poll_s"])
            except Exception as e:
                if self.on_event:
                    self.on_event("error", None, f"receive failed: {e}")
                time.sleep(1)
                continue
            if not msgs:
                continue
            with self.lock:
                self.busy.add(wid)
            try:
                for m in msgs:
                    try:
                        outcome, _ = process_message(m, self.queue, self.store, self.settings, name,
                                                     on_event=self.on_event)
                    except Exception as e:
                        outcome = "error"
                        if self.on_event:
                            self.on_event("error", None, f"{name}: {e}")
                    with self.lock:
                        self.outcomes[outcome] += 1
                        self.processed_times.append(time.time())
            finally:
                with self.lock:
                    self.busy.discard(wid)
