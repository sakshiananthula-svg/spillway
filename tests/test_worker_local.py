"""Worker behaviour against the local SQS/DynamoDB stand-ins (no threads)."""
import json
import time
import unittest

from helpers import drain, fast_settings

from spillway.backends.local import LocalQueue, LocalStore
from spillway.service import Spillway
from spillway.worker import backoff_seconds, process_message


class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.s = fast_settings()
        self.app = Spillway(self.s, start_workers=False)
        self.q, self.st = self.app.queue, self.app.store

    def test_submit_returns_queued_job_and_message(self):
        job, created = self.app.submit("email", {"to": "a@b.co"})
        self.assertTrue(created)
        self.assertEqual(job["status"], "QUEUED")
        self.assertEqual(self.q.depth()["visible"], 1)
        body = json.loads(self.q.receive(1, 0)[0].body)
        self.assertEqual(body["job_id"], job["job_id"])
        self.assertNotIn("payload", body, "payload lives in the table, not the message")

    def test_idempotency_key_returns_same_job(self):
        a, c1 = self.app.submit("email", {}, idempotency_key="order-1")
        b, c2 = self.app.submit("email", {}, idempotency_key="order-1")
        self.assertTrue(c1)
        self.assertFalse(c2)
        self.assertEqual(a["job_id"], b["job_id"])
        self.assertEqual(self.q.depth()["visible"], 1, "second submit must not enqueue again")

    def test_rejects_bad_input(self):
        with self.assertRaises(ValueError):
            self.app.submit("rm-rf", {})
        with self.assertRaises(ValueError):
            self.app.submit("email", ["not", "an", "object"])
        with self.assertRaises(ValueError):
            self.app.submit("email", {"x": "y" * 70000})

    def test_success_records_lifecycle(self):
        job, _ = self.app.submit("thumbnail", {"width": 800, "height": 600})
        self.assertEqual(drain(self.q, self.st, self.s), ["succeeded"])
        j = self.st.get_job(job["job_id"])
        self.assertEqual(j["status"], "SUCCEEDED")
        self.assertEqual(j["attempts"], 1)
        for k in ("queue_wait_ms", "duration_ms", "total_ms", "worker_id", "result"):
            self.assertIsNotNone(j.get(k), k)
        self.assertEqual(self.q.depth(), {"visible": 0, "in_flight": 0, "delayed": 0, "dlq": 0})

    def test_flaky_job_retries_then_succeeds(self):
        job, _ = self.app.submit("flaky", {"fail_rate": 0.0})
        self.st.update_job(job["job_id"], {"payload": {"fail_rate": 1.0}})
        m = self.q.receive(1, 0)[0]
        outcome, _ = process_message(m, self.q, self.st, self.s, "w1")
        self.assertEqual(outcome, "retry")
        j = self.st.get_job(job["job_id"])
        self.assertEqual(j["status"], "RETRYING")
        self.assertIn("503", j["last_error"])
        self.assertEqual(self.q.depth()["visible"], 0, "message is hidden during backoff")
        self.st.update_job(job["job_id"], {"payload": {"fail_rate": 0.0}})
        self.assertIn("succeeded", drain(self.q, self.st, self.s))
        self.assertEqual(self.st.get_job(job["job_id"])["attempts"], 2)

    def test_poison_goes_to_dlq_after_max_receives(self):
        job, _ = self.app.submit("poison")
        outcomes = drain(self.q, self.st, self.s)
        self.assertEqual(outcomes.count("retry"), self.s["max_receive_count"] - 1)
        self.assertEqual(outcomes[-1], "dead_lettered")
        self.q.receive(10, 0)  # the next receive lets the redrive policy move it
        self.assertEqual(self.q.depth()["dlq"], 1)
        j = self.st.get_job(job["job_id"])
        self.assertEqual(j["status"], "DEAD_LETTERED")
        self.assertIn("maxReceiveCount=3", j["dead_letter_reason"])
        item = self.app.dlq()[0]
        self.assertEqual(item["job_id"], job["job_id"])
        self.assertIn("redrive policy", item["route"])

    def test_permanent_error_skips_retries(self):
        job, _ = self.app.submit("invalid")
        self.assertEqual(drain(self.q, self.st, self.s), ["dead_lettered"])
        self.assertEqual(self.q.depth()["dlq"], 1)
        item = self.app.dlq()[0]
        self.assertIn("permanent", item["route"])
        self.assertEqual(self.st.get_job(job["job_id"])["attempts"], 1)

    def test_duplicate_delivery_of_finished_job_is_skipped(self):
        job, _ = self.app.submit("email")
        drain(self.q, self.st, self.s)
        # simulate SQS at-least-once: the same message arrives again
        self.q.send(json.dumps({"job_id": job["job_id"], "type": "email"}))
        self.assertEqual(drain(self.q, self.st, self.s), ["duplicate_skipped"])
        j = self.st.get_job(job["job_id"])
        self.assertEqual(j["attempts"], 1, "never runs twice")
        self.assertEqual(j["duplicates_skipped"], 1)

    def test_concurrent_claim_only_one_wins(self):
        job, _ = self.app.submit("email")
        now = time.time()
        cond = {"status_in": ["QUEUED", "RETRYING"], "lease_expired_before": now}
        ok1, _ = self.st.update_job(job["job_id"], {"status": "RUNNING", "worker_id": "a", "lease_until": now + 30}, cond)
        ok2, _ = self.st.update_job(job["job_id"], {"status": "RUNNING", "worker_id": "b", "lease_until": now + 30}, cond)
        self.assertTrue(ok1)
        self.assertFalse(ok2)

    def test_slow_job_without_heartbeat_records_one_result(self):
        self.s._data.update({"visibility_timeout_s": 1, "heartbeat": 0})
        job, _ = self.app.submit("slow", {"seconds": 2.2})
        import threading
        results = []
        m1 = self.q.receive(1, 0)[0]
        t = threading.Thread(target=lambda: results.append(process_message(m1, self.q, self.st, self.s, "first")[0]))
        t.start()
        time.sleep(1.3)  # visibility expired, lease expired -> redelivered
        m2 = self.q.receive(1, 0)[0]
        self.assertEqual(m2.receive_count, 2)
        results.append(process_message(m2, self.q, self.st, self.s, "second")[0])
        t.join()
        self.assertIn("succeeded", results)
        self.assertIn("lost_lease", results)
        j = self.st.get_job(job["job_id"])
        self.assertEqual(j["status"], "SUCCEEDED")
        self.assertEqual(j["worker_id"], "second")

    def test_redrive_puts_job_back_and_it_can_succeed(self):
        job, _ = self.app.submit("invalid")
        drain(self.q, self.st, self.s)
        self.st.update_job(job["job_id"], {"type": "email"})  # "fix" the cause
        self.assertEqual(self.app.redrive(), 1)
        self.assertEqual(self.st.get_job(job["job_id"])["status"], "QUEUED")
        drain(self.q, self.st, self.s)
        self.assertEqual(self.st.get_job(job["job_id"])["status"], "SUCCEEDED")

    def test_discard(self):
        job, _ = self.app.submit("invalid")
        drain(self.q, self.st, self.s)
        h = self.app.dlq()[0]["handle"]
        self.assertEqual(self.app.discard([h]), 1)
        self.assertEqual(self.q.depth()["dlq"], 0)
        self.assertEqual(self.st.get_job(job["job_id"])["status"], "DISCARDED")

    def test_backoff_grows_and_is_capped(self):
        for a, cap in [(1, 1), (2, 2), (3, 4), (8, 30)]:
            v = backoff_seconds(a, 1, 30)
            self.assertLessEqual(v, cap)
            self.assertGreaterEqual(v, cap / 2)

    def test_settings_validation(self):
        with self.assertRaises(ValueError):
            self.app.update_settings({"visibility_timeout_s": 0})
        with self.assertRaises(ValueError):
            self.app.update_settings({"mode": "aws"})
        with self.assertRaises(ValueError):
            self.app.update_settings({"workers_min": 9, "workers_max": 2})
        self.assertEqual(self.app.update_settings({"max_receive_count": 6})["changed"], {"max_receive_count": 6})


class LocalQueueSemantics(unittest.TestCase):
    def setUp(self):
        self.s = fast_settings()
        self.q = LocalQueue(self.s)
        LocalStore(self.s)

    def test_visibility_timeout_hides_then_returns(self):
        self.q.send("x")
        m = self.q.receive(1, 0, visibility_s=0.5)[0]
        self.assertEqual(self.q.receive(1, 0), [])
        self.assertEqual(self.q.depth()["in_flight"], 1)
        time.sleep(0.6)
        m2 = self.q.receive(1, 0)[0]
        self.assertEqual(m2.message_id, m.message_id)
        self.assertEqual(m2.receive_count, 2)
        self.assertFalse(self.q.delete(m.receipt), "old receipt handle is no longer valid")
        self.assertTrue(self.q.delete(m2.receipt))

    def test_long_poll_wakes_on_send(self):
        import threading
        threading.Timer(0.2, lambda: self.q.send("late")).start()
        t0 = time.time()
        msgs = self.q.receive(1, wait_s=3)
        self.assertEqual(len(msgs), 1)
        self.assertLess(time.time() - t0, 1.5)

    def test_delay(self):
        self.q.send("later", delay_s=0.4)
        self.assertEqual(self.q.depth()["delayed"], 1)
        self.assertEqual(self.q.receive(1, 0), [])
        time.sleep(0.5)
        self.assertEqual(len(self.q.receive(1, 0)), 1)


if __name__ == "__main__":
    unittest.main()
