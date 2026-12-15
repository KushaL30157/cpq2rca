"""The hooks the batch workers call (Phase 41f). Nothing happens unless AUTOMATION_CONTROL_ENABLED is true.

  prepare(): batch "Preparing Org" -> join or open the automation window -> batch "In Progress".
             If the window can't be opened, every job of the batch fails with AUTOMATION_PREP_FAILED before anything
             is written to the target (Retry Failed picks them up again) and the batch ends Completed With Errors.
  finish():  batch "Restoring Org" -> release the hold (the last batch restores) -> final batch status. A restore
             that is not clean (Drifted, Restore Failed, or an error) never undoes the migration: the batch ends
             Completed With Errors with the reason in Automation_Error__c.
"""
import logging
from collections.abc import Callable

from app.migration import status

log = logging.getLogger("migration.automation")

PREP_FAILED = "AUTOMATION_PREP_FAILED"
OFF, JOINED, FAILED = "off", "joined", "failed"


def _enabled() -> bool:
    from app.core.config import get_settings
    return get_settings().automation_control_enabled


def _manager():
    from app.automation.window import manager
    return manager()


def _quietly(sf, batch_id: str, **fields) -> None:
    try:
        status.set_batch(sf, batch_id, **fields)
    except Exception:  # noqa: BLE001
        log.exception("batch %s: could not write %s", batch_id, list(fields))


def prepare(sf, batch_id: str, job_ids: Callable[[], list[str]]) -> str:
    """OFF: the switch is off, run as before (nothing is read or written). JOINED: run, then call finish().
    FAILED: the batch is already closed. job_ids is called only when a failure has to fail the jobs."""
    if not _enabled():
        return OFF
    _quietly(sf, batch_id, Status__c="Preparing Org", Automation_Error__c=None)
    try:
        w = _manager().join(batch_id)
    except Exception as ex:  # noqa: BLE001 - any failure: nothing is switched off for this batch
        msg = f"{type(ex).__name__}: {ex}"
        log.error("batch %s: automation window not opened: %s", batch_id, msg)
        try:
            status.update_jobs(sf, [{"Id": j, "Status__c": "Failed", "Error_Code__c": PREP_FAILED,
                                     "Error_Message__c": f"Org automation could not be switched off; nothing was "
                                                         f"migrated. {msg}"[:32000],
                                     "Completed_At__c": status.now()} for j in job_ids()])
        except Exception:  # noqa: BLE001
            log.exception("batch %s: could not fail the jobs", batch_id)
        _quietly(sf, batch_id, Automation_Error__c=f"Preparing the org failed: {msg}"[:32000])
        try:
            status.finish_batch(sf, batch_id)
        except Exception:  # noqa: BLE001
            log.exception("batch %s: could not close the batch", batch_id)
        return FAILED
    _quietly(sf, batch_id, Status__c="In Progress", Automation_Snapshot__c=w.snapshot_id)
    return JOINED


def finish(sf, batch_id: str) -> str:
    """Releases the batch's hold and writes the final batch status. Returns that status."""
    _quietly(sf, batch_id, Status__c="Restoring Org")
    problem = None
    try:
        res = _manager().release(batch_id)
        if res is not None and res.status != "Restored":
            problem = f"{res.name} ended {res.status}: drifted {res.drifted}, failed {res.failed}"
    except Exception as ex:  # noqa: BLE001
        problem = f"restore error: {type(ex).__name__}: {ex}"
    try:
        final = status.finish_batch(sf, batch_id)
    except Exception:  # noqa: BLE001
        log.exception("batch %s: could not write the final status", batch_id)
        final = "unknown"
    if problem:
        log.error("batch %s: org automation not fully restored: %s", batch_id, problem)
        _quietly(sf, batch_id, Status__c="Completed With Errors",
                 Automation_Error__c=f"Org automation was not fully restored. {problem}"[:32000])
        return "Completed With Errors"
    return final
