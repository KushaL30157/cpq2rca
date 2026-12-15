"""Phase 41 command-line tool. Needs only migration-service/.env and the org: no FastAPI, no batch.

    python -m app.automation.cli discover [--json]     read-only: what a window would do
    python -m app.automation.cli snapshot              capture + back up (nothing is switched off)
    python -m app.automation.cli verify --snapshot AS-00001           RESTORE_CHECK: Captured -> Verified (check-only deploy)
    python -m app.automation.cli deactivate --snapshot AS-00001 [--lease-minutes 30]   switch off (gate, then a manual window)
    python -m app.automation.cli release --snapshot AS-00001 [--holder manual:<who>]   drop your own hold (the last restores)
    python -m app.automation.cli restore --snapshot AS-00001 [--source auto|local|file] [--force]
    python -m app.automation.cli recover                              one recovery pass (what the service does at start)
    python -m app.automation.cli status [--snapshot AS-00001]

A restore changes only what is switched off: a component already as captured is left alone, a drifted one is reported
and not touched. Batches do capture -> verify -> deactivate -> restore themselves when AUTOMATION_CONTROL_ENABLED.
"""
import argparse
import json
import sys

from app.automation.deactivate import GateClosed, PrepFailed, deactivate, release_manual
from app.automation.discover import discover
from app.automation.models import DEACTIVATE, EXCLUDED, MANAGED, REPORT_ONLY
from app.automation.org import OrgApi
from app.automation.restore import BackupInvalid, NotRestorable, Options, RestoreCheckFailed, restore, restore_check
from app.automation.snapshot import WrongOrg, capture, check_org
from app.core.config import get_settings


def _print_discovery(d) -> None:
    rep = d.report()
    print(f"Scope objects ({len(d.scope)}): {', '.join(d.scope)}")
    for action in (DEACTIVATE, EXCLUDED, MANAGED, REPORT_ONLY):
        rows = d.by_action(action)
        print(f"\n{action} ({len(rows)})")
        for c in rows:
            extra = f" v{c.active_version} of {len(c.versions)}" if c.active_version else ""
            why = f"  [{c.exclusion_reason}]" if action == EXCLUDED else ""
            print(f"  {c.type:<15} {c.full_name:<60} {c.object or '-'}{extra}{why}")
    if rep["unmatched_exclusions"]:
        print(f"\nExclusions that matched nothing (check names): {', '.join(rep['unmatched_exclusions'])}")


def _print_restore(res) -> int:
    print(f"{res.name}: {res.status} (backup read from the {res.source} copy)")
    for p in res.problems:
        print(f"  note: {p}")
    print(f"  already as captured ({len(res.already_on)}): {', '.join(res.already_on) or '-'}")
    print(f"  restored ({len(res.restored)}): {', '.join(res.restored) or '-'}")
    for n, why in res.drifted.items():
        print(f"  DRIFTED, not touched: {n}: {why}")
    for n, why in res.failed.items():
        print(f"  FAILED: {n}: {why}")
    if res.deploy_ids:
        print(f"  deploys: {', '.join(res.deploy_ids)}")
    return 0 if res.status == "Restored" else 2


def main(argv: list[str] | None = None) -> int:
    try:
        return _main(argv)
    except (WrongOrg, NotRestorable, BackupInvalid, RestoreCheckFailed, GateClosed, PrepFailed) as ex:
        print(f"{type(ex).__name__}: {ex}", file=sys.stderr)
        return 1


def _main(argv: list[str] | None) -> int:
    p = argparse.ArgumentParser(prog="python -m app.automation.cli")
    sub = p.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("discover")
    d.add_argument("--json", action="store_true")
    sub.add_parser("snapshot")
    v = sub.add_parser("verify")
    v.add_argument("--snapshot", required=True)
    o = sub.add_parser("deactivate")
    o.add_argument("--snapshot", required=True)
    o.add_argument("--lease-minutes", type=float, default=None,
                   help="the window is restored by the service's recovery once this lease expires (default: setting)")
    rl = sub.add_parser("release", help="drop your own command-line hold; the last holder's release restores")
    rl.add_argument("--snapshot", required=True)
    rl.add_argument("--holder", help="default: manual:<your user name>, as deactivate wrote it")
    r = sub.add_parser("restore")
    r.add_argument("--snapshot", required=True)
    r.add_argument("--source", choices=["auto", "local", "file"], default="auto")
    r.add_argument("--force", action="store_true", help="restore even while batches hold the window")
    sub.add_parser("recover")
    s = sub.add_parser("status")
    s.add_argument("--snapshot")
    args = p.parse_args(argv)

    settings = get_settings()
    org = OrgApi()
    check_org(org, settings.expected_org_id)

    if args.cmd == "discover":
        found = discover(org)
        print(json.dumps(found.report(), indent=2, default=str)) if args.json else _print_discovery(found)
        return 0

    if args.cmd == "snapshot":
        res = capture(org, settings.automation_backup_dir, settings.data_dir / "automation.db", settings.expected_org_id)
        _print_discovery(res.discovery)
        print(f"\n{res.name} ({res.snapshot_id}) Captured.")
        print(f"  backup folder : {res.backup_folder}")
        print(f"  Salesforce File: {res.backup_file_id}")
        print(f"  original.zip sha256: {res.original_sha256 or '(nothing to back up)'}")
        print("  Nothing was switched off.")
        return 0

    db = settings.data_dir / "automation.db"
    if args.cmd == "verify":
        chk = restore_check(org, args.snapshot, settings.automation_backup_dir, db, Options.from_settings(settings))
        print(f"{chk.name} Verified.")
        for n, (state, why) in sorted(chk.states.items()):
            print(f"  {state:<8} {n}  ({why})")
        if chk.deploy:
            print(f"  check-only deploy {chk.deploy['id']}: {chk.deploy['status']}, test level {chk.deploy['test_level']}, "
                  f"{chk.deploy['tests_run']} tests")
        print(f"  flow versions present: {', '.join(chk.flows) or '-'}")
        return 0

    if args.cmd == "deactivate":
        import getpass
        off = deactivate(org, args.snapshot, settings.automation_backup_dir, db, Options.from_settings(settings),
                         holders=[f"manual:{getpass.getuser()}"],
                         lease_minutes=args.lease_minutes or settings.automation_lease_minutes)
        print(f"{off.name}: Active Window. Switched off ({len(off.switched_off)}): {', '.join(off.switched_off) or '-'}")
        if off.deploy_ids:
            print(f"  deploys: {', '.join(off.deploy_ids)}")
        for n, same in off.computed_off_matches_live.items():
            print(f"  {n}: live switched-off sha256 {'equals' if same else 'DIFFERS FROM'} the computed one")
        print(f"  Restore with: python -m app.automation.cli restore --snapshot {off.name}")
        return 0

    if args.cmd == "release":
        import getpass
        holder = args.holder or f"manual:{getpass.getuser()}"
        remaining, res = release_manual(org, args.snapshot, settings.automation_backup_dir, db,
                                        Options.from_settings(settings), holder)
        if res is None:
            print(f"{args.snapshot}: {holder} released; still held by {remaining}. The last holder's release restores.")
            return 0
        print(f"{args.snapshot}: {holder} released, the last holder: restoring.")
        return _print_restore(res)

    if args.cmd == "restore":
        return _print_restore(restore(org, args.snapshot, settings.automation_backup_dir, db,
                                      Options.from_settings(settings), args.source, force=args.force))

    if args.cmd == "recover":
        from app.automation import recovery
        from app.automation.window import WindowManager
        done = recovery.recover(WindowManager(settings, lambda: org), startup=False)
        print(json.dumps(done, indent=2) if done else "Nothing to recover: no window with an expired or missing lease.")
        return 0

    where = f"WHERE Name = '{args.snapshot}'" if args.snapshot else "ORDER BY CreatedDate DESC LIMIT 1"
    rows = org.query("SELECT Id, Name, Status__c, Captured_At__c, Component_Count__c, Deactivated_Count__c, "
                     "Lease_Holders__c, Lease_Expires_At__c, "
                     f"Backup_File_Id__c, Backup_Sha256__c, Error__c FROM Automation_Snapshot__c {where}")
    if not rows:
        print("No snapshot found.")
        return 1
    snap = rows[0]
    print(json.dumps({k: v for k, v in snap.items() if k != "attributes"}, indent=2))
    comps = org.query("SELECT Type__c, Full_Name__c, Action__c, State__c, Original_Active_Version__c FROM "
                      f"Automation_Component__c WHERE Snapshot__c = '{snap['Id']}' ORDER BY Action__c, Full_Name__c")
    for c in comps:
        print(f"  {c['Action__c']:<11} {c['State__c']:<11} {c['Type__c']:<15} {c['Full_Name__c']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
