"""CALLBACK (spec 7 step 5): job / batch status updates through sObject Collections PATCH. Basic version."""
from datetime import datetime, timezone

from app.sf.auth import SalesforceClient
from app.sf.rest import patch_records, query

TERMINAL = {"Succeeded", "Failed"}
MAX_TEXT, MAX_SNAPSHOT = 32000, 131000


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def update_jobs(sf: SalesforceClient, updates: list[dict]) -> None:
    """updates: [{'Id': jobId, field: value, ...}]; long texts are truncated to their field length."""
    for u in updates:
        for f, limit in (("Error_Message__c", MAX_TEXT), ("Bulk_Job_Ids__c", MAX_TEXT), ("Mapping_Snapshot__c", MAX_SNAPSHOT),
                         ("Reprice_Error__c", MAX_TEXT)):
            if isinstance(u.get(f), str):
                u[f] = u[f][:limit]
    if updates:
        results = patch_records(sf, "Migration_Job__c", updates)
        bad = [r for r in results if not r.get("success")]
        if bad:
            raise RuntimeError(f"job status update failed: {bad}")


def set_stage(sf: SalesforceClient, job_ids: list[str], stage: str, **extra) -> None:
    update_jobs(sf, [{"Id": j, "Status__c": stage, **extra} for j in job_ids])


def set_batch(sf: SalesforceClient, batch_id: str, **fields) -> None:
    patch_records(sf, "Migration_Batch__c", [{"Id": batch_id, **fields}])


def finish_batch(sf: SalesforceClient, batch_id: str, hold: bool = False) -> str:
    """If every job of the batch is terminal: Completed / Completed With Errors. Returns the batch status written.
    hold (Phase 41f): the batch still has work after its jobs (reprice, restoring org automation): stay In Progress."""
    jobs = query(sf, f"SELECT Status__c FROM Migration_Job__c WHERE Migration_Batch__c = '{batch_id}'")
    statuses = [j["Status__c"] for j in jobs]
    if statuses and all(s in TERMINAL for s in statuses) and not hold:
        status = "Completed" if all(s == "Succeeded" for s in statuses) else "Completed With Errors"
        set_batch(sf, batch_id, Status__c=status, Completed_At__c=now())
    else:
        status = "In Progress"
        set_batch(sf, batch_id, Status__c=status)
    return status
