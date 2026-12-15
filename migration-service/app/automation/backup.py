"""Backup (Phase 41 section 8, D-170): three copies, each enough to restore without the migration service.

Local folder AUTOMATION_BACKUP_DIR/<AS-nnnnn>/:
  original.zip        validation rules, workflow rules and triggers exactly as the org returned them; deployable as-is
                      (sf project deploy start --metadata-dir original.zip --single-package). No flows in it.
  flows.zip           the active version of each flow, for disaster recovery only. Never deployed by a restore:
                      deploying flow XML can create a new version; flows are restored by reactivating the version number.
  restore_plan.json   what a restore does: the metadata in original.zip, and each flow's definition + version number
  snapshot.json       every captured component with all its versions
  discovery.json      the discovery report (Deactivate / Excluded / Managed / ReportOnly)
  manifest.json       sha256 of each file above
The Salesforce File on the snapshot record is <AS-nnnnn>-automation-backup.zip, holding the same files.
original.zip itself is kept pristine (nothing added to it), so it deploys exactly as retrieved.
"""
import io
import json
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path

from app.automation.handlers import FINGERPRINT, drop_blocks, sha256
from app.automation.models import FLOW, PROCESS_BUILDER, VALIDATION_RULE, WORKFLOW_RULE, Component, Version

ORIGINAL = "original.zip"
FLOWS = "flows.zip"
MANIFEST = "manifest.json"
RUNBOOK = "docs/phases/Phase-41-Restore-Runbook.md"


class BackupInvalid(RuntimeError):
    """A backup copy is missing, or does not match its manifest or the snapshot record."""


def is_flow(c: Component) -> bool:
    return c.type in (FLOW, PROCESS_BUILDER)


@dataclass
class Bundle:
    name: str
    files: dict[str, bytes]
    manifest: dict[str, str]
    original_sha256: str | None
    zip_bytes: bytes

    @property
    def zip_sha256(self) -> str:
        return sha256(self.zip_bytes)


def restore_plan(name: str, deactivate: list[Component], members: dict[str, list[str]], original_sha: str | None) -> dict:
    flows = [{"full_name": c.full_name, "definition_id": c.salesforce_id, "version_number": c.active_version,
              "version_id": c.active_version_id} for c in deactivate if is_flow(c)]
    deployable = {t: n for t, n in members.items() if t != "Flow"}
    return {
        "snapshot": name,
        "metadata": {"zip": ORIGINAL if deployable else None, "sha256": original_sha, "members": deployable},
        "flows": flows,
        "how_to_restore_by_hand": [
            f"Preferred: python -m app.automation.cli restore --snapshot {name}",
            f"By hand: follow {RUNBOOK} (tested sf CLI commands).",
            "1. Check the sha256 of original.zip against metadata.sha256 here and the snapshot's Backup SHA-256.",
            "2. Deploy original.zip unchanged: sf project deploy start --metadata-dir original.zip --single-package "
            "--target-org <org> --test-level <level> --wait 30",
            "3. For each entry in flows: PATCH tooling/sobjects/FlowDefinition/<definition_id> with "
            "{\"Metadata\": {\"activeVersionNumber\": <version_number>}} (sf api request rest), or activate that "
            "version in Setup > Flows. Never deploy flows.zip.",
            "4. Check: every rule and trigger Active; every flow's ActiveVersionId = version_id.",
        ],
    }


def build(name: str, original_zip: bytes | None, components: list[Component], discovery_report: dict,
          plan: dict, flows_zip: bytes | None = None) -> Bundle:
    files: dict[str, bytes] = {}
    if original_zip is not None:
        files[ORIGINAL] = original_zip
    if flows_zip is not None:
        files[FLOWS] = flows_zip
    files["restore_plan.json"] = json.dumps(plan, indent=2).encode("utf-8")
    files["snapshot.json"] = json.dumps({"snapshot": name, "components": [c.to_dict() for c in components]},
                                        indent=2, default=str).encode("utf-8")
    files["discovery.json"] = json.dumps(discovery_report, indent=2, default=str).encode("utf-8")
    manifest = {n: sha256(b) for n, b in files.items()}
    files[MANIFEST] = json.dumps(manifest, indent=2).encode("utf-8")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for n in sorted(files):
            z.writestr(n, files[n])
    return Bundle(name, files, manifest, manifest.get(ORIGINAL), buf.getvalue())


def write_local(root: Path, bundle: Bundle) -> Path:
    folder = root / bundle.name
    if folder.exists() and any(folder.iterdir()):
        raise FileExistsError(f"{folder} already holds a backup; a snapshot's backup is never overwritten")
    folder.mkdir(parents=True, exist_ok=True)
    for n, b in bundle.files.items():
        (folder / n).write_bytes(b)
    (folder / f"{bundle.name}-automation-backup.zip").write_bytes(bundle.zip_bytes)
    return folder


def verify_files(files: dict[str, bytes], manifest: dict[str, str]) -> list[str]:
    """Names whose content does not match the manifest (empty = all good)."""
    return [n for n, h in manifest.items() if n not in files or sha256(files[n]) != h]


def verify_local(folder: Path, manifest: dict[str, str]) -> list[str]:
    return verify_files({n: (folder / n).read_bytes() for n in manifest if (folder / n).exists()}, manifest)


def unzip(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return {n: z.read(n) for n in z.namelist()}


def zip_files(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for n in sorted(files):
            z.writestr(n, files[n])
    return buf.getvalue()


# ---------------- reading a backup back (41e) ----------------

def _checked(files: dict[str, bytes], where: str, original_sha: str | None) -> dict[str, bytes]:
    if MANIFEST not in files:
        raise BackupInvalid(f"{where}: no {MANIFEST}")
    manifest = json.loads(files[MANIFEST])
    bad = verify_files(files, manifest)
    if bad:
        raise BackupInvalid(f"{where}: files do not match the manifest: {bad}")
    if manifest.get(ORIGINAL) != original_sha:
        raise BackupInvalid(f"{where}: original.zip sha256 {manifest.get(ORIGINAL)} is not the snapshot's {original_sha}")
    return files


def load_local(root: Path, name: str, original_sha: str | None) -> dict[str, bytes]:
    folder = root / name
    if not (folder / MANIFEST).exists():
        raise BackupInvalid(f"local copy {folder}: not found")
    manifest = json.loads((folder / MANIFEST).read_bytes())
    files = {n: (folder / n).read_bytes() for n in [*manifest, MANIFEST] if (folder / n).exists()}
    return _checked(files, f"local copy {folder}", original_sha)


def load_bundle(bundle_zip: bytes, original_sha: str | None) -> dict[str, bytes]:
    try:
        files = unzip(bundle_zip)
    except zipfile.BadZipFile as ex:
        raise BackupInvalid(f"Salesforce File: not a zip ({ex})") from ex
    return _checked(files, "Salesforce File", original_sha)


def components_of(files: dict[str, bytes]) -> list[Component]:
    out = []
    for d in json.loads(files["snapshot.json"])["components"]:
        versions = [Version(**v) for v in d.pop("versions", [])]
        out.append(Component(**d, versions=versions))
    return out


def package_xml(members: dict[str, list[str]], api_version: str) -> bytes:
    types = "".join("    <types>\n" + "".join(f"        <members>{m}</members>\n" for m in sorted(names)) +
                    f"        <name>{t}</name>\n    </types>\n" for t, names in sorted(members.items()))
    return (f'<?xml version="1.0" encoding="UTF-8"?>\n<Package xmlns="http://soap.sforce.com/2006/04/metadata">\n'
            f"{types}    <version>{api_version}</version>\n</Package>\n").encode("utf-8")


def deploy_zip(original_zip: bytes, chosen: list[Component]) -> bytes | None:
    """What a restore deploys: original.zip unchanged when it is exactly the chosen components; otherwise a package
    cut from it that holds only the chosen rules and triggers (a drifted one is left out, never overwritten).
    Flows are never in it. None when nothing is chosen."""
    chosen = [c for c in chosen if not is_flow(c)]
    if not chosen:
        return None
    files = unzip(original_zip)
    members: dict[str, list[str]] = {}
    for c in chosen:
        members.setdefault(c.metadata_type, []).append(c.full_name)
    pkg = files.get("package.xml", b"").decode("utf-8")
    original_members: dict[str, list[str]] = {}
    for block in re.findall(r"<types>(.*?)</types>", pkg, re.S):
        t = re.search(r"<name>(.*?)</name>", block).group(1)
        original_members[t] = sorted(re.findall(r"<members>(.*?)</members>", block))
    if original_members == {t: sorted(n) for t, n in members.items()}:
        return original_zip
    out: dict[str, bytes] = {}
    keep_rules: dict[str, set[str]] = {}
    for c in chosen:
        handler = FINGERPRINT[c.type]
        for p in handler.paths(c):
            if p not in files:
                raise BackupInvalid(f"original.zip has no {p} for {c.full_name}")
            out[p] = files[p]
        if c.type in (VALIDATION_RULE, WORKFLOW_RULE):
            keep_rules.setdefault(handler.path(c), set()).add(handler.rule(c))
    for path, names in keep_rules.items():
        container = "validationRules" if path.startswith("objects/") else "rules"
        out[path] = drop_blocks(files[path].decode("utf-8"), container, names).encode("utf-8")
    version = re.search(r"<version>(.*?)</version>", pkg)
    out["package.xml"] = package_xml(members, version.group(1) if version else "68.0")
    return zip_files(out)
