"""Switch-off (Phase 41f, design section 8): the gate, DEACTIVATE, VERIFY_OFF. Verified -> Deactivating -> Active Window.

The core principle, enforced here: nothing is switched off unless
  - the snapshot is Verified (RESTORE_CHECK proved the way back with a check-only deploy),
  - both backup copies (local folder and Salesforce File) are valid, identical and agree with the records,
  - every component to switch off is still Captured and still on, exactly as captured,
  - no other snapshot holds an open window in the org,
  - the journal row is written locally before each org call.
If any switch-off step fails, what was switched off is restored at once (the restore engine) and PrepFailed is raised.
"""
import json
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from app.automation import backup, store
from app.automation.backup import is_flow
from app.automation.handlers import FINGERPRINT
from app.automation.journal import Journal, iso_in, now_iso
from app.automation.models import APEX_TRIGGER, VALIDATION_RULE, WORKFLOW_RULE, Component
from app.automation.restore import (OFF, ON, WINDOW_OPEN, Loaded, Options, _quote, check_all, live_state, load,
                                    restore)


class GateClosed(RuntimeError):
    """A condition of the core principle does not hold: nothing was switched off."""


class PrepFailed(RuntimeError):
    """Switching off failed part-way; what was switched off has been restored (see the message)."""


@dataclass
class DeactivateResult:
    name: str
    snapshot_id: str
    switched_off: list[str] = field(default_factory=list)
    deploy_ids: list[str] = field(default_factory=list)
    computed_off_matches_live: dict[str, bool] = field(default_factory=dict)


def other_open_window(org, snapshot_id: str | None = None) -> dict | None:
    statuses = ",".join(f"'{s}'" for s in sorted(WINDOW_OPEN))
    rows = org.query(f"SELECT Id, Name, Status__c FROM Automation_Snapshot__c WHERE Status__c IN ({statuses})")
    return next((r for r in rows if r["Id"] != snapshot_id), None)


def gate(org, ld: Loaded) -> None:
    rec = ld.record
    if rec["Status__c"] != "Verified" or not rec.get("Verified_At__c"):
        raise GateClosed(f"{ld.name} is {rec['Status__c']}: only a Verified snapshot (RESTORE_CHECK passed) is used")
    if any(not is_flow(c) for c in ld.components) and not rec.get("Restore_Check_Deploy_Id__c"):
        raise GateClosed(f"{ld.name} has no RESTORE_CHECK deploy on record")
    if ld.source != "local" or ld.problems:
        raise GateClosed(f"{ld.name}: both backup copies must be valid ({ld.problems})")
    not_captured = [c.full_name for c in ld.components if ld.rec(c).get("State__c") != "Captured"]
    if not_captured:
        raise GateClosed(f"{ld.name}: components not in State Captured: {not_captured}")
    other = other_open_window(org, ld.id)
    if other:
        raise GateClosed(f"{other['Name']} is {other['Status__c']}: its automation may still be off; restore it first "
                         f"(python -m app.automation.cli restore --snapshot {other['Name']})")


def switch_off_zip(original_zip: bytes, comps: list[Component]) -> bytes:
    """original.zip with each rule's <active>false</active> and each trigger's <status>Inactive</status>."""
    files = backup.unzip(original_zip)
    for c in comps:
        files = FINGERPRINT[c.type].switch_off(c, files)
    return backup.zip_files(files)


def live_flags(org, comps: list[Component]) -> dict[str, bool]:
    """Is each rule / trigger active, from the org's own flags (not from our hashes)?"""
    out: dict[str, bool] = {}
    vrs = [c for c in comps if c.type == VALIDATION_RULE]
    if vrs:
        rows = org.tooling_query(f"SELECT Id, Active FROM ValidationRule WHERE Id IN ({_quote(c.salesforce_id for c in vrs)})")
        by = {r["Id"][:15]: bool(r.get("Active")) for r in rows}
        out.update({c.full_name: by.get(c.salesforce_id[:15]) for c in vrs})
    trs = [c for c in comps if c.type == APEX_TRIGGER]
    if trs:
        rows = org.query(f"SELECT Id, Status FROM ApexTrigger WHERE Id IN ({_quote(c.salesforce_id for c in trs)})")
        by = {r["Id"][:15]: r.get("Status") == "Active" for r in rows}
        out.update({c.full_name: by.get(c.salesforce_id[:15]) for c in trs})
    for c in (c for c in comps if c.type == WORKFLOW_RULE):
        rows = org.tooling_query(f"SELECT Metadata FROM WorkflowRule WHERE Id = '{c.salesforce_id}'")
        out[c.full_name] = bool(rows and (rows[0].get("Metadata") or {}).get("active"))
    return out


def deactivate(org, name: str, backup_root: Path, journal_db: Path, opts: Options,
               batch_id: str | None = None, holders: list[str] | None = None,
               lease_minutes: float = 30) -> DeactivateResult:
    """holders: who holds the window (batch Ids, or "manual:<who>" from the command line). The lease is written with the
    Deactivating status, before anything is switched off, so recovery never takes a window being opened for an
    abandoned one; it expires after lease_minutes unless renewed (the batch window's heartbeat)."""
    ld = load(org, name, backup_root, source="both")
    gate(org, ld)
    journal = Journal(journal_db, org, window_ref=f"{ld.id}-off-{uuid.uuid4()}")
    res = DeactivateResult(ld.name, ld.id)
    entry = None
    changed = False
    try:
        journal.resume(ld.id)
        entry = journal.start("GATE", batch_id=batch_id)
        states = check_all(org, ld)
        not_on = {n: s for n, s in states.items() if s[0] != ON}
        if not_on:
            raise GateClosed(f"the org changed since RESTORE_CHECK: {not_on}")
        journal.finish(entry, True, response={"checked": sorted(states)})

        store.update_snapshot(org, ld.id, {"Status__c": "Deactivating", "Error__c": None,
                                           "Lease_Holders__c": json.dumps(holders or ([batch_id] if batch_id else [])),
                                           "Lease_Expires_At__c": iso_in(lease_minutes)})
        rules = [c for c in ld.components if not is_flow(c)]
        if rules:
            level, tests = opts.level_for(rules)
            data = switch_off_zip(ld.files[backup.ORIGINAL], rules)
            entry = journal.start("DEACTIVATE", request={"members": sorted(c.full_name for c in rules),
                                                         "test_level": level}, batch_id=batch_id)
            changed = True                      # from here on, a failure is compensated
            r = org.deploy(data, False, level, tests)
            res.deploy_ids.append(r.job_id)
            journal.finish(entry, r.success, response=r.summary(), deploy_id=r.job_id)
            if not r.success:
                raise RuntimeError(f"switch-off deploy {r.job_id} failed: {r.component_failures} {r.test_failures}")
        for c in (c for c in ld.components if is_flow(c)):
            entry = journal.start("DEACTIVATE", request={"flow": c.full_name, "definition_id": c.salesforce_id,
                                                         "version_number": 0},
                                  component_key=c.unique_key(ld.id), component_id=ld.rec(c)["Id"], batch_id=batch_id)
            changed = True
            org.flow_set_active_version(c.salesforce_id, 0)
            journal.finish(entry, True)

        entry = journal.start("VERIFY_OFF", batch_id=batch_id)
        flags = live_flags(org, rules)
        live = live_state(org, ld.components)
        originals = ld.original_files()
        problems = {}
        for c in ld.components:
            lv = live[c.full_name]
            if is_flow(c):
                if lv.missing or lv.active_version_id is not None:
                    problems[c.full_name] = f"still active ({lv.active_version_id})"
            elif lv.missing or flags.get(c.full_name) is not False:
                problems[c.full_name] = f"still active (flag {flags.get(c.full_name)})"
            else:
                h = FINGERPRINT[c.type]
                res.computed_off_matches_live[c.full_name] = h.digest(c, h.switch_off(c, originals)) == lv.sha
        journal.finish(entry, not problems, response={"problems": problems,
                                                      "computed_off_matches_live": res.computed_off_matches_live})
        if problems:
            raise RuntimeError(f"VERIFY_OFF: {problems}")

        for c in ld.components:
            values = {"State__c": "Deactivated", "Error__c": None}
            if not is_flow(c):
                values["Deactivated_Sha256__c"] = live[c.full_name].sha   # what restore will recognise as "off"
            org.update(store.COMPONENT, ld.rec(c)["Id"], values)
            res.switched_off.append(c.full_name)
        res.switched_off.sort()
        store.update_snapshot(org, ld.id, {"Status__c": "Active Window", "Deactivated_At__c": now_iso(),
                                           "Deactivate_Deploy_Ids__c": ",".join(res.deploy_ids)[:255] or None})
        return res
    except Exception as ex:
        if entry is not None and journal.is_open(entry):
            journal.finish(entry, False, response=f"{type(ex).__name__}: {ex}")
        if not changed:
            if ld.record["Status__c"] == "Verified":
                store.update_snapshot(org, ld.id, {"Status__c": "Verified",
                                                   "Error__c": f"switch-off refused: {type(ex).__name__}: {ex}"[:32000]})
            raise
        journal.close()
        journal = None
        try:   # compensate: bring back whatever is off (the restore skips what is still on)
            back = restore(org, ld.name, backup_root, journal_db, opts, force=True)
            outcome = f"compensated: snapshot {back.status}, restored {back.restored}"
            if back.drifted or back.failed:
                outcome += f", drifted {back.drifted}, failed {back.failed}"
        except Exception as rex:  # noqa: BLE001 - reported with the original error
            outcome = f"COMPENSATION FAILED: {type(rex).__name__}: {rex}"
        msg = f"switch-off failed ({type(ex).__name__}: {ex}); {outcome}"
        try:
            org.update(store.SNAPSHOT, ld.id, {"Error__c": msg[:32000]})
        except Exception:  # noqa: BLE001
            pass
        raise PrepFailed(msg) from ex
    finally:
        if journal is not None:
            journal.close()


def release_manual(org, name: str, backup_root: Path, journal_db: Path, opts: Options, holder: str):
    """Phase 41h (D-183): the person who opened a window from the command line drops their hold. Their valid lease is
    held against everyone (so a restore needs force); this is the way to close your own window without force.
    The last holder's release restores, as a batch's does. Returns (remaining holders, RestoreResult or None)."""
    from app.automation.restore import NotRestorable, holders_of
    if not holder.startswith("manual:"):
        raise NotRestorable(f"{holder} is not a command-line holder; batches release their own hold")
    import re
    if not re.fullmatch(r"AS-\d{5,}", name):
        raise NotRestorable(f"not a snapshot name: {name}")
    rows = org.query("SELECT Id, Name, Status__c, Lease_Holders__c, Lease_Expires_At__c FROM Automation_Snapshot__c "
                     f"WHERE Name = '{name}'")
    if not rows:
        raise NotRestorable(f"{name} not found")
    rec = rows[0]
    holders = holders_of(rec)
    if rec.get("Status__c") not in ("Deactivating", "Active Window") or holder not in holders:
        raise NotRestorable(f"{name} ({rec.get('Status__c')}) is not held by {holder}; holders {holders}. "
                            f"To restore it anyway: restore --snapshot {name} --force")
    remaining = [h for h in holders if h != holder]
    j = Journal(journal_db, org, window_ref=f"{rec['Id']}-lease-{uuid.uuid4()}")
    try:
        j.resume(rec["Id"])
        j.finish(j.start("LEASE_RELEASE", request={"holder": holder}), True, response={"holders": remaining})
    finally:
        j.close()
    # The lease expiry stays: until the restore takes the window (Restoring, its own lease), recovery must not see an
    # unleased window and restore it at the same time. With no holders left, the restore is not refused.
    org.update("Automation_Snapshot__c", rec["Id"], {"Lease_Holders__c": json.dumps(remaining)})
    if remaining:
        return remaining, None
    return [], restore(org, name, backup_root, journal_db, opts)


__all__ = ["deactivate", "gate", "GateClosed", "PrepFailed", "switch_off_zip", "other_open_window", "release_manual",
           "OFF"]
