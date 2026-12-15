"""Recovery (Phase 41g, design section 11): never leave automation off because a holder went away.

At service start, and then on every heartbeat tick (whether or not AUTOMATION_CONTROL_ENABLED is on, D-181), a window that no live batch of THIS process holds is restored when
  - its lease has expired, or it has none (a restore or a switch-off that stopped part-way), or
  - at start only: batches held it (Deactivating or Active Window). Batches run inside the service process (D-47), so
    after a restart they are gone.
A window held from the command line ("manual:<who>") with a valid lease is left alone until its lease expires.
Restore Failed and Drifted wait for a person (the watchdog alerts, the console offers "Restore now").

Each recovery writes RECOVER to the snapshot's journal, then runs the normal restore (drift check included).
Journal rows that never reached Salesforce (org unreachable, a rejected value) are mirrored again on every pass.

Then the batches of that window are closed (D-182): they ran in a process that is gone, so nothing will ever finish
their jobs. A batch is one of the window's if it holds its lease or links to it (Automation_Snapshot__c) and is not
final yet. Every job of it that is not Succeeded or Failed becomes Failed / SERVICE_RESTARTED (Retry Failed and
Migrate Selected pick it up again); the batch ends Completed With Errors with the reason in Automation_Error__c.
"""
import logging
import sqlite3
import threading
import uuid

from app.automation.journal import Journal, now_iso
from app.automation.restore import holders_of, lease_expired, restore

log = logging.getLogger("migration.automation")
LEASED = ("Deactivating", "Active Window", "Restoring")
SERVICE_RESTARTED = "SERVICE_RESTARTED"
FINAL_BATCH = ("Completed", "Completed With Errors", "Dispatch Failed")
FINAL_JOB = ("Succeeded", "Failed")


def find_orphans(org, live_snapshot_id: str | None, startup: bool) -> list[tuple[dict, str]]:
    statuses = ",".join(f"'{s}'" for s in LEASED)
    rows = org.query("SELECT Id, Name, Status__c, Lease_Holders__c, Lease_Expires_At__c FROM Automation_Snapshot__c "
                     f"WHERE Status__c IN ({statuses}) ORDER BY CreatedDate")
    out = []
    for r in rows:
        if r["Id"] == live_snapshot_id:
            continue
        holders = holders_of(r)
        if not r.get("Lease_Expires_At__c"):
            out.append((r, f"{r['Status__c']} with no lease"))
        elif lease_expired(r):
            out.append((r, f"lease expired at {r['Lease_Expires_At__c']} (holders {holders})"))
        elif startup and r["Status__c"] != "Restoring" and any(not h.startswith("manual:") for h in holders):
            # (a running restore may belong to a command-line process that is still alive: wait for its lease)
            out.append((r, f"held by batches of a service that has since restarted: {holders}"))
    return out


def replay_journal(db_path, org) -> int:
    """Mirrors every finished local journal row that Salesforce does not have yet."""
    if not db_path.exists():
        return 0
    con = sqlite3.connect(db_path)
    try:
        refs = con.execute("SELECT DISTINCT window_ref, snapshot_id FROM journal WHERE synced = 0 AND status != 'Started' "
                           "AND snapshot_id IS NOT NULL").fetchall()
    finally:
        con.close()
    sent = 0
    for ref, sid in refs:
        j = Journal(db_path, org, ref)
        try:
            j.snapshot_id = sid
            sent += j.sync()
        finally:
            j.close()
    return sent


def _ids(values) -> str:
    return ",".join(f"'{v}'" for v in values)


def dead_batches(org, rec: dict) -> list[dict]:
    """The batches of an orphaned window that are not final: its batch holders (read before the restore clears them)
    and the batches that link to it."""
    held = [h for h in holders_of(rec) if not h.startswith("manual:")]
    where = f"Automation_Snapshot__c = '{rec['Id']}'" + (f" OR Id IN ({_ids(held)})" if held else "")
    rows = org.query(f"SELECT Id, Name, Status__c, Reprice_Status__c FROM Migration_Batch__c WHERE ({where})")
    return [b for b in rows if b.get("Status__c") not in FINAL_BATCH]


def fail_dead_batches(org, rec: dict, batches: list[dict], restored: str) -> list[dict]:
    """Fails the unfinished jobs of each batch and closes it. Returns [{batch, failed_jobs}]."""
    out = []
    for b in batches:
        jobs = [j for j in org.query(f"SELECT Id, Name, Status__c FROM Migration_Job__c "
                                     f"WHERE Migration_Batch__c = '{b['Id']}'") if j.get("Status__c") not in FINAL_JOB]
        for j in jobs:
            org.update("Migration_Job__c", j["Id"], {
                "Status__c": "Failed", "Error_Code__c": SERVICE_RESTARTED, "Completed_At__c": now_iso(),
                "Error_Message__c": (f"The migration service stopped while this job was {j.get('Status__c')}, so it "
                                     f"never finished. Recovery marked it Failed when it restored org automation "
                                     f"({rec['Name']}). Part of it may already be in the target: migrate it again "
                                     f"(Retry Failed or Migrate Selected).")})
        fields = {"Status__c": "Completed With Errors", "Completed_At__c": now_iso(),
                  "Automation_Error__c": (f"The migration service stopped during this batch ({b.get('Status__c')}). "
                                          f"Recovery restored org automation ({rec['Name']}: {restored}) and failed "
                                          f"{len(jobs)} unfinished job(s) with {SERVICE_RESTARTED}.")}
        if b.get("Reprice_Status__c") == "In Progress":
            fields["Reprice_Status__c"] = "Completed With Errors"
        org.update("Migration_Batch__c", b["Id"], fields)
        log.warning("recovery: batch %s closed, %d unfinished job(s) failed", b.get("Name") or b["Id"], len(jobs))
        out.append({"batch": b.get("Name") or b["Id"], "failed_jobs": len(jobs)})
    return out


def note(db_path, org, snapshot_id: str, step: str, request) -> None:
    j = Journal(db_path, org, window_ref=f"{snapshot_id}-{step.lower()}-{uuid.uuid4()}")
    try:
        j.resume(snapshot_id)
        j.finish(j.start(step, request=request), True)
    finally:
        j.close()


def recover(mgr, startup: bool) -> list[dict]:
    """One pass. Holds the window lock, so it never races a batch opening or closing a window."""
    done = []
    with mgr.lock:
        org = mgr.org_factory()
        live = mgr.window.snapshot_id if mgr.window else None
        for rec, why in find_orphans(org, live, startup):
            log.warning("recovery: restoring %s (%s)", rec["Name"], why)
            try:
                batches = dead_batches(org, rec)          # before the restore clears the holders
            except Exception:  # noqa: BLE001 - automation first; the batches are looked up again next pass
                log.exception("recovery: could not read the batches of %s", rec["Name"])
                batches = []
            entry = {"snapshot": rec["Name"], "reason": why}
            try:
                note(mgr._db, org, rec["Id"], "RECOVER", {"reason": why, "startup": startup,
                                                          "batches": [b.get("Name") or b["Id"] for b in batches]})
                res = restore(org, rec["Name"], mgr.settings.automation_backup_dir, mgr._db, mgr._opts, force=True)
                entry["status"] = res.status
                log.warning("recovery: %s -> %s", rec["Name"], res.status)
            except Exception as ex:  # noqa: BLE001 - restore marks the snapshot; the watchdog alerts
                entry["status"] = f"error: {type(ex).__name__}: {ex}"
                log.exception("recovery: restoring %s failed", rec["Name"])
            try:
                entry["batches"] = fail_dead_batches(org, rec, batches, entry["status"])
            except Exception as ex:  # noqa: BLE001
                entry["batches"] = f"error: {type(ex).__name__}: {ex}"
                log.exception("recovery: closing the batches of %s failed", rec["Name"])
            done.append(entry)
        try:
            replay_journal(mgr._db, org)
        except Exception:  # noqa: BLE001
            log.exception("recovery: journal replay failed")
    return done


def start(mgr) -> threading.Thread:
    """Startup pass, then one pass per heartbeat interval, in a daemon thread (the API starts at once)."""
    def loop():
        startup = True
        while True:
            try:
                recover(mgr, startup)
            except Exception:  # noqa: BLE001 - e.g. the org unreachable: try again next tick
                log.exception("recovery pass failed")
            startup = False
            if mgr._stop_recovery.wait(mgr.settings.automation_heartbeat_s):
                return
    t = threading.Thread(target=loop, name="automation-recovery", daemon=True)
    t.start()
    return t
