"""Conditions for job updates, shared by the local and DynamoDB stores.

A condition is a small dict, so both stores evaluate exactly the same rule:
    {"status_in": [...]}                  status must be one of these
    {"status_in": [...], "lease_expired_before": t}
                                          ...or RUNNING with lease_until < t
    {"worker_id": w, "attempt": n}        only the worker that holds the lease
"""


def condition_ok(job: dict, cond: dict) -> bool:
    status_ok = True
    if "status_in" in cond:
        status_ok = job.get("status") in cond["status_in"]
        if not status_ok and "lease_expired_before" in cond:
            status_ok = job.get("status") == "RUNNING" and job.get("lease_until", 0) < cond["lease_expired_before"]
    if not status_ok:
        return False
    if "worker_id" in cond and job.get("worker_id") != cond["worker_id"]:
        return False
    if "attempt" in cond and job.get("attempts") != cond["attempt"]:
        return False
    return True
