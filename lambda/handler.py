"""AWS Lambda worker: SQS event source mapping -> Spillway worker.

Event source mapping settings (see infra/cloudformation.yaml):
  BatchSize 5, FunctionResponseTypes [ReportBatchItemFailures],
  ScalingConfig.MaximumConcurrency = the elastic ceiling.

Lambda deletes every message that is NOT listed in batchItemFailures, so we
list the ones that must stay in the queue (retry / final failure / busy).
The function timeout must be shorter than the queue's visibility timeout.
"""
import json
import logging
import os
import time

from spillway.backends import make_backends
from spillway.config import Settings
from spillway.worker import process_message

logging.getLogger().setLevel(logging.INFO)
settings = Settings()
queue, store = make_backends(settings)  # created once per container, reused
KEEP_IN_QUEUE = {"retry", "in_progress_elsewhere", "lost_lease"}


class _Msg:
    def __init__(self, record):
        self.message_id = record["messageId"]
        self.body = record["body"]
        self.receipt = record["receiptHandle"]
        attrs = record.get("attributes", {})
        self.receive_count = int(attrs.get("ApproximateReceiveCount", 1))
        self.sent_ts = int(attrs.get("SentTimestamp", time.time() * 1000)) / 1000
        self.first_receive_ts = None


def _log(kind, job_id, text):
    print(json.dumps({"event": kind, "job_id": job_id, "msg": text}))


def lambda_handler(event, context):
    failures = []
    worker_id = "lambda-" + os.environ.get("AWS_LAMBDA_LOG_STREAM_NAME", "local")[-8:]
    for record in event.get("Records", []):
        msg = _Msg(record)
        # stop 2 s before Lambda would kill us
        deadline = time.time() + context.get_remaining_time_in_millis() / 1000 - 2 if context else None
        try:
            outcome, _ = process_message(msg, queue, store, settings, worker_id, deadline=deadline,
                                         manage_delete=False, on_event=_log)
        except Exception as e:
            _log("error", None, str(e))
            outcome = "retry"
        # "dead_lettered" after the final delivery also stays, so the redrive policy can move it
        final = outcome == "dead_lettered" and msg.receive_count >= settings["max_receive_count"]
        if outcome in KEEP_IN_QUEUE or final:
            failures.append({"itemIdentifier": msg.message_id})
    return {"batchItemFailures": failures}
