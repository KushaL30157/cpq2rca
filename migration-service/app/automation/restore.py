"""RESTORE_CHECK, drift check and restore (Phase 41e, design sections 6, 8 and 11).

A restore reads what to bring back from the snapshot's backup (snapshot.json, original.zip), never from the live org.
The live org is read only to see each component's present state:
  ON       it is exactly as captured: nothing to do
  OFF      it is exactly as a switch-off leaves it: restore it
  DRIFTED  anything else (edited, deleted, another flow version active): not touched, you decide
Rules and triggers come back by deploying their retrieved files (original.zip, or a package cut from it that leaves the
drifted ones out); flows by reactivating the captured version number. Every step goes through the write-ahead journal.
"""
import json
import time
import uuid
from datetime import datetime, timezone
from dataclasses import dataclass, field
from pathlib import Path

from app.automation import backup, store
from app.automation.backup import BackupInvalid, is_flow
from app.automation.handlers import FINGERPRINT, MissingMetadata
from app.automation.journal import Journal, iso_in, now_iso, parse_iso
from app.automation.metadata_api import RetrieveIncomplete
from app.automation.models import APEX_TRIGGER, DEACTIVATE, Component

ON, OFF, DRIFTED = "on", "off", "drifted"
NOT_RESTORABLE = {"Capturing", "Abandoned"}
WINDOW_OPEN = {"Deactivating", "Active Window", "Restoring", "Restore Failed", "Drifted"}
FLOW_ID = r"300[A-Za-z0-9]{12}(?:[A-Za-z0-9]{3})?"


class NotRestorable(RuntimeError):
    pass


class RestoreCheckFailed(RuntimeError):
    pass


class WindowHeld(NotRestorable):
    """Batches still hold the window (their lease is valid): restoring now would switch automation back on under them."""


def holders_of(rec: dict) -> list[str]:
    try:
        return list(json.loads(rec.get("Lease_Holders__c") or "[]"))
    except ValueError:
        return []


def lease_expired(rec: dict) -> bool:
    until = parse_iso(rec.get("Lease_Expires_At__c"))
    return until is None or until < datetime.now(timezone.utc)


def check_not_held(rec: dict) -> None:
    holders = holders_of(rec)
    if rec.get("Status__c") == "Restoring" and not lease_expired(rec):
        raise WindowHeld(f"{rec['Name']}: a restore is already running (until {rec.get('Lease_Expires_At__c')})")
    if holders and rec.get("Status__c") in ("Deactivating", "Active Window") and not lease_expired(rec):
        raise WindowHeld(f"{rec['Name']} is held by {holders} until {rec.get('Lease_Expires_At__c')}; restoring now "
                         "switches automation back on while they still write. Use force to do it anyway")


@dataclass
class Options:
    test_level: str = "NoTestRun"          # used when a deploy holds a trigger; rules alone use NoTestRun
    tests: list[str] = field(default_factory=list)
    attempts: int = 3
    backoff_s: float = 30
    lease_minutes: float = 30              # a running restore holds the window this long (recovery waits for it)

    @classmethod
    def from_settings(cls, s) -> "Options":
        return cls(s.automation_apex_test_level, list(s.automation_apex_tests), s.automation_restore_attempts,
                   s.automation_retry_backoff_s, s.automation_lease_minutes)

    def level_for(self, comps: list[Component]) -> tuple[str, list[str] | None]:
        if any(c.type == APEX_TRIGGER for c in comps):
            return self.test_level, (self.tests if self.test_level == "RunSpecifiedTests" else None)
        return "NoTestRun", None


@dataclass
class Loaded:
    record: dict
    components: list[Component]       # the Deactivate components, as the backup holds them
    records: dict[str, dict]          # Unique_Key__c -> Automation_Component__c
    files: dict[str, bytes]           # the backup's files
    source: str
    problems: list[str] = field(default_factory=list)  # a copy that was not usable (auto mode used the other one)

    @property
    def id(self) -> str:
        return self.record["Id"]

    @property
    def name(self) -> str:
        return self.record["Name"]

    def rec(self, c: Component) -> dict:
        return self.records[c.unique_key(self.id)]

    def original_files(self) -> dict[str, bytes]:
        out: dict[str, bytes] = {}
        for z in (backup.ORIGINAL, backup.FLOWS):
            if z in self.files:
                out.update(backup.unzip(self.files[z]))
        return out


# ---------------- loading the snapshot and its backup ----------------

def _snapshot_record(org, name: str) -> dict:
    where = f"Id = '{name}'" if not name.upper().startswith("AS-") else f"Name = '{name}'"
    rows = org.query("SELECT Id, Name, Status__c, Service_Version__c, Backup_File_Id__c, Backup_Sha256__c, "
                     "Restore_Deploy_Ids__c, Verified_At__c, Restore_Check_Deploy_Id__c, Deactivate_Deploy_Ids__c, "
                     "Lease_Holders__c, Lease_Expires_At__c "
                     f"FROM Automation_Snapshot__c WHERE {where}")
    if not rows:
        raise NotRestorable(f"snapshot {name} not found")
    return rows[0]


def load(org, name: str, backup_root: Path, source: str = "auto") -> Loaded:
    """source: auto (local copy, else the Salesforce File), local, file, or both (both must be valid and agree)."""
    rec = _snapshot_record(org, name)
    if rec["Status__c"] in NOT_RESTORABLE:
        raise NotRestorable(f"{rec['Name']} is {rec['Status__c']}: it never captured a complete backup")
    if (rec.get("Service_Version__c") or "") == "phase-41d":
        raise NotRestorable(f"{rec['Name']} was captured by 41d, whose original.zip also holds flow XML; take a new "
                            "snapshot (nothing was ever switched off with it)")
    sha = rec.get("Backup_Sha256__c")
    copies: dict[str, dict[str, bytes]] = {}
    errors: list[str] = []
    if source in ("auto", "local", "both"):
        try:
            copies["local"] = backup.load_local(backup_root, rec["Name"], sha)
        except BackupInvalid as ex:
            errors.append(str(ex))
    if source in ("file", "both") or (source == "auto" and not copies):
        try:
            if not rec.get("Backup_File_Id__c"):
                raise BackupInvalid("Salesforce File: the snapshot has no Backup File Id")
            copies["file"] = backup.load_bundle(org.download_file(rec["Backup_File_Id__c"]), sha)
        except BackupInvalid as ex:
            errors.append(str(ex))
    if errors and (source == "both" or not copies):
        raise BackupInvalid("; ".join(errors))
    if source == "both" and copies["local"][backup.MANIFEST] != copies["file"][backup.MANIFEST]:
        raise BackupInvalid("the local copy and the Salesforce File hold different backups")
    used = "local" if "local" in copies else "file"
    files = copies[used]

    comps = [c for c in backup.components_of(files) if c.action == DEACTIVATE]
    rows = org.query("SELECT Id, Unique_Key__c, Type__c, Full_Name__c, Action__c, State__c, Original_Sha256__c, "
                     "Deactivated_Sha256__c, Original_Active_Version__c FROM Automation_Component__c "
                     f"WHERE Snapshot__c = '{rec['Id']}'")
    records = {r["Unique_Key__c"]: r for r in rows}
    loaded = Loaded(rec, comps, records, files, used, errors)
    _cross_check(loaded)
    return loaded


def _cross_check(ld: Loaded) -> None:
    """The backup, its own files and the Salesforce records must agree on every component to bring back."""
    originals = ld.original_files()
    for c in ld.components:
        r = ld.records.get(c.unique_key(ld.id))
        if r is None or r.get("Action__c") != DEACTIVATE:
            raise BackupInvalid(f"{c.full_name}: no matching Deactivate component record on {ld.name}")
        if r.get("Original_Sha256__c") != c.sha256:
            raise BackupInvalid(f"{c.full_name}: the record's sha256 is not the backup's")
        try:
            if FINGERPRINT[c.type].digest(c, originals) != c.sha256:
                raise BackupInvalid(f"{c.full_name}: its file in the backup does not match its sha256")
        except MissingMetadata as ex:
            raise BackupInvalid(f"{c.full_name}: {ex}") from ex
        if is_flow(c):
            if not c.active_version or not c.active_version_id or r.get("Original_Active_Version__c") != c.active_version:
                raise BackupInvalid(f"{c.full_name}: captured flow version does not agree with the record")


# ---------------- the live org ----------------

@dataclass
class Live:
    sha: str | None = None                # rules and triggers
    active_version_id: str | None = None  # flows
    version_exists: bool = True           # flows: the captured version is still there
    missing: bool = False


def _retrieve_digests(org, comps: list[Component]) -> dict[str, Live]:
    out: dict[str, Live] = {}
    if not comps:
        return out
    try:
        _, data = org.retrieve(_members(comps))
        results = [(comps, backup.unzip(data))]
    except RetrieveIncomplete:
        results = []
        for g in ([c] for c in comps):  # one by one: the ones that fail are gone from the org
            try:
                _, data = org.retrieve(_members(g))
                results.append((g, backup.unzip(data)))
            except RetrieveIncomplete:
                out[g[0].full_name] = Live(missing=True)
    for group, files in results:
        for c in group:
            try:
                out[c.full_name] = Live(sha=FINGERPRINT[c.type].digest(c, files))
            except MissingMetadata:
                out[c.full_name] = Live(missing=True)
    return out


def _members(comps: list[Component]) -> dict[str, list[str]]:
    m: dict[str, list[str]] = {}
    for c in comps:
        m.setdefault(c.metadata_type, []).append(c.full_name)
    return {t: sorted(n) for t, n in m.items()}


def _quote(ids) -> str:
    return ",".join(f"'{i}'" for i in sorted(ids))


def live_state(org, comps: list[Component]) -> dict[str, Live]:
    out = _retrieve_digests(org, [c for c in comps if not is_flow(c)])
    flows = [c for c in comps if is_flow(c)]
    if flows:
        defs = {r["Id"][:15]: r for r in org.tooling_query(
            f"SELECT Id, ActiveVersionId FROM FlowDefinition WHERE Id IN ({_quote(c.salesforce_id for c in flows)})")}
        versions = {r["Id"][:15]: r for r in org.tooling_query(
            "SELECT Id, DefinitionId, VersionNumber FROM Flow "
            f"WHERE Id IN ({_quote(c.active_version_id for c in flows)})")}
        for c in flows:
            d = defs.get(c.salesforce_id[:15])
            v = versions.get(c.active_version_id[:15])
            if d is None:
                out[c.full_name] = Live(missing=True)
                continue
            exists = bool(v) and v.get("VersionNumber") == c.active_version and \
                (v.get("DefinitionId") or "")[:15] == c.salesforce_id[:15]
            out[c.full_name] = Live(active_version_id=d.get("ActiveVersionId"), version_exists=exists)
    return out


def off_digests(c: Component, rec: dict, originals: dict[str, bytes]) -> set[str]:
    """What a switched-off rule or trigger looks like: as recorded by the switch-off (41f), and as the transform of the
    original gives it."""
    h = FINGERPRINT[c.type]
    shas = {h.digest(c, h.switch_off(c, originals))}
    if rec.get("Deactivated_Sha256__c"):
        shas.add(rec["Deactivated_Sha256__c"])
    return shas


def assess(c: Component, rec: dict, live: Live, originals: dict[str, bytes]) -> tuple[str, str]:
    if live.missing:
        return DRIFTED, "not found in the org any more"
    if is_flow(c):
        if not live.version_exists:
            return DRIFTED, f"captured version {c.active_version} ({c.active_version_id}) no longer exists"
        if (live.active_version_id or "")[:15] == c.active_version_id[:15]:
            return ON, f"version {c.active_version} active"
        if live.active_version_id is None:
            return OFF, "no active version"
        return DRIFTED, f"another version is active ({live.active_version_id})"
    if live.sha == c.sha256:
        return ON, "as captured"
    if live.sha in off_digests(c, rec, originals):
        return OFF, "switched off"
    return DRIFTED, "changed since the capture"


def check_all(org, ld: Loaded) -> dict[str, tuple[str, str]]:
    live = live_state(org, ld.components)
    originals = ld.original_files()
    return {c.full_name: assess(c, ld.rec(c), live[c.full_name], originals) for c in ld.components}


# ---------------- RESTORE_CHECK ----------------

@dataclass
class CheckResult:
    name: str
    deploy: dict | None
    flows: list[str]
    states: dict[str, tuple[str, str]]


def restore_check(org, name: str, backup_root: Path, journal_db: Path, opts: Options) -> CheckResult:
    """Proves the way back before anything is switched off: both backup copies valid and identical, the org still as
    captured, a check-only deploy of original.zip at the restore test level, every captured flow version present.
    Captured -> Verified. A failure leaves the snapshot Captured, with the reason in Error__c."""
    ld = load(org, name, backup_root, source="both")
    if ld.record["Status__c"] not in ("Captured", "Verified"):
        raise NotRestorable(f"{ld.name} is {ld.record['Status__c']}: RESTORE_CHECK runs before anything is switched off")
    journal = Journal(journal_db, org, window_ref=f"{ld.id}-check-{uuid.uuid4()}")
    entry = None
    try:
        journal.resume(ld.id)
        entry = journal.start("RESTORE_CHECK", request={"source": "local+file", "members": _members(ld.components)})
        states = check_all(org, ld)
        not_on = {n: s for n, s in states.items() if s[0] != ON}
        if not_on:
            raise RestoreCheckFailed(f"the org is no longer as captured, take a new snapshot: {not_on}")
        deploy, level = None, "NoTestRun"
        rules = [c for c in ld.components if not is_flow(c)]
        if rules:
            level, tests = opts.level_for(rules)
            res = org.deploy(backup.deploy_zip(ld.files[backup.ORIGINAL], rules), True, level, tests)
            deploy = res.summary()
            if not res.success:
                raise RestoreCheckFailed(f"check-only deploy {res.job_id} failed: {res.component_failures} "
                                         f"{res.test_failures}")
        flows = [c.full_name for c in ld.components if is_flow(c)]
        journal.finish(entry, True, response={"deploy": deploy, "flows_present": flows, "states": states},
                       deploy_id=deploy and deploy["id"])
        store.update_snapshot(org, ld.id, {"Status__c": "Verified", "Verified_At__c": now_iso(), "Error__c": None,
                                           "Restore_Check_Deploy_Id__c": deploy and deploy["id"], "Test_Level__c": level})
        return CheckResult(ld.name, deploy, flows, states)
    except Exception as ex:
        if entry is not None:
            journal.finish(entry, False, response=f"{type(ex).__name__}: {ex}")
        _safe_update(org, ld.id, {"Error__c": f"RESTORE_CHECK: {type(ex).__name__}: {ex}"[:32000]})
        raise
    finally:
        journal.close()


# ---------------- restore ----------------

@dataclass
class RestoreResult:
    name: str
    status: str
    source: str
    already_on: list[str] = field(default_factory=list)
    restored: list[str] = field(default_factory=list)
    drifted: dict[str, str] = field(default_factory=dict)
    failed: dict[str, str] = field(default_factory=dict)
    deploy_ids: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)


def _safe_update(org, sobject_id: str, values: dict, sobject: str = store.SNAPSHOT) -> None:
    try:
        org.update(sobject, sobject_id, values)
    except Exception:  # noqa: BLE001 - the error being reported matters more
        pass


def _retry(fn, attempts: int, backoff_s: float, on_attempt):
    last = None
    for n in range(1, max(1, attempts) + 1):
        try:
            return on_attempt(n, fn())
        except Exception as ex:  # noqa: BLE001 - retried, then re-raised
            last = ex
            if n < attempts:
                time.sleep(backoff_s * n)
    raise last


def restore(org, name: str, backup_root: Path, journal_db: Path, opts: Options, source: str = "auto",
            force: bool = False) -> RestoreResult:
    """force: restore even while batches hold the window (the console's "Restore now" with confirmation, recovery of a
    window whose holders are gone, and the window's own last release)."""
    ld = load(org, name, backup_root, source)
    if not force:
        check_not_held(ld.record)
    prior = ld.record["Status__c"]
    journal = Journal(journal_db, org, window_ref=f"{ld.id}-restore-{uuid.uuid4()}")
    res = RestoreResult(ld.name, prior, ld.source, problems=list(ld.problems))
    entry = None
    try:
        journal.resume(ld.id)
        store.update_snapshot(org, ld.id, {"Status__c": "Restoring", "Lease_Holders__c": "[]",
                                           "Lease_Expires_At__c": iso_in(opts.lease_minutes)})
        originals = ld.original_files()

        entry = journal.start("DRIFT_CHECK", request={"source": ld.source})
        states = check_all(org, ld)
        journal.finish(entry, True, response=states)
        by = {c.full_name: c for c in ld.components}
        to_restore = [by[n] for n, (s, _) in states.items() if s == OFF]
        res.already_on = sorted(n for n, (s, _) in states.items() if s == ON)
        res.drifted = {n: why for n, (s, why) in states.items() if s == DRIFTED}

        rules = [c for c in to_restore if not is_flow(c)]
        if rules:
            level, tests = opts.level_for(rules)
            data = backup.deploy_zip(ld.files[backup.ORIGINAL], rules)

            def deploy_attempt(n, r):
                if not r.success:
                    raise RuntimeError(f"deploy {r.job_id} failed: {r.component_failures} {r.test_failures}")
                return r

            def attempt():
                e = journal.start("RESTORE", request={"members": _members(rules), "test_level": level,
                                                      "whole_original_zip": data == ld.files[backup.ORIGINAL]})
                try:
                    r = org.deploy(data, False, level, tests)
                except Exception as ex:
                    journal.finish(e, False, response=f"{type(ex).__name__}: {ex}")
                    raise
                res.deploy_ids.append(r.job_id)
                journal.finish(e, r.success, response=r.summary(), deploy_id=r.job_id)
                return r
            try:
                _retry(attempt, opts.attempts, opts.backoff_s, deploy_attempt)
            except Exception as ex:  # noqa: BLE001 - recorded per component below
                for c in rules:
                    res.failed[c.full_name] = f"{type(ex).__name__}: {ex}"

        for c in (c for c in to_restore if is_flow(c)):
            def flow_attempt(c=c):
                e = journal.start("RESTORE", request={"flow": c.full_name, "definition_id": c.salesforce_id,
                                                      "version_number": c.active_version},
                                  component_key=c.unique_key(ld.id), component_id=ld.rec(c)["Id"])
                try:
                    org.flow_set_active_version(c.salesforce_id, int(c.active_version))
                except Exception as ex:
                    journal.finish(e, False, response=f"{type(ex).__name__}: {ex}")
                    raise
                journal.finish(e, True)
            try:
                _retry(flow_attempt, opts.attempts, opts.backoff_s, lambda n, r: r)
            except Exception as ex:  # noqa: BLE001
                res.failed[c.full_name] = f"{type(ex).__name__}: {ex}"

        entry = journal.start("VERIFY_ON")
        after = check_all(org, ld)
        journal.finish(entry, True, response=after)
        for c in to_restore:
            if c.full_name not in res.failed:
                if after[c.full_name][0] == ON:
                    res.restored.append(c.full_name)
                else:
                    res.failed[c.full_name] = f"still {after[c.full_name][0]} after the restore: {after[c.full_name][1]}"
        res.restored.sort()

        for c in ld.components:
            rid, n = ld.rec(c)["Id"], c.full_name
            if n in res.failed:
                _safe_update(org, rid, {"State__c": "Failed", "Error__c": res.failed[n][:32000]}, store.COMPONENT)
            elif n in res.drifted:
                _safe_update(org, rid, {"State__c": "Drifted", "Error__c": res.drifted[n]}, store.COMPONENT)
            elif ld.rec(c).get("State__c") != "Restored" or n in res.restored:
                _safe_update(org, rid, {"State__c": "Restored", "Error__c": None}, store.COMPONENT)

        res.status = "Restore Failed" if res.failed else "Drifted" if res.drifted else "Restored"
        values = {"Status__c": res.status, "Lease_Expires_At__c": None,
                  "Error__c": (f"failed: {res.failed}; " if res.failed else "") + (f"drifted: {res.drifted}" if res.drifted else "") or None}
        if res.status == "Restored":
            values["Restored_At__c"] = now_iso()
        if res.deploy_ids:
            values["Restore_Deploy_Ids__c"] = ",".join(filter(None, [ld.record.get("Restore_Deploy_Ids__c"),
                                                                     *res.deploy_ids]))[-255:]
        store.update_snapshot(org, ld.id, values)
        return res
    except Exception as ex:
        if entry is not None and journal.is_open(entry):
            journal.finish(entry, False, response=f"{type(ex).__name__}: {ex}")
        status = "Restore Failed" if prior in WINDOW_OPEN or any(
            r.get("State__c") in ("Deactivated", "Failed") for r in ld.records.values()) else prior
        _safe_update(org, ld.id, {"Status__c": status, "Lease_Expires_At__c": None,
                                  "Error__c": f"restore: {type(ex).__name__}: {ex}"[:32000]})
        raise
    finally:
        journal.close()


__all__ = ["restore_check", "restore", "load", "check_all", "Options", "NotRestorable", "RestoreCheckFailed",
           "BackupInvalid", "ON", "OFF", "DRIFTED"]
