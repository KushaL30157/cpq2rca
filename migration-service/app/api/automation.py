"""Phase 41g: the automation window endpoints, mounted in main.py under /v1/automation behind the bearer token.

GET  /v1/automation/window    what this service process holds right now ({open, snapshot, holders})
POST /v1/automation/restore   the console's "Restore now": 202, the restore runs in the background (a deploy takes
                              longer than an Apex callout may wait); 409 while batches hold the window and force is
                              not set; 404 unknown snapshot; 422 a snapshot that can't be restored.
Restore works whether or not AUTOMATION_CONTROL_ENABLED is on: a window may have been opened from the command line.
"""
import logging
import re

from fastapi import APIRouter, BackgroundTasks, HTTPException, status
from pydantic import BaseModel

from app.automation.restore import NotRestorable, WindowHeld, check_not_held
from app.core.config import get_settings

log = logging.getLogger("migration.automation")
router = APIRouter()
_NAME = re.compile(r"^AS-\d{5,}$")
_USER_ID = re.compile(r"^005[A-Za-z0-9]{12}([A-Za-z0-9]{3})?$")


def manager():
    """Monkeypatched in the offline tests."""
    from app.automation.window import manager as m
    return m()


class RestoreIn(BaseModel):
    orgId: str
    requestedBy: str
    snapshot: str
    force: bool = False


@router.get("/window")
def window_state() -> dict:
    return manager().state()


def _restore_job(name: str, force: bool, by: str) -> None:
    try:
        res = manager().restore_now(name, force, by)
        log.warning("Restore now %s by %s: %s (restored %s, drifted %s, failed %s)", name, by, res.status,
                    res.restored, list(res.drifted), list(res.failed))
    except Exception:  # noqa: BLE001 - the snapshot record carries the outcome
        log.exception("Restore now %s by %s failed", name, by)


@router.post("/restore", status_code=status.HTTP_202_ACCEPTED)
def restore_now(body: RestoreIn, background: BackgroundTasks) -> dict:
    s = get_settings()
    if body.orgId[:15] != s.expected_org_id[:15]:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Unexpected org")
    if not _NAME.match(body.snapshot) or not _USER_ID.match(body.requestedBy):
        raise HTTPException(422, "snapshot must be AS-nnnnn and requestedBy a user Id")
    m = manager()
    org = m.org_factory()
    rows = org.query("SELECT Id, Name, Status__c, Lease_Holders__c, Lease_Expires_At__c FROM Automation_Snapshot__c "
                     f"WHERE Name = '{body.snapshot}'")
    if not rows:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{body.snapshot} not found")
    rec = rows[0]
    if rec["Status__c"] in ("Capturing", "Abandoned"):
        raise HTTPException(422, f"{body.snapshot} is {rec['Status__c']}: nothing to restore")
    live = m.state()
    if not body.force:
        if live["open"] and live["snapshot"] == body.snapshot and live["holders"]:
            raise HTTPException(status.HTTP_409_CONFLICT, f"{body.snapshot} is held by running batches "
                                f"{live['holders']}; confirm to restore anyway")
        try:
            check_not_held(rec)
        except WindowHeld as ex:
            raise HTTPException(status.HTTP_409_CONFLICT, str(ex)) from ex
        except NotRestorable as ex:
            raise HTTPException(422, str(ex)) from ex
    background.add_task(_restore_job, body.snapshot, body.force, body.requestedBy)
    log.warning("Restore now %s accepted (force %s, by %s)", body.snapshot, body.force, body.requestedBy)
    return {"accepted": body.snapshot, "force": body.force}
