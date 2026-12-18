"""Phase 41g: the automation window endpoints, mounted in main.py under /v1/automation behind the bearer token.

GET  /v1/automation/window    what this service process holds right now ({open, snapshot, holders})
GET  /v1/automation/preview   Phase 44c (D-212): what the next batch would do to org automation, read-only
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


# ---------------- Phase 44c: preview (D-212) ----------------

# What the next windowed batch (Migrate Selected / Retry Failed of quotes or contracts) does, as WindowManager.join():
OPEN, JOIN, BLOCKED, AUTOMATION_ON = "open", "join", "blocked", "automation_on"


def enabled() -> bool:
    """Monkeypatched in the offline tests."""
    return get_settings().automation_control_enabled


def _window_components(org, snapshot_id: str) -> list[dict]:
    rows = org.query("SELECT Type__c, Full_Name__c, Object__c, Action__c, State__c, Exclusion_Reason__c, Error__c "
                     f"FROM Automation_Component__c WHERE Snapshot__c = '{snapshot_id}'")
    return sorted(({"action": r.get("Action__c"), "type": r.get("Type__c"), "full_name": r.get("Full_Name__c"),
                    "object": r.get("Object__c"), "state": r.get("State__c"), "reason": r.get("Exclusion_Reason__c"),
                    "error": r.get("Error__c")} for r in rows),
                  key=lambda c: (c["action"] or "", c["type"] or "", c["full_name"] or ""))


@router.get("/preview")
def preview() -> dict:
    """Read-only: never writes to the org and never touches the window.

    enabled       AUTOMATION_CONTROL_ENABLED
    batchWill     open (a new window is captured and switched off), join (this process holds an open window: the batch
                  joins it), blocked (another window is open or waiting: the batch would fail AUTOMATION_PREP_FAILED),
                  automation_on (the switch is off: nothing is switched off)
    report        discover(org).report(): the current scope, counts, every component with its action and reason, and the
                  exclusions that match nothing. A new window reads the org again when it opens.
    openWindow    the open or waiting window, with its captured components (what is off right now), or null
    note          set when a window is open: the report then misses what that window switched off (discovery lists
                  active automations only), so the console must show openWindow.components instead
    """
    from app.automation.deactivate import other_open_window
    from app.automation.discover import discover

    m = manager()
    try:
        org = m.org_factory()
        report = discover(org).report()
        held = m.state()
        other = other_open_window(org)
    except RuntimeError as ex:          # e.g. no active scope object: a configuration problem the console can show
        raise HTTPException(422, str(ex)) from ex
    except Exception as ex:  # noqa: BLE001 - org unreachable, query refused, ...
        log.exception("automation preview failed")
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Could not read the org's automation: "
                                                         f"{type(ex).__name__}: {ex}") from ex

    window = None
    if other:
        window = {"name": other["Name"], "status": other["Status__c"],
                  "components": _window_components(org, other["Id"])}
    if not enabled():
        will = AUTOMATION_ON
    elif held["open"]:                  # join() never looks further when this process holds a window
        will = JOIN
    elif window:                        # join() refuses: one window at a time (PrepFailed)
        will = BLOCKED
    else:
        will = OPEN
    note = None
    if window:   # 44c live finding: discovery lists ACTIVE automations only, so the ones the window has switched off
        note = (f"{window['name']} is {window['status']}: the automations it switched off are not active now, so the "
                "report does not list them. Its components show what is off.")
    return {"enabled": enabled(), "batchWill": will, "report": report, "openWindow": window, "note": note}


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
