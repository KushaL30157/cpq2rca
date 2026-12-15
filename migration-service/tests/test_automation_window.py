"""Phase 41f: the gate, switch-off with compensation, the window (lease) and the batch hooks, offline."""
import json
import time

import pytest

from app.automation import batch as hooks
from app.automation.deactivate import GateClosed, PrepFailed, deactivate
from app.automation.restore import Options, WindowHeld, restore, restore_check
from app.automation.snapshot import capture
from app.automation.window import WindowManager
from app.core.config import Settings
from tests.automation_fakes import ORIGINAL_FILES, FakeOrg

VR = "QuoteLineItem.Price_Override_Not_Negative"
TRIGGER = "RLM_QuoteLineItemRampTrigger"
FLOW = "RLM_Update_Quote_Billing_Info_From_Opportunity_Account"
FLOW_DEF = "300dN00000SSrivQAD"
OPTS = Options(test_level="NoTestRun", attempts=2, backoff_s=0)
TRIGGER_META = f"triggers/{TRIGGER}.trigger-meta.xml"
QLI = "objects/QuoteLineItem.object"


def verified(org, tmp):
    res = capture(org, tmp / "backups", tmp / "a.db", "00DdN000012SXAg")
    restore_check(org, res.name, tmp / "backups", tmp / "a.db", OPTS)
    return res


def off(org, tmp, res, **kw):
    return deactivate(org, res.name, tmp / "backups", tmp / "a.db", OPTS, **kw)


def states(org):
    return {r["Full_Name__c"]: r["State__c"] for r in org.records["Automation_Component__c"].values()
            if r["Action__c"] == "Deactivate"}


def is_original(org):
    return org.retrieve_files == ORIGINAL_FILES and org.flow_active[FLOW_DEF] == "301A2"


# ---------------- the gate ----------------

def test_switch_off_needs_a_verified_snapshot(tmp_path):
    org = FakeOrg()
    res = capture(org, tmp_path / "backups", tmp_path / "a.db", "00DdN000012SXAg")   # Captured, not Verified
    with pytest.raises(GateClosed, match="only a Verified snapshot"):
        off(org, tmp_path, res)
    assert org.deploys == [] and org.flow_calls == []


def test_switch_off_needs_both_backup_copies(tmp_path):
    org = FakeOrg()
    res = verified(org, tmp_path)
    org.corrupt_download = True
    with pytest.raises(Exception, match="Salesforce File"):
        off(org, tmp_path, res)
    assert len(org.deploys) == 1 and org.flow_calls == []        # only RESTORE_CHECK's check-only deploy


def test_switch_off_refuses_while_another_window_is_open(tmp_path):
    org = FakeOrg()
    res = verified(org, tmp_path)
    org._new("Automation_Snapshot__c", {"Status__c": "Restore Failed"})
    with pytest.raises(GateClosed, match="restore it first"):
        off(org, tmp_path, res)
    assert org.flow_calls == []


def test_switch_off_refuses_when_the_org_changed_after_the_check(tmp_path):
    org = FakeOrg()
    res = verified(org, tmp_path)
    org.flow_active[FLOW_DEF] = "301A3"
    with pytest.raises(GateClosed, match="changed since RESTORE_CHECK"):
        off(org, tmp_path, res)
    assert org.snapshot()["Status__c"] == "Verified" and "switch-off refused" in org.snapshot()["Error__c"]
    assert [d["check_only"] for d in org.deploys] == [True]


# ---------------- switch-off and restore ----------------

def test_switch_off_then_restore_round_trip(tmp_path):
    org = FakeOrg()
    res = verified(org, tmp_path)
    r = off(org, tmp_path, res, batch_id="B1")
    assert r.switched_off == sorted([VR, TRIGGER, FLOW])
    dep = org.deploys[-1]
    assert dep["check_only"] is False
    assert b"<active>false</active>" in dep["files"][QLI] and b"<status>Inactive</status>" in dep["files"][TRIGGER_META]
    assert org.flow_calls == [(FLOW_DEF, 0)] and org.flow_active[FLOW_DEF] is None
    assert "<status>Inactive</status>" in org.retrieve_files[TRIGGER_META]
    assert r.computed_off_matches_live == {VR: True, TRIGGER: True}
    snap = org.snapshot()
    assert snap["Status__c"] == "Active Window" and snap["Deactivated_At__c"] and snap["Deactivate_Deploy_Ids__c"]
    assert set(states(org).values()) == {"Deactivated"}
    comps = {c["Full_Name__c"]: c for c in org.records["Automation_Component__c"].values()}
    assert comps[TRIGGER]["Deactivated_Sha256__c"] and FLOW not in [n for n, c in comps.items()
                                                                     if c.get("Deactivated_Sha256__c")]
    steps = [(j["Step__c"], j["Status__c"]) for j in org.journal()][-4:]
    assert steps == [("GATE", "Succeeded"), ("DEACTIVATE", "Succeeded"), ("DEACTIVATE", "Succeeded"),
                     ("VERIFY_OFF", "Succeeded")]
    assert all(j.get("Batch__c") == "B1" for j in org.journal()[-4:])

    snap = org.snapshot()
    assert json.loads(snap["Lease_Holders__c"]) == ["B1"] and snap["Lease_Expires_At__c"]   # leased before switch-off
    with pytest.raises(WindowHeld, match="held by"):        # B1 still writes: a plain restore is refused
        restore(org, res.name, tmp_path / "backups", tmp_path / "a.db", OPTS)
    assert org.flow_active[FLOW_DEF] is None
    back = restore(org, res.name, tmp_path / "backups", tmp_path / "a.db", OPTS, force=True)
    assert back.status == "Restored" and back.restored == sorted([VR, TRIGGER, FLOW]) and is_original(org)
    assert org.snapshot()["Lease_Holders__c"] == "[]" and org.snapshot()["Lease_Expires_At__c"] is None
    assert set(states(org).values()) == {"Restored"}


def test_a_failed_switch_off_deploy_is_compensated(tmp_path):
    org = FakeOrg()
    res = verified(org, tmp_path)
    org.deploy_failures = 1
    with pytest.raises(PrepFailed, match="compensated: snapshot Restored"):
        off(org, tmp_path, res)
    assert is_original(org) and org.flow_calls == []
    assert org.snapshot()["Status__c"] == "Restored" and "switch-off failed" in org.snapshot()["Error__c"]


def test_a_flow_that_fails_to_switch_off_brings_the_rules_back(tmp_path):
    org = FakeOrg()
    res = verified(org, tmp_path)
    org.flow_failures = 1
    with pytest.raises(PrepFailed, match="compensated"):
        off(org, tmp_path, res)
    assert is_original(org)                                   # rules and trigger deployed back
    assert org.deploys[-1]["check_only"] is False and len([d for d in org.deploys if not d["check_only"]]) == 2


def test_a_switch_off_that_does_not_take_effect_is_caught_by_verify_off(tmp_path):
    org = FakeOrg()
    res = verified(org, tmp_path)
    org.ignore_deploys = True                                  # the deploy "succeeds" but nothing changes
    with pytest.raises(PrepFailed, match="VERIFY_OFF"):
        off(org, tmp_path, res)
    assert org.flow_active[FLOW_DEF] == "301A2"                # the flow that was switched off is back on
    assert org.snapshot()["Status__c"] == "Restored"


# ---------------- the window ----------------

def manager(org, tmp, **kw):
    s = Settings(data_dir=tmp, automation_backup_dir=tmp / "backups", automation_apex_test_level="NoTestRun",
                 automation_restore_attempts=2, automation_retry_backoff_s=0, automation_heartbeat_s=3600,
                 expected_org_id="00DdN000012SXAg", **kw)
    return WindowManager(s, lambda: org)


def test_first_batch_opens_others_join_last_restores(tmp_path):
    org = FakeOrg()
    m = manager(org, tmp_path)
    w = m.join("B1")
    assert org.flow_active[FLOW_DEF] is None and org.snapshot()["Status__c"] == "Active Window"
    snap = org.snapshot()
    assert snap["Opened_By_Batch__c"] == "B1" and json.loads(snap["Lease_Holders__c"]) == ["B1"]
    assert snap["Lease_Expires_At__c"] > snap["Last_Heartbeat_At__c"][:19]
    assert m.join("B2") is w and len(org.records["Automation_Snapshot__c"]) == 1   # no second capture
    assert json.loads(org.snapshot()["Lease_Holders__c"]) == ["B1", "B2"]
    assert m.release("B1") is None and org.flow_active[FLOW_DEF] is None           # B2 still writing
    res = m.release("B2")
    assert res.status == "Restored" and is_original(org) and m.window is None
    assert org.snapshot()["Lease_Expires_At__c"] is None and org.snapshot()["Lease_Holders__c"] == "[]"
    assert m.release("B2") is None                                                 # twice: nothing


def test_a_window_left_open_by_an_earlier_run_blocks_a_new_one(tmp_path):
    org = FakeOrg()
    org._new("Automation_Snapshot__c", {"Status__c": "Active Window"})
    m = manager(org, tmp_path)
    with pytest.raises(PrepFailed, match="Restore it first"):
        m.join("B1")
    assert org.deploys == [] and org.flow_calls == [] and m.window is None


def test_the_heartbeat_renews_the_lease(tmp_path):
    org = FakeOrg()
    m = manager(org, tmp_path)
    m.settings.automation_heartbeat_s = 0.05
    m.join("B1")
    first = org.snapshot()["Last_Heartbeat_At__c"]
    org.snapshot()["Last_Heartbeat_At__c"] = "renewed?"
    time.sleep(0.3)
    assert org.snapshot()["Last_Heartbeat_At__c"] not in ("renewed?",) and first
    m.release("B1")


# ---------------- batch hooks ----------------

class Calls:
    def __init__(self):
        self.batch, self.jobs = [], []


@pytest.fixture
def calls(monkeypatch):
    c = Calls()
    monkeypatch.setattr(hooks.status, "set_batch", lambda sf, bid, **f: c.batch.append(f))
    monkeypatch.setattr(hooks.status, "update_jobs", lambda sf, rows: c.jobs.extend(rows))
    monkeypatch.setattr(hooks.status, "finish_batch", lambda sf, bid, hold=False: "Completed")
    return c


def test_switch_off_by_default_means_no_hook_at_all(monkeypatch, calls):
    monkeypatch.setattr(hooks, "_enabled", lambda: False)
    monkeypatch.setattr(hooks, "_manager", lambda: pytest.fail("the window must not be touched"))
    assert hooks.prepare(None, "B1", lambda: pytest.fail("jobs must not be read")) == hooks.OFF
    assert calls.batch == [] and calls.jobs == []


def test_a_batch_that_cannot_prepare_the_org_fails_its_jobs_before_any_write(monkeypatch, calls):
    class Broken:
        def join(self, b):
            raise PrepFailed("boom")
    monkeypatch.setattr(hooks, "_enabled", lambda: True)
    monkeypatch.setattr(hooks, "_manager", lambda: Broken())
    assert hooks.prepare(None, "B1", lambda: ["J1", "J2"]) == hooks.FAILED
    assert [j["Error_Code__c"] for j in calls.jobs] == ["AUTOMATION_PREP_FAILED"] * 2
    assert calls.batch[0]["Status__c"] == "Preparing Org" and "boom" in calls.batch[-1]["Automation_Error__c"]


def test_batch_joins_and_finishes(monkeypatch, calls, tmp_path):
    org = FakeOrg()
    m = manager(org, tmp_path)
    monkeypatch.setattr(hooks, "_enabled", lambda: True)
    monkeypatch.setattr(hooks, "_manager", lambda: m)
    assert hooks.prepare(None, "B1", lambda: ["J1"]) == hooks.JOINED
    assert calls.batch[-1]["Automation_Snapshot__c"] == org.snapshot()["Id"]
    assert hooks.finish(None, "B1") == "Completed" and is_original(org)
    assert calls.batch[-1] == {"Status__c": "Restoring Org"}


def test_a_restore_that_is_not_clean_marks_the_batch(monkeypatch, calls, tmp_path):
    org = FakeOrg()
    m = manager(org, tmp_path)
    monkeypatch.setattr(hooks, "_enabled", lambda: True)
    monkeypatch.setattr(hooks, "_manager", lambda: m)
    hooks.prepare(None, "B1", lambda: ["J1"])
    org.flow_active[FLOW_DEF] = "301A3"          # someone activated another version during the window
    assert hooks.finish(None, "B1") == "Completed With Errors"
    assert "Drifted" in calls.batch[-1]["Automation_Error__c"]


def test_every_journal_step_the_code_writes_is_a_picklist_value():
    # live 41f: "GATE" was not a value of the restricted picklist; the row stayed local, unmirrored
    import re
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    used = set()
    for f in (root / "app/automation").glob("*.py"):
        used |= set(re.findall(r'(?:journal|j)\.start\(\s*"([A-Z_]+)"', f.read_text(encoding="utf-8")))
        used |= set(re.findall(r'_note\([^)]*"([A-Z_]+)"', f.read_text(encoding="utf-8")))
    picklist = (root.parent / "force-app/main/default/objects/Automation_Execution_Journal__c/fields/"
                "Step__c.field-meta.xml").read_text(encoding="utf-8")
    values = set(re.findall(r"<fullName>([A-Z_]+)</fullName>", picklist))
    assert used >= {"DISCOVER", "GATE", "DEACTIVATE", "LEASE_OPEN", "RESTORE"} and used <= values, used - values


def test_lease_steps_are_journaled(tmp_path):
    org = FakeOrg()
    m = manager(org, tmp_path)
    m.join("B1")
    m.join("B2")
    m.release("B1")
    m.release("B2")
    lease = [(j["Step__c"], j.get("Batch__c")) for j in org.journal() if j["Step__c"].startswith("LEASE")]
    assert lease == [("LEASE_OPEN", "B1"), ("LEASE_JOIN", "B2"), ("LEASE_RELEASE", "B1"), ("LEASE_RELEASE", "B2")]
    seqs = [j["Sequence__c"] for j in org.journal()]
    assert seqs == sorted(set(seqs))                    # one sequence, no repeats
