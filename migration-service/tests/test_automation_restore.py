"""Phase 41e: RESTORE_CHECK, drift check and restore, offline against the fake org's live state."""
import json

import pytest

from app.automation import backup
from app.automation.backup import BackupInvalid
from app.automation.restore import NotRestorable, Options, RestoreCheckFailed, restore, restore_check
from app.automation.snapshot import capture
from tests.automation_fakes import ORIGINAL_FILES, FakeOrg, unzip

VR = "QuoteLineItem.Price_Override_Not_Negative"
TRIGGER = "RLM_QuoteLineItemRampTrigger"
FLOW = "RLM_Update_Quote_Billing_Info_From_Opportunity_Account"
FLOW_DEF = "300dN00000SSrivQAD"
OPTS = Options(test_level="RunSpecifiedTests", tests=["RampTest"], attempts=3, backoff_s=0)


@pytest.fixture
def env(tmp_path):
    org = FakeOrg()
    res = capture(org, tmp_path / "backups", tmp_path / "automation.db", "00DdN000012SXAg")
    return org, res, tmp_path


def do_restore(env, **kw):
    org, res, tmp = env
    return restore(org, res.name, tmp / "backups", tmp / "automation.db", kw.pop("opts", OPTS), **kw)


def do_check(env):
    org, res, tmp = env
    return restore_check(org, res.name, tmp / "backups", tmp / "automation.db", OPTS)


def states(org):
    return {r["Full_Name__c"]: r["State__c"] for r in org.records["Automation_Component__c"].values()
            if r["Action__c"] == "Deactivate"}


def steps(org):
    return [(j["Sequence__c"], j["Step__c"], j["Status__c"]) for j in org.journal()]


# ---------------- RESTORE_CHECK ----------------

def test_restore_check_proves_the_way_back_and_verifies_the_snapshot(env):
    org, res, _ = env
    chk = do_check(env)
    snap = org.snapshot()
    assert snap["Status__c"] == "Verified" and snap["Verified_At__c"] and snap["Test_Level__c"] == "RunSpecifiedTests"
    (dep,) = org.deploys
    assert dep["check_only"] is True and dep["tests"] == ["RampTest"]            # a trigger is in it: tests run
    assert dep["files"] == unzip((res.backup_folder / "original.zip").read_bytes())  # original.zip, unchanged
    assert snap["Restore_Check_Deploy_Id__c"] == chk.deploy["id"]
    assert chk.flows == [FLOW] and {s for s, _ in chk.states.values()} == {"on"}
    # the journal continues the capture's sequence
    assert steps(org)[-1] == (5, "RESTORE_CHECK", "Succeeded")
    assert org.retrieve_files == ORIGINAL_FILES and org.flow_calls == []      # nothing changed in the org


def test_restore_check_fails_when_the_org_changed_since_capture(env):
    org, _, _ = env
    org.switch_off_trigger()
    with pytest.raises(RestoreCheckFailed, match="no longer as captured"):
        do_check(env)
    snap = org.snapshot()
    assert snap["Status__c"] == "Captured" and "RESTORE_CHECK" in snap["Error__c"]
    assert org.deploys == [] and steps(org)[-1][1:] == ("RESTORE_CHECK", "Failed")


def test_restore_check_fails_on_a_failing_check_only_deploy(env):
    org, _, _ = env
    org.deploy_failures = 1
    with pytest.raises(RestoreCheckFailed, match="check-only deploy"):
        do_check(env)
    assert org.snapshot()["Status__c"] == "Captured"


def test_restore_check_needs_both_backup_copies(env):
    org, res, _ = env
    (res.backup_folder / "snapshot.json").write_text("{}")
    with pytest.raises(BackupInvalid, match="local copy"):
        do_check(env)
    assert org.deploys == []


# ---------------- restore ----------------

def test_restore_with_nothing_switched_off_changes_nothing(env):
    org, _, _ = env
    r = do_restore(env)
    assert r.status == "Restored" and r.restored == [] and sorted(r.already_on) == sorted([VR, TRIGGER, FLOW])
    assert org.deploys == [] and org.flow_calls == [] and org.retrieve_files == ORIGINAL_FILES
    assert org.snapshot()["Status__c"] == "Restored" and set(states(org).values()) == {"Restored"}
    assert [s[1:] for s in steps(org)[-2:]] == [("DRIFT_CHECK", "Succeeded"), ("VERIFY_ON", "Succeeded")]


def test_restore_brings_back_exactly_what_was_switched_off(env):
    org, res, _ = env
    org.switch_off_rule()
    org.switch_off_trigger()
    org.flow_active[FLOW_DEF] = None
    r = do_restore(env)
    assert r.status == "Restored" and r.restored == sorted([VR, TRIGGER, FLOW])
    (dep,) = org.deploys
    assert dep["check_only"] is False and dep["test_level"] == "RunSpecifiedTests"
    assert dep["files"] == unzip((res.backup_folder / "original.zip").read_bytes())   # the whole original.zip
    assert org.flow_calls == [(FLOW_DEF, 2)] and org.flow_active[FLOW_DEF] == "301A2"   # the captured version
    assert org.retrieve_files == ORIGINAL_FILES                                          # byte for byte
    snap = org.snapshot()
    assert snap["Status__c"] == "Restored" and snap["Restored_At__c"] and snap["Restore_Deploy_Ids__c"] == r.deploy_ids[0]
    assert [s[1:] for s in steps(org)[-4:]] == [("DRIFT_CHECK", "Succeeded"), ("RESTORE", "Succeeded"),
                                                ("RESTORE", "Succeeded"), ("VERIFY_ON", "Succeeded")]


def test_a_drifted_rule_is_reported_and_never_overwritten(env):
    org, _, _ = env
    org.switch_off_trigger()
    path = "objects/QuoteLineItem.object"
    org.retrieve_files[path] = org.retrieve_files[path].replace("UnitPrice &lt; 0", "UnitPrice &lt; 10")  # edited
    edited = org.retrieve_files[path]
    r = do_restore(env)
    assert r.status == "Drifted" and r.restored == [TRIGGER] and list(r.drifted) == [VR]
    (dep,) = org.deploys
    assert sorted(dep["files"]) == ["package.xml", f"triggers/{TRIGGER}.trigger", f"triggers/{TRIGGER}.trigger-meta.xml"]
    assert b"<members>RLM_QuoteLineItemRampTrigger</members>" in dep["files"]["package.xml"]
    assert org.retrieve_files[path] == edited                                         # not touched
    assert states(org)[VR] == "Drifted" and states(org)[TRIGGER] == "Restored"
    assert org.snapshot()["Status__c"] == "Drifted" and VR in org.snapshot()["Error__c"]


def test_a_rule_only_restore_runs_no_tests_and_keeps_the_objects_other_rules_out(env):
    org, _, _ = env
    org.switch_off_rule()
    r = do_restore(env)
    assert r.restored == [VR]
    (dep,) = org.deploys
    assert dep["test_level"] == "NoTestRun" and dep["tests"] is None
    obj = dep["files"]["objects/QuoteLineItem.object"].decode()
    assert "Price_Override_Not_Negative" in obj and "Other_Rule" not in obj and obj.rstrip().endswith("</CustomObject>")


def test_another_active_flow_version_is_drift(env):
    org, _, _ = env
    org.flow_active[FLOW_DEF] = "301A3"
    r = do_restore(env)
    assert r.drifted == {FLOW: "another version is active (301A3)"} and org.flow_calls == []
    assert org.flow_active[FLOW_DEF] == "301A3"


def test_a_deleted_rule_is_drift_and_the_rest_is_restored(env):
    org, _, _ = env
    org.switch_off_trigger()
    org.retrieve_files["objects/QuoteLineItem.object"] = org.retrieve_files["objects/QuoteLineItem.object"].replace(
        "Price_Override_Not_Negative", "Renamed_Rule")
    r = do_restore(env)
    assert r.drifted == {VR: "not found in the org any more"} and r.restored == [TRIGGER]


def test_a_failed_deploy_is_retried(env):
    org, _, _ = env
    org.switch_off_trigger()
    org.deploy_failures = 1
    r = do_restore(env)
    assert r.status == "Restored" and len(org.deploys) == 2
    assert [s[1:] for s in steps(org) if s[1] == "RESTORE"] == [("RESTORE", "Failed"), ("RESTORE", "Succeeded")]


def test_a_restore_that_keeps_failing_is_restore_failed_and_flows_still_come_back(env):
    org, _, _ = env
    org.switch_off_trigger()
    org.flow_active[FLOW_DEF] = None
    org.deploy_failures = 5
    r = do_restore(env)
    assert r.status == "Restore Failed" and list(r.failed) == [TRIGGER] and r.restored == [FLOW]
    assert len(org.deploys) == 3                                       # 3 attempts
    assert states(org)[TRIGGER] == "Failed" and states(org)[FLOW] == "Restored"
    snap = org.snapshot()
    assert snap["Status__c"] == "Restore Failed" and TRIGGER in snap["Error__c"]
    # running it again once the cause is fixed finishes the job
    r2 = do_restore(env)
    assert r2.status == "Restored" and r2.restored == [TRIGGER] and org.retrieve_files == ORIGINAL_FILES


def test_a_flow_activation_is_retried(env):
    org, _, _ = env
    org.flow_active[FLOW_DEF] = None
    org.flow_failures = 2
    assert do_restore(env).restored == [FLOW] and len(org.flow_calls) == 3


def test_a_bad_local_copy_falls_back_to_the_salesforce_file(env):
    org, res, _ = env
    org.switch_off_trigger()
    (res.backup_folder / "original.zip").write_bytes(b"tampered")
    r = do_restore(env)
    assert r.source == "file" and r.status == "Restored" and "local copy" in r.problems[0]


def test_no_usable_copy_means_no_restore(env):
    org, res, _ = env
    org.switch_off_trigger()
    (res.backup_folder / "original.zip").write_bytes(b"tampered")
    org.corrupt_download = True
    with pytest.raises(BackupInvalid):
        do_restore(env)
    assert org.deploys == []


def test_the_backup_must_agree_with_the_records(env):
    org, _, _ = env
    rec = next(r for r in org.records["Automation_Component__c"].values() if r["Full_Name__c"] == TRIGGER)
    rec["Original_Sha256__c"] = "0" * 64
    with pytest.raises(BackupInvalid, match="record's sha256"):
        do_restore(env)


def test_snapshots_that_cannot_be_restored(env):
    org, _, _ = env
    snap = org.snapshot()
    snap["Status__c"] = "Abandoned"
    with pytest.raises(NotRestorable, match="Abandoned"):
        do_restore(env)
    snap["Status__c"], snap["Service_Version__c"] = "Captured", "phase-41d"
    with pytest.raises(NotRestorable, match="41d"):
        do_restore(env)


def test_restore_plan_and_runbook_never_deploy_flows(env):
    _, res, _ = env
    plan = json.loads((res.backup_folder / "restore_plan.json").read_text())
    assert "Flow" not in plan["metadata"]["members"]
    assert plan["flows"][0]["version_number"] == 2
    assert any("Never deploy flows.zip" in step for step in plan["how_to_restore_by_hand"])


def test_deploy_zip_is_original_zip_when_everything_is_chosen(env):
    _, res, _ = env
    original = (res.backup_folder / "original.zip").read_bytes()
    comps = [c for c in backup.components_of(backup.load_local(res.backup_folder.parent, res.name,
                                                               backup.sha256(original)))
             if c.action == "Deactivate"]
    assert backup.deploy_zip(original, comps) is original
    assert backup.deploy_zip(original, [c for c in comps if c.type == "Flow"]) is None
