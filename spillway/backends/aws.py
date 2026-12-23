"""Real AWS backends: Amazon SQS (+ DLQ) and Amazon DynamoDB, through boto3.

Selected with "mode": "aws" in config.json (or SPILLWAY_MODE=aws). Credentials
come from the EC2 instance role or the Lambda execution role: no keys in code.
"""
from __future__ import annotations

import json
import threading
import time
from decimal import Decimal

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from .conditions import condition_ok

_CFG = Config(retries={"max_attempts": 5, "mode": "adaptive"})


class Message:
    __slots__ = ("message_id", "body", "receipt", "receive_count", "sent_ts", "first_receive_ts")

    def __init__(self, m):
        a = m.get("Attributes", {})
        self.message_id = m["MessageId"]
        self.body = m["Body"]
        self.receipt = m["ReceiptHandle"]
        self.receive_count = int(a.get("ApproximateReceiveCount", 1))
        self.sent_ts = int(a.get("SentTimestamp", time.time() * 1000)) / 1000
        first = a.get("ApproximateFirstReceiveTimestamp")
        self.first_receive_ts = int(first) / 1000 if first else None


class SqsQueue:
    def __init__(self, settings):
        self.settings = settings
        self.sqs = boto3.client("sqs", region_name=settings["region"], config=_CFG)
        self.url = settings["queue_url"]
        self.dlq_url = settings["dlq_url"]
        if not self.url or not self.dlq_url:
            raise RuntimeError("queue_url and dlq_url must be set in aws mode")
        self._dlq_receipts = {}  # message_id -> (receipt, expires, record)
        self._lock = threading.Lock()

    def send(self, body: str, delay_s: float = 0) -> str:
        r = self.sqs.send_message(QueueUrl=self.url, MessageBody=body, DelaySeconds=int(min(900, max(0, delay_s))))
        return r["MessageId"]

    def send_dlq(self, body: str) -> str:
        return self.sqs.send_message(QueueUrl=self.dlq_url, MessageBody=body)["MessageId"]

    def receive(self, max_n=10, wait_s=20, visibility_s=None):
        kwargs = dict(
            QueueUrl=self.url,
            MaxNumberOfMessages=max(1, min(10, max_n)),
            WaitTimeSeconds=int(max(0, min(20, wait_s))),
            AttributeNames=["ApproximateReceiveCount", "SentTimestamp", "ApproximateFirstReceiveTimestamp"],
        )
        if visibility_s is not None:
            kwargs["VisibilityTimeout"] = int(visibility_s)
        return [Message(m) for m in self.sqs.receive_message(**kwargs).get("Messages", [])]

    def delete(self, receipt: str) -> bool:
        self.sqs.delete_message(QueueUrl=self.url, ReceiptHandle=receipt)
        return True

    def change_visibility(self, receipt: str, seconds: float) -> bool:
        try:
            self.sqs.change_message_visibility(
                QueueUrl=self.url, ReceiptHandle=receipt, VisibilityTimeout=int(min(43200, max(0, seconds)))
            )
            return True
        except ClientError:
            return False

    def depth(self) -> dict:
        a = self.sqs.get_queue_attributes(QueueUrl=self.url, AttributeNames=["All"])["Attributes"]
        d = self.sqs.get_queue_attributes(QueueUrl=self.dlq_url, AttributeNames=["ApproximateNumberOfMessages"])
        return {
            "visible": int(a.get("ApproximateNumberOfMessages", 0)),
            "in_flight": int(a.get("ApproximateNumberOfMessagesNotVisible", 0)),
            "delayed": int(a.get("ApproximateNumberOfMessagesDelayed", 0)),
            "dlq": int(d["Attributes"].get("ApproximateNumberOfMessages", 0)),
        }

    def apply_settings(self):
        """Push visibility timeout and redrive policy to the real queue."""
        dlq_arn = self.sqs.get_queue_attributes(QueueUrl=self.dlq_url, AttributeNames=["QueueArn"])["Attributes"][
            "QueueArn"
        ]
        attrs = {
            "VisibilityTimeout": str(int(self.settings["visibility_timeout_s"])),
            "RedrivePolicy": json.dumps(
                {"deadLetterTargetArn": dlq_arn, "maxReceiveCount": str(int(self.settings["max_receive_count"]))}
            ),
        }
        self.sqs.set_queue_attributes(QueueUrl=self.url, Attributes=attrs)
        return {"applied": "aws", **attrs}

    # DLQ inspection: SQS has no "peek", so we receive with a 60 s visibility
    # timeout and remember the receipt handles for the delete/redrive buttons.
    def dlq_list(self, limit=100):
        now = time.time()
        with self._lock:
            self._dlq_receipts = {k: v for k, v in self._dlq_receipts.items() if v[1] > now}
            for _ in range(max(1, limit // 10)):
                r = self.sqs.receive_message(
                    QueueUrl=self.dlq_url, MaxNumberOfMessages=10, VisibilityTimeout=60, WaitTimeSeconds=0,
                    AttributeNames=["ApproximateReceiveCount", "SentTimestamp"],
                ).get("Messages", [])
                if not r:
                    break
                for m in r:
                    msg = Message(m)
                    rec = {"handle": msg.message_id, "message_id": msg.message_id, "body": msg.body,
                           "receive_count": msg.receive_count, "sent_ts": msg.sent_ts, "dlq_ts": msg.sent_ts}
                    self._dlq_receipts[msg.message_id] = (msg.receipt, now + 55, rec)
            return [v[2] for v in list(self._dlq_receipts.values())[:limit]]

    def _take(self, handle):
        with self._lock:
            item = self._dlq_receipts.pop(handle, None)
        if not item:
            raise KeyError("DLQ message not loaded or its 60 s lease expired: refresh the list")
        return item

    def dlq_delete(self, handle: str) -> bool:
        receipt, _, _ = self._take(handle)
        self.sqs.delete_message(QueueUrl=self.dlq_url, ReceiptHandle=receipt)
        return True

    def dlq_redrive(self, handle: str) -> bool:
        receipt, _, rec = self._take(handle)
        self.sqs.send_message(QueueUrl=self.url, MessageBody=rec["body"])
        self.sqs.delete_message(QueueUrl=self.dlq_url, ReceiptHandle=receipt)
        return True

    def purge(self):
        self.sqs.purge_queue(QueueUrl=self.url)
        self.sqs.purge_queue(QueueUrl=self.dlq_url)


def _dec(x):
    return Decimal(str(x))


class DynamoStore:
    """Jobs table. Key: job_id. GSIs: status-created_at, batch_id-created_at.
    The full job lives in a JSON 'doc' attribute; status/created_at/batch_id are
    copied to top level for the indexes; 'version' gives optimistic locking."""

    STATUSES = ["QUEUED", "RUNNING", "RETRYING", "SUCCEEDED", "DEAD_LETTERED", "DISCARDED"]

    def __init__(self, settings):
        self.settings = settings
        self.table = boto3.resource("dynamodb", region_name=settings["region"], config=_CFG).Table(
            settings["table_name"]
        )

    def _item(self, job, version):
        item = {
            "job_id": job["job_id"],
            "status": job["status"],
            "created_at": _dec(job["created_at"]),
            "version": version,
            "ttl": int(job["created_at"] + self.settings["job_ttl_days"] * 86400),
            "doc": json.dumps(job),
        }
        if job.get("batch_id"):
            item["batch_id"] = job["batch_id"]
        return item

    def put_job(self, job):
        self.table.put_item(Item=self._item(job, 1), ConditionExpression="attribute_not_exists(job_id)")

    def get_job(self, job_id):
        it = self.table.get_item(Key={"job_id": job_id}, ConsistentRead=True).get("Item")
        return json.loads(it["doc"]) if it and "doc" in it else None

    def claim_idempotency_key(self, key, job_id):
        try:
            self.table.put_item(
                Item={"job_id": "idem#" + key, "target": job_id, "ttl": int(time.time() + 86400)},
                ConditionExpression="attribute_not_exists(job_id)",
            )
            return None
        except ClientError as e:
            if e.response["Error"]["Code"] != "ConditionalCheckFailedException":
                raise
            return self.table.get_item(Key={"job_id": "idem#" + key}, ConsistentRead=True)["Item"]["target"]

    def release_idempotency_key(self, key):
        self.table.delete_item(Key={"job_id": "idem#" + key})

    def update_job(self, job_id, changes, condition=None):
        """Conditional update with optimistic locking: read, check the condition,
        write only if 'version' is unchanged. Retries on races."""
        for _ in range(8):
            it = self.table.get_item(Key={"job_id": job_id}, ConsistentRead=True).get("Item")
            if not it:
                return False, None
            job = json.loads(it["doc"])
            if condition is not None and not condition_ok(job, condition):
                return False, job
            ch = dict(changes)
            hist = ch.pop("_append_history", None)
            job.update(ch)
            if hist:
                job.setdefault("history", []).append(hist)
                job["history"] = job["history"][-30:]
            try:
                self.table.put_item(
                    Item=self._item(job, int(it["version"]) + 1),
                    ConditionExpression="version = :v",
                    ExpressionAttributeValues={":v": it["version"]},
                )
                return True, job
            except ClientError as e:
                if e.response["Error"]["Code"] != "ConditionalCheckFailedException":
                    raise
        return False, self.get_job(job_id)

    def _query(self, index, key, value, limit):
        out, kwargs = [], dict(
            IndexName=index,
            KeyConditionExpression=f"#k = :v",
            ExpressionAttributeNames={"#k": key},
            ExpressionAttributeValues={":v": value},
            ScanIndexForward=False,
        )
        while len(out) < limit:
            r = self.table.query(Limit=min(100, limit - len(out)), **kwargs)
            out += [json.loads(i["doc"]) for i in r.get("Items", [])]
            if "LastEvaluatedKey" not in r:
                break
            kwargs["ExclusiveStartKey"] = r["LastEvaluatedKey"]
        return out

    def list_jobs(self, status=None, batch_id=None, limit=50):
        if batch_id:
            return self._query("batch_id-created_at", "batch_id", batch_id, limit)
        statuses = [status] if status else self.STATUSES
        rows = []
        for s in statuses:
            rows += self._query("status-created_at", "status", s, limit)
        rows.sort(key=lambda j: j["created_at"], reverse=True)
        return rows[:limit]

    def counts(self):
        out = {}
        for s in self.STATUSES:
            n, kwargs = 0, dict(
                IndexName="status-created_at",
                KeyConditionExpression="#s = :s",
                ExpressionAttributeNames={"#s": "status"},
                ExpressionAttributeValues={":s": s},
                Select="COUNT",
            )
            while True:
                r = self.table.query(**kwargs)
                n += r["Count"]
                if "LastEvaluatedKey" not in r:
                    break
                kwargs["ExclusiveStartKey"] = r["LastEvaluatedKey"]
            if n:
                out[s] = n
        return out

    def purge(self):
        raise RuntimeError("purge is disabled in aws mode; let the TTL expire old jobs")
