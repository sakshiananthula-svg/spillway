"""HTTP API + static website, Python standard library only.

    python -m spillway.api            # http://localhost:8080

Async contract: POST /api/jobs answers 202 Accepted at once with a job_id and
a tracking URL. The work happens later, on a worker. Clients poll
GET /api/jobs/{id} (or watch the dashboard) for the result.
"""
from __future__ import annotations

import json
import logging
import mimetypes
import os
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import jobs
from .config import ROOT, Settings
from .service import Spillway

log = logging.getLogger("spillway.api")
WEB = Path(os.environ.get("SPILLWAY_WEB", ROOT / "web" / "out"))
ADMIN_TOKEN = os.environ.get("SPILLWAY_ADMIN_TOKEN", "")
JOB_PATH = re.compile(r"^/api/jobs/([0-9a-f-]{36})$")
LT_PATH = re.compile(r"^/api/loadtests/(lt-[0-9a-f]{8})$")

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
                               "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'",
}


class Bucket:
    """Token bucket per client IP for job submission."""

    def __init__(self):
        self.state, self.lock = {}, threading.Lock()

    def allow(self, ip, rate):
        now = time.time()
        with self.lock:
            tokens, last = self.state.get(ip, (rate, now))
            tokens = min(rate, tokens + (now - last) * rate)
            if tokens < 1:
                self.state[ip] = (tokens, now)
                return False
            self.state[ip] = (tokens - 1, now)
            return True


class HttpError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def make_handler(app: Spillway):
    bucket = Bucket()

    class Handler(BaseHTTPRequestHandler):
        server_version = "spillway"
        sys_version = ""

        def log_message(self, fmt, *args):
            if os.environ.get("SPILLWAY_ACCESS_LOG"):
                log.info("%s %s", self.address_string(), fmt % args)

        # -- helpers ----------------------------------------------------------
        def _send(self, code, obj=None, headers=None, raw=None, ctype="application/json"):
            data = raw if raw is not None else json.dumps(obj, default=str).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store" if ctype == "application/json" else "public, max-age=300")
            for k, v in {**SECURITY_HEADERS, **(headers or {})}.items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)

        def _body(self):
            n = int(self.headers.get("Content-Length") or 0)
            if n > 262144:
                raise HttpError(413, "request body too large")
            if not n:
                return {}
            try:
                data = json.loads(self.rfile.read(n))
            except ValueError:
                raise HttpError(400, "body must be JSON")
            if not isinstance(data, dict):
                raise HttpError(400, "body must be a JSON object")
            return data

        def _admin(self):
            if ADMIN_TOKEN and self.headers.get("X-Admin-Token") != ADMIN_TOKEN:
                raise HttpError(401, "admin token required (X-Admin-Token)")

        def _ip(self):
            return (self.headers.get("X-Forwarded-For") or self.client_address[0]).split(",")[0].strip()

        def _route(self, method):
            url = urlparse(self.path)
            path, q = url.path.rstrip("/") or "/", {k: v[-1] for k, v in parse_qs(url.query).items()}
            if not path.startswith("/api"):
                if method in ("GET", "HEAD"):
                    return self._static(path)
                raise HttpError(405, "method not allowed")

            if method == "GET":
                if path == "/api/health":
                    return self._send(200, {"ok": True, "mode": app.settings["mode"], "uptime_s": int(time.time() - app.started_at)})
                if path == "/api/stats":
                    return self._send(200, app.stats())
                if path == "/api/metrics":
                    return self._send(200, app.metrics(float(q.get("since", 0))))
                if path == "/api/events":
                    return self._send(200, app.events_since(int(q.get("since", 0))))
                if path == "/api/job-types":
                    return self._send(200, jobs.DESCRIPTIONS)
                if path == "/api/jobs":
                    return self._send(200, app.list(q.get("status") or None, int(q.get("limit", 50)), q.get("batch_id")))
                m = JOB_PATH.match(path)
                if m:
                    job = app.get(m.group(1))
                    if not job:
                        raise HttpError(404, "no such job")
                    return self._send(200, job)
                if path == "/api/dlq":
                    return self._send(200, app.dlq(int(q.get("limit", 100))))
                if path == "/api/settings":
                    return self._send(200, app.settings.public())
                if path == "/api/loadtests":
                    return self._send(200, app.loadtest_list())
                m = LT_PATH.match(path)
                if m:
                    lt = app.loadtest_view(m.group(1))
                    if not lt:
                        raise HttpError(404, "no such load test")
                    return self._send(200, lt)

            if method == "POST":
                if path == "/api/jobs":
                    if not bucket.allow(self._ip(), app.settings["submit_rate_per_s"]):
                        raise HttpError(429, "too many submissions, slow down")
                    b = self._body()
                    job, created = app.submit(
                        b.get("type"), b.get("payload"), self.headers.get("Idempotency-Key"),
                        delay_s=min(900, max(0, float(b.get("delay_s", 0)))),
                    )
                    reply = {"job_id": job["job_id"], "status": job["status"], "created": created,
                             "tracking_url": f"/api/jobs/{job['job_id']}"}
                    return self._send(202 if created else 200, reply, {"Location": reply["tracking_url"]})
                if path == "/api/dlq/redrive":
                    self._admin()
                    b = self._body()
                    return self._send(200, {"redriven": app.redrive(None if b.get("all") else b.get("handles") or [])})
                if path == "/api/dlq/discard":
                    self._admin()
                    return self._send(200, {"discarded": app.discard(self._body().get("handles") or [])})
                if path == "/api/loadtests":
                    self._admin()
                    b = self._body()
                    return self._send(202, app.start_loadtest(b.get("count", 200), b.get("mix"), b.get("rate", 0)))
                if path == "/api/admin/reset":
                    self._admin()
                    app.reset()
                    return self._send(200, {"ok": True})

            if method == "PUT" and path == "/api/settings":
                self._admin()
                return self._send(200, app.update_settings(self._body()))

            raise HttpError(404, "not found")

        def _static(self, path):
            if not WEB.exists():
                return self._send(200, raw=b"Spillway API is running. Build the website: cd web && npm run build",
                                  ctype="text/plain")
            rel = path.lstrip("/") or "index.html"
            candidates = [rel, rel + ".html", rel + "/index.html"]
            for c in candidates:
                f = (WEB / c).resolve()
                if WEB.resolve() in f.parents and f.is_file():
                    ctype = mimetypes.guess_type(str(f))[0] or "application/octet-stream"
                    return self._send(200, raw=f.read_bytes(), ctype=ctype)
            nf = WEB / "404.html"
            return self._send(404, raw=nf.read_bytes() if nf.exists() else b"not found", ctype="text/html")

        def _dispatch(self, method):
            try:
                self._route(method)
            except HttpError as e:
                self._send(e.code, {"error": str(e)})
            except (ValueError, KeyError) as e:
                self._send(400, {"error": str(e).strip("'\"")})
            except Exception as e:
                log.exception("unhandled error")
                self._send(500, {"error": f"internal error: {type(e).__name__}"})

        def do_GET(self):
            self._dispatch("GET")

        def do_HEAD(self):
            self._dispatch("HEAD")

        def do_POST(self):
            self._dispatch("POST")

        def do_PUT(self):
            self._dispatch("PUT")

    return Handler


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 256  # default 5 drops connections during bursts
    allow_reuse_address = True


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    settings = Settings()
    app = Spillway(settings)
    host, port = settings["host"], settings["port"]
    srv = Server((host, port), make_handler(app))
    log.info("Spillway (%s mode) on http://%s:%s  workers in process: %s",
             settings["mode"], "localhost" if host == "0.0.0.0" else host, port, bool(app.pool))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if app.pool:
            app.pool.shutdown()


if __name__ == "__main__":
    main()
