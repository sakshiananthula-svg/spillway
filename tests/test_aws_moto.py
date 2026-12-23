"""The real AWS code path (boto3 SqsQueue + DynamoStore + Lambda handler),
run against moto's in-memory SQS and DynamoDB. Skipped if moto isn't installed:
    pip install "moto[sqs,dynamodb]" boto3
"""
import importlib
import json
import os
import sys
import unittest
from pathlib import Path

from helpers import drain, fast_settings

try:
    import boto3
    from moto import mock_aws
except ImportError:  # pragma: no cover
    mock_aws = None

REGION = "ap-south-1"


def create_resources(max_receive=3, vt=2):
    sqs = boto3.client("sqs", region_name=REGION)
    dlq = sqs.create_queue(QueueName="spillway-jobs-dlq")["QueueUrl"]
    dlq_arn = sqs.get_queue_attributes(QueueUrl=dlq, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
    q = sqs.create_queue(QueueName="spillway-jobs", Attributes={
        "VisibilityTimeout": str(vt),
        "RedrivePolicy": json.dumps({"deadLetterTargetArn": dlq_arn, "maxReceiveCount": str(max_receive)}),
    })["QueueUrl"]
    ddb = boto3.client("dynamodb", region_name=REGION)
    ddb.create_table(
        TableName="spillway-jobs", BillingMode="PAY_PER_REQUEST",
        AttributeDefinitions=[{"AttributeName": n, "AttributeType": t} for n, t in
                              [("job_id", "S"), ("status", "S"), ("created_at", "N"), ("batch_id", "S")]],
        KeySchema=[{"AttributeName": "job_id", "KeyType": "HASH"}],
        GlobalSecondaryIndexes=[
            {"IndexName": "status-created_at", "Projection": {"ProjectionType": "ALL"},
             "KeySchema": [{"AttributeName": "status", "KeyType": "HASH"}, {"AttributeName": "created_at", "KeyType": "RANGE"}]},
            {"IndexName": "batch_id-created_at", "Projection": {"ProjectionType": "ALL"},
             "KeySchema": [{"AttributeName": "batch_id", "KeyType": "HASH"}, {"AttributeName": "created_at", "KeyType": "RANGE"}]},
        ],
    )
    return q, dlq


@unittest.skipIf(mock_aws is None, "moto not installed")
class AwsBackendTests(unittest.TestCase):
    def setUp(self):
        os.environ.update(AWS_ACCESS_KEY_ID="test", AWS_SECRET_ACCESS_KEY="test", AWS_DEFAULT_REGION=REGION)
        self.mock = mock_aws()
        self.mock.start()
        q, dlq = create_resources()
        self.s = fast_settings(mode="aws", region=REGION, queue_url=q, dlq_url=dlq, max_receive_count=3)
        from spillway.service import Spillway
        self.app = Spillway(self.s, start_workers=False)

    def tearDown(self):
        self.mock.stop()

    def test_submit_success_and_counts(self):
        job, created = self.app.submit("email", {"to": "x@y.z"}, idempotency_key="k1")
        again, created2 = self.app.submit("email", {"to": "x@y.z"}, idempotency_key="k1")
        self.assertTrue(created)
        self.assertFalse(created2)
        self.assertEqual(job["job_id"], again["job_id"])
        self.assertIn("succeeded", drain(self.app.queue, self.app.store, self.s))
        self.assertEqual(self.app.store.get_job(job["job_id"])["status"], "SUCCEEDED")
        self.assertEqual(self.app.store.counts().get("SUCCEEDED"), 1)
        self.assertEqual(len(self.app.list(status="SUCCEEDED")), 1)

    def test_permanent_error_to_dlq_and_redrive(self):
        job, _ = self.app.submit("invalid")
        self.assertEqual(drain(self.app.queue, self.app.store, self.s), ["dead_lettered"])
        items = self.app.dlq()
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["job_id"], job["job_id"])
        self.app.store.update_job(job["job_id"], {"type": "email"})
        self.assertEqual(self.app.redrive([items[0]["handle"]]), 1)
        drain(self.app.queue, self.app.store, self.s)
        self.assertEqual(self.app.store.get_job(job["job_id"])["status"], "SUCCEEDED")

    def test_apply_settings_updates_real_queue(self):
        self.app.update_settings({"visibility_timeout_s": 45, "max_receive_count": 7})
        sqs = boto3.client("sqs", region_name=REGION)
        a = sqs.get_queue_attributes(QueueUrl=self.s["queue_url"], AttributeNames=["All"])["Attributes"]
        self.assertEqual(a["VisibilityTimeout"], "45")
        self.assertEqual(json.loads(a["RedrivePolicy"])["maxReceiveCount"], 7)

    def test_lambda_handler_partial_batch_failures(self):
        os.environ.update(SPILLWAY_MODE="aws", SPILLWAY_REGION=REGION, SPILLWAY_QUEUE_URL=self.s["queue_url"],
                          SPILLWAY_DLQ_URL=self.s["dlq_url"], SPILLWAY_BACKOFF_BASE_S="0", SPILLWAY_MAX_RECEIVE_COUNT="3")
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lambda"))
        handler = importlib.import_module("handler")
        ok, _ = self.app.submit("email")
        bad, _ = self.app.submit("flaky", {"fail_rate": 1.0})
        sqs = boto3.client("sqs", region_name=REGION)
        msgs = sqs.receive_message(QueueUrl=self.s["queue_url"], MaxNumberOfMessages=10,
                                   AttributeNames=["All"])["Messages"]
        event = {"Records": [{"messageId": m["MessageId"], "body": m["Body"], "receiptHandle": m["ReceiptHandle"],
                              "attributes": m["Attributes"]} for m in msgs]}

        class Ctx:
            def get_remaining_time_in_millis(self):
                return 30000

        out = handler.lambda_handler(event, Ctx())
        failed = {f["itemIdentifier"] for f in out["batchItemFailures"]}
        by_job = {json.loads(m["Body"])["job_id"]: m["MessageId"] for m in msgs}
        self.assertIn(by_job[bad["job_id"]], failed)
        self.assertNotIn(by_job[ok["job_id"]], failed)
        self.assertEqual(self.app.store.get_job(ok["job_id"])["status"], "SUCCEEDED")
        self.assertEqual(self.app.store.get_job(bad["job_id"])["status"], "RETRYING")


if __name__ == "__main__":
    unittest.main()
