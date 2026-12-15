"""Phase 41g: recovery of windows left open, the held-window guard, "Restore now" and its endpoints, offline."""
import json

import pytest
from fastapi.testclient import TestClient

from app.api import automation as automation_api
from app.api import main
from app.automation import recovery
from app.automation.deactivate import deactivate, release_manual
from app.automation.restore import NotRestorable, WindowHeld, restore
from tests.automation_fakes import ORIGINAL_FILES, FakeOrg
from tests.test_automation_window import FLOW_DEF, OPTS, manager, verified

PAST = "2020-01-01T00:00:00.000+0000"


def is_original(org):
    return org.retrieve_files == ORIGINAL_FILES and org.flow_active[FLOW_DEF] == "301A2"


def steps(org):
    return [j["Step__c"] for j in org.journal()]


def crashed_window(org, tmp_path):
    """A batch window opened by a service process that has since gone away."""
    dead = manager(org, tmp_path)
    dead.join("a1M000000000001AAA")
    dead._stop_heartbeat()
    assert org.flow_active[FLOW_DEF] is None
    return manager(org, tmp_path)               # the restarted service: no window in memory


# ---------------- recovery ----------------

def test_startup_restores_a_window_whose_batches_died_with_the_old_process(tmp_path):
    org = FakeOrg()
    fresh = crashed_window(org, tmp_path)
    assert recovery.recover(fresh, startup=False) == []          # lease still valid: a tick leaves it alone
    done = recovery.recover(fresh, startup=True)
    assert [d["status"] for d in done] == ["Restored"] and "restarted" in done[0]["reason"]
    assert is_original(org) and org.snapshot()["Status__c"] == "Restored"
    assert "RECOVER" in steps(org) and steps(org).index("RECOVER") < steps(org).index("DRIFT_CHECK")


def test_a_tick_restores_a_window_once_its_lease_expires(tmp_path):
    org = FakeOrg()
    fresh = crashed_window(org, tmp_path)
    org.snapshot()["Lease_Expires_At__c"] = PAST
    done = recovery.recover(fresh, startup=False)
    assert "lease expired" in done[0]["reason"] and is_original(org)


def test_recovery_never_touches_the_window_this_process_holds(tmp_path):
    org = FakeOrg()
    m = manager(org, tmp_path)
    m.join("a1M000000000001AAA")
    org.snapshot()["Lease_Expires_At__c"] = PAST                  # even with an expired lease on record
    assert recovery.recover(m, startup=True) == []
    assert org.flow_active[FLOW_DEF] is None
    m.release("a1M000000000001AAA")


def test_a_manual_window_waits_for_its_lease(tmp_path):
    org = FakeOrg()
    res = verified(org, tmp_path)
    deactivate(org, res.name, tmp_path / "backups", tmp_path / "a.db", OPTS, holders=["manual:ops"], lease_minutes=60)
    fresh = manager(org, tmp_path)
    assert recovery.recover(fresh, startup=True) == []            # a person holds it, lease valid
    org.snapshot()["Lease_Expires_At__c"] = PAST
    assert recovery.recover(fresh, startup=False)[0]["status"] == "Restored" and is_original(org)


def test_a_switch_off_or_restore_that_stopped_part_way_is_recovered(tmp_path):
    org = FakeOrg()
    fresh = crashed_window(org, tmp_path)
    org.snapshot().update({"Status__c": "Restoring", "Lease_Expires_At__c": None})
    assert "no lease" in recovery.recover(fresh, startup=False)[0]["reason"] and is_original(org)


def test_restore_failed_and_drifted_wait_for_a_person(tmp_path):
    org = FakeOrg()
    fresh = crashed_window(org, tmp_path)
    org.snapshot().update({"Status__c": "Restore Failed", "Lease_Expires_At__c": PAST})
    assert recovery.recover(fresh, startup=True) == [] and org.flow_active[FLOW_DEF] is None


def test_journal_rows_that_never_reached_salesforce_are_replayed(tmp_path):
    org = FakeOrg()
    m = manager(org, tmp_path)
    org.down = True                                                # every mirror write fails...
    real = org.create_one

    def flaky(sobject, row):
        if sobject == "Automation_Execution_Journal__c" and org.down:
            raise ConnectionError("org down")
        return real(sobject, row)
    org.create_one = flaky
    org.down = False
    m.join("a1M000000000001AAA")
    org.down = True
    m.release("a1M000000000001AAA")                               # the restore's journal rows stay local
    org.down = False
    before = len(org.journal())
    assert recovery.replay_journal(m._db, org) > 0 and len(org.journal()) > before
    assert recovery.replay_journal(m._db, org) == 0               # nothing twice


BATCH, JOINER, DONE = "a1M000000000001AAA", "a1M000000000002AAA", "a1M000000000003AAA"


def seed_batches(org):
    """The holder batch (still holding), a batch that links to the window, and one that already finished."""
    sid = org.snapshot()["Id"]
    org.records["Migration_Batch__c"] = {
        BATCH: {"Id": BATCH, "Name": "MB-1", "Status__c": "In Progress", "Reprice_Status__c": "In Progress"},
        JOINER: {"Id": JOINER, "Name": "MB-2", "Status__c": "Restoring Org", "Automation_Snapshot__c": sid},
        DONE: {"Id": DONE, "Name": "MB-3", "Status__c": "Completed", "Automation_Snapshot__c": sid}}
    org.records["Migration_Job__c"] = {
        f"a0z{i}": {"Id": f"a0z{i}", "Migration_Batch__c": b, "Status__c": s}
        for i, (b, s) in enumerate([(BATCH, "Succeeded"), (BATCH, "Loading"), (BATCH, "Extracting"),
                                    (JOINER, "Failed"), (JOINER, "Queued"), (DONE, "Succeeded")])}


def test_recovery_fails_the_unfinished_jobs_of_the_dead_batches(tmp_path):
    org = FakeOrg()
    fresh = crashed_window(org, tmp_path)
    seed_batches(org)
    done = recovery.recover(fresh, startup=True)
    assert done[0]["status"] == "Restored" and is_original(org)
    assert done[0]["batches"] == [{"batch": "MB-1", "failed_jobs": 2}, {"batch": "MB-2", "failed_jobs": 1}]
    jobs = org.records["Migration_Job__c"]
    assert [jobs[f"a0z{i}"]["Status__c"] for i in range(6)] == ["Succeeded", "Failed", "Failed", "Failed", "Failed",
                                                                 "Succeeded"]
    assert jobs["a0z1"]["Error_Code__c"] == recovery.SERVICE_RESTARTED and "Loading" in jobs["a0z1"]["Error_Message__c"]
    assert "Error_Code__c" not in jobs["a0z3"]                     # already Failed: left as it was
    batches = org.records["Migration_Batch__c"]
    assert batches[BATCH]["Status__c"] == batches[JOINER]["Status__c"] == "Completed With Errors"
    assert batches[BATCH]["Reprice_Status__c"] == "Completed With Errors"
    assert "Restored" in batches[BATCH]["Automation_Error__c"] and "2 unfinished" in batches[BATCH]["Automation_Error__c"]
    assert batches[DONE]["Status__c"] == "Completed" and "Automation_Error__c" not in batches[DONE]
    rec = next(j for j in org.journal() if j["Step__c"] == "RECOVER")
    assert json.loads(rec["Request__c"])["batches"] == ["MB-1", "MB-2"]


def test_dead_batches_are_closed_even_when_the_restore_fails(tmp_path, monkeypatch):
    org = FakeOrg()
    fresh = crashed_window(org, tmp_path)
    seed_batches(org)

    def broken(*a, **k):
        raise RuntimeError("deploy down")
    monkeypatch.setattr(recovery, "restore", broken)
    done = recovery.recover(fresh, startup=True)
    assert done[0]["status"].startswith("error") and done[0]["batches"][0]["failed_jobs"] == 2
    assert "error: RuntimeError" in org.records["Migration_Batch__c"][BATCH]["Automation_Error__c"]


def test_a_live_window_never_has_its_batches_failed(tmp_path):
    org = FakeOrg()
    m = manager(org, tmp_path)
    m.join(BATCH)
    seed_batches(org)
    assert recovery.recover(m, startup=True) == []
    assert org.records["Migration_Job__c"]["a0z1"]["Status__c"] == "Loading"
    m.release(BATCH)


# ---------------- release (your own command-line hold) ----------------

def manual_window(org, tmp_path, holders):
    res = verified(org, tmp_path)
    deactivate(org, res.name, tmp_path / "backups", tmp_path / "a.db", OPTS, holders=holders, lease_minutes=60)
    return res.name


def test_release_closes_your_own_window_without_force(tmp_path):
    org = FakeOrg()
    name = manual_window(org, tmp_path, ["manual:ops"])
    with pytest.raises(WindowHeld):
        restore(org, name, tmp_path / "backups", tmp_path / "a.db", OPTS)
    remaining, res = release_manual(org, name, tmp_path / "backups", tmp_path / "a.db", OPTS, "manual:ops")
    assert remaining == [] and res.status == "Restored" and is_original(org)
    assert "LEASE_RELEASE" in steps(org) and org.snapshot()["Status__c"] == "Restored"


def test_release_with_two_holders_keeps_the_window_until_the_last(tmp_path):
    org = FakeOrg()
    name = manual_window(org, tmp_path, ["manual:ops", "manual:dev"])
    remaining, res = release_manual(org, name, tmp_path / "backups", tmp_path / "a.db", OPTS, "manual:ops")
    assert remaining == ["manual:dev"] and res is None and org.flow_active[FLOW_DEF] is None
    assert json.loads(org.snapshot()["Lease_Holders__c"]) == ["manual:dev"]
    assert release_manual(org, name, tmp_path / "backups", tmp_path / "a.db", OPTS, "manual:dev")[1].status == "Restored"


def test_release_refuses_what_is_not_yours(tmp_path):
    org = FakeOrg()
    name = manual_window(org, tmp_path, ["manual:ops"])
    for holder, why in (("manual:someone", "not held by"), (BATCH, "not a command-line holder")):
        with pytest.raises(NotRestorable, match=why):
            release_manual(org, name, tmp_path / "backups", tmp_path / "a.db", OPTS, holder)
    with pytest.raises(NotRestorable, match="not a snapshot name"):
        release_manual(org, "x' OR Name != '", tmp_path / "backups", tmp_path / "a.db", OPTS, "manual:ops")
    assert org.flow_active[FLOW_DEF] is None                        # still off: nothing was released


def test_the_service_starts_recovery_even_with_the_switch_off(monkeypatch, tmp_path):
    from app.automation import window
    m = manager(FakeOrg(), tmp_path)
    started = []
    monkeypatch.setattr(window, "manager", lambda: m)
    monkeypatch.setattr(recovery, "start", started.append)
    assert main.get_settings().automation_control_enabled is False
    with TestClient(main.app):
        pass
    assert started == [m]


# ---------------- the guard and Restore now ----------------

def test_a_running_restore_blocks_a_second_one(tmp_path):
    org = FakeOrg()
    fresh = crashed_window(org, tmp_path)
    org.snapshot().update({"Status__c": "Restoring", "Lease_Expires_At__c": "2999-01-01T00:00:00.000Z"})
    with pytest.raises(WindowHeld, match="already running"):
        restore(org, org.snapshot()["Name"], tmp_path / "backups", tmp_path / "a.db", OPTS)
    assert recovery.recover(fresh, startup=True) == []


def test_restore_now_on_a_held_window_needs_force_and_closes_it(tmp_path):
    org = FakeOrg()
    m = manager(org, tmp_path)
    w = m.join("a1M000000000001AAA")
    with pytest.raises(WindowHeld, match="running batches"):
        m.restore_now(w.name, False, "005000000000001AAA")
    res = m.restore_now(w.name, True, "005000000000001AAA")
    assert res.status == "Restored" and is_original(org) and m.window is None
    assert m.release("a1M000000000001AAA") is None                # the batch finishes; nothing more to do
    rec = next(j for j in org.journal() if j["Step__c"] == "RECOVER")
    assert json.loads(rec["Request__c"])["by"] == "005000000000001AAA"


# ---------------- endpoints ----------------

@pytest.fixture
def api(monkeypatch, tmp_path):
    org = FakeOrg()
    m = manager(org, tmp_path)
    monkeypatch.setattr(automation_api, "manager", lambda: m)
    client = TestClient(main.app)
    s = main.get_settings()
    token = client.post("/oauth/token", data={"grant_type": "client_credentials", "client_id": s.service_client_id,
                                              "client_secret": s.service_client_secret}).json()["access_token"]
    client.headers["Authorization"] = f"Bearer {token}"
    return client, org, m


def body(name, **kw):
    return {"orgId": main.get_settings().expected_org_id, "requestedBy": "005000000000001AAA", "snapshot": name, **kw}


def test_endpoints_need_the_bearer_token():
    assert TestClient(main.app).get("/v1/automation/window").status_code == 401


def test_restore_endpoint(api):
    client, org, m = api
    w = m.join("a1M000000000001AAA")
    assert client.get("/v1/automation/window").json() == {"open": True, "snapshot": w.name,
                                                          "holders": ["a1M000000000001AAA"]}
    r = client.post("/v1/automation/restore", json=body(w.name))
    assert r.status_code == 409 and "running batches" in r.json()["detail"]
    assert client.post("/v1/automation/restore", json=body("AS-99999")).status_code == 404
    assert client.post("/v1/automation/restore", json=body("drop table")).status_code == 422
    assert client.post("/v1/automation/restore", json={**body(w.name), "orgId": "00D000000000000AAA"}).status_code == 403
    r = client.post("/v1/automation/restore", json=body(w.name, force=True))
    assert r.status_code == 202 and is_original(org)               # the background task ran after the response
    assert client.get("/v1/automation/window").json()["open"] is False
