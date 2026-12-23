"""HTTP contract tests: start the real API on a free port and call it."""
import json
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

from helpers import fast_settings, wait_for

import spillway.api as api_mod
from spillway.service import Spillway


def call(base, method, path, body=None, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, method=method,
                                 headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, dict(r.headers), json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), json.loads(e.read() or b"null")


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = fast_settings(submit_rate_per_s=1000)
        cls.app = Spillway(cls.s)
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), api_mod.make_handler(cls.app))
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.app.pool.shutdown()

    def test_submit_is_async_202_with_tracking(self):
        t0 = time.time()
        code, headers, body = call(self.base, "POST", "/api/jobs", {"type": "report", "payload": {"rows": 1000}})
        self.assertLess(time.time() - t0, 1.0, "submission must not wait for the work")
        self.assertEqual(code, 202)
        self.assertEqual(body["status"], "QUEUED")
        self.assertEqual(headers["Location"], f"/api/jobs/{body['job_id']}")
        done = wait_for(lambda: call(self.base, "GET", body["tracking_url"])[2]["status"] == "SUCCEEDED")
        self.assertTrue(done)

    def test_idempotency_key_header(self):
        h = {"Idempotency-Key": "pay-77"}
        c1, _, b1 = call(self.base, "POST", "/api/jobs", {"type": "email"}, h)
        c2, _, b2 = call(self.base, "POST", "/api/jobs", {"type": "email"}, h)
        self.assertEqual((c1, c2), (202, 200))
        self.assertEqual(b1["job_id"], b2["job_id"])
        self.assertFalse(b2["created"])

    def test_validation_errors(self):
        self.assertEqual(call(self.base, "POST", "/api/jobs", {"type": "nope"})[0], 400)
        self.assertEqual(call(self.base, "POST", "/api/jobs", {"type": "email", "payload": "x"})[0], 400)
        self.assertEqual(call(self.base, "GET", "/api/jobs/00000000-0000-0000-0000-000000000000")[0], 404)
        self.assertEqual(call(self.base, "GET", "/api/nothing")[0], 404)
        self.assertEqual(call(self.base, "PUT", "/api/settings", {"mode": "aws"})[0], 400)

    def test_stats_and_security_headers(self):
        code, headers, body = call(self.base, "GET", "/api/stats")
        self.assertEqual(code, 200)
        for k in ("queue", "jobs", "pool", "latency_ms", "settings"):
            self.assertIn(k, body)
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        self.assertEqual(headers["Cache-Control"], "no-store")

    def test_dlq_flow_over_http(self):
        _, _, b = call(self.base, "POST", "/api/jobs", {"type": "invalid"})
        wait_for(lambda: any(i["job_id"] == b["job_id"] for i in call(self.base, "GET", "/api/dlq")[2]))
        item = [i for i in call(self.base, "GET", "/api/dlq")[2] if i["job_id"] == b["job_id"]][0]
        self.assertIn("permanent", item["route"])
        code, _, r = call(self.base, "POST", "/api/dlq/discard", {"handles": [item["handle"]]})
        self.assertEqual((code, r["discarded"]), (200, 1))
        self.assertEqual(call(self.base, "GET", b["tracking_url"])[2]["status"], "DISCARDED")

    def test_admin_token_enforced_when_set(self):
        api_mod.ADMIN_TOKEN = "s3cret-token-123"
        try:
            self.assertEqual(call(self.base, "PUT", "/api/settings", {"max_receive_count": 5})[0], 401)
            ok = call(self.base, "PUT", "/api/settings", {"max_receive_count": 5}, {"X-Admin-Token": "s3cret-token-123"})
            self.assertEqual(ok[0], 200)
            self.assertEqual(call(self.base, "POST", "/api/jobs", {"type": "email"})[0], 202, "submission stays public")
        finally:
            api_mod.ADMIN_TOKEN = ""
            call(self.base, "PUT", "/api/settings", {"max_receive_count": 3})

    def test_rate_limit(self):
        b = api_mod.Bucket()
        allowed = sum(b.allow("1.2.3.4", 5) for _ in range(20))
        self.assertEqual(allowed, 5)

    def test_burst_load_test_drains(self):
        code, _, lt = call(self.base, "POST", "/api/loadtests", {"count": 40, "mix": {"email": 80, "thumbnail": 20}})
        self.assertEqual(code, 202)
        done = wait_for(lambda: call(self.base, "GET", f"/api/loadtests/{lt['id']}")[2]["status"] == "done", timeout=60)
        self.assertTrue(done)
        summ = call(self.base, "GET", f"/api/loadtests/{lt['id']}")[2]["summary"]
        self.assertEqual(summ["succeeded"], 40)
        self.assertGreater(summ["throughput_per_s"], 0)
        self.assertIsNotNone(summ["e2e_p95_ms"])


if __name__ == "__main__":
    unittest.main()
