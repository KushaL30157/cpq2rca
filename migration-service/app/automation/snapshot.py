"""Capture (41d): discover -> retrieve the originals -> back up in two stores -> record everything. Ends Captured.

Two retrieves (41e): rules and triggers into original.zip (what a restore deploys), flows into flows.zip (kept for
disaster recovery only; a flow is restored by reactivating its version number).

Nothing is switched off here. A capture that fails at any step marks the snapshot Abandoned with the error; a snapshot
that is not Captured (and, from 41e, Verified) can never be used to switch anything off.
"""
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from app.automation import backup, store
from app.automation.discover import Discovery, discover
from app.automation.handlers import FINGERPRINT, MissingMetadata
from app.automation.journal import Journal, now_iso
from app.automation.models import DEACTIVATE

SERVICE_VERSION = "phase-41e"  # 41d snapshots put flows inside original.zip; a restore refuses them


class WrongOrg(RuntimeError):
    pass


@dataclass
class CaptureResult:
    snapshot_id: str
    name: str
    discovery: Discovery
    backup_folder: Path
    backup_file_id: str
    original_sha256: str | None
    members: dict[str, list[str]] = field(default_factory=dict)


def check_org(org, expected_org_id: str) -> str:
    org_id = org.org_id
    if not org_id.startswith(expected_org_id[:15]):
        raise WrongOrg(f"connected to {org_id}, expected {expected_org_id}")
    return org_id


def members_of(comps) -> dict[str, list[str]]:
    members: dict[str, list[str]] = {}
    for c in comps:
        members.setdefault(c.metadata_type, []).append(c.full_name)
    return {t: sorted(n) for t, n in members.items()}


def capture(org, backup_root: Path, journal_db: Path, expected_org_id: str) -> CaptureResult:
    org_id = check_org(org, expected_org_id)
    journal = Journal(journal_db, org, window_ref=f"local-{uuid.uuid4()}")
    snapshot_id = name = None
    entry = None
    try:
        snapshot_id, name = store.create_snapshot(org, org_id, SERVICE_VERSION)
        journal.attach(snapshot_id)

        entry = journal.start("DISCOVER")
        found = discover(org)
        journal.finish(entry, True, response=found.report()["counts"])

        to_switch = found.by_action(DEACTIVATE)
        members = members_of(to_switch)
        zips: dict[str, bytes | None] = {backup.ORIGINAL: None, backup.FLOWS: None}
        for zip_name, part in ((backup.ORIGINAL, [c for c in to_switch if not backup.is_flow(c)]),
                               (backup.FLOWS, [c for c in to_switch if backup.is_flow(c)])):
            if not part:
                continue
            entry = journal.start("RETRIEVE", request={"zip": zip_name, "members": members_of(part)})
            job_id, data = org.retrieve(members_of(part))
            files = backup.unzip(data)
            for c in part:
                FINGERPRINT[c.type].fingerprint(c, files)
            zips[zip_name] = data
            journal.finish(entry, True, response={"zip": zip_name, "files": sorted(files)}, deploy_id=job_id)
        original_zip = zips[backup.ORIGINAL]

        store.write_components(org, snapshot_id, found.components)

        entry = journal.start("BACKUP")
        plan = backup.restore_plan(name, to_switch, members, backup.sha256(original_zip) if original_zip else None)
        bundle = backup.build(name, original_zip, found.components, found.report(), plan, zips[backup.FLOWS])
        folder = backup.write_local(backup_root, bundle)
        bad = backup.verify_local(folder, bundle.manifest)
        if bad:
            raise RuntimeError(f"local backup does not match its manifest: {bad}")
        file_id = org.upload_file(f"{name} automation backup", f"{name}-automation-backup.zip", bundle.zip_bytes,
                                  snapshot_id)
        if backup.sha256(org.download_file(file_id)) != bundle.zip_sha256:
            raise RuntimeError("the Salesforce File does not match the backup that was uploaded")
        journal.finish(entry, True, response={"folder": str(folder), "file_id": file_id, "manifest": bundle.manifest})

        store.update_snapshot(org, snapshot_id, {
            "Status__c": "Captured", "Captured_At__c": now_iso(), "Backup_File_Id__c": file_id,
            "Backup_Sha256__c": bundle.original_sha256})
        return CaptureResult(snapshot_id, name, found, folder, file_id, bundle.original_sha256, members)
    except Exception as ex:
        if entry is not None:
            journal.finish(entry, False, response=f"{type(ex).__name__}: {ex}")
        if snapshot_id:
            try:
                store.update_snapshot(org, snapshot_id, {"Status__c": "Abandoned",
                                                         "Error__c": f"{type(ex).__name__}: {ex}"[:32000]})
            except Exception:  # noqa: BLE001 - the original error matters more
                pass
        raise
    finally:
        journal.close()


__all__ = ["capture", "CaptureResult", "WrongOrg", "MissingMetadata", "members_of"]
