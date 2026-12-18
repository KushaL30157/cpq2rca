"""Phase 44c (D-212): GET /v1/automation/preview, offline on the Phase 41 fake org."""
import pytest
from fastapi.testclient import TestClient

from app.api import automation as automation_api
from app.api import main
from app.automation.discover import discover
from tests.automation_fakes import FakeOrg
from tests.test_automation_window import manager

BATCH = "a1M000000000001AAA"


@pytest.fixture
def api(monkeypatch, tmp_path):
    org = FakeOrg()
    m = manager(org, tmp_path)
    switch = {"on": True}
    monkeypatch.setattr(automation_api, "manager", lambda: m)
    monkeypatch.setattr(automation_api, "enabled", lambda: switch["on"])
    client = TestClient(main.app)
    s = main.get_settings()
    token = client.post("/oauth/token", data={"grant_type": "client_credentials", "client_id": s.service_client_id,
                                              "client_secret": s.service_client_secret}).json()["access_token"]
    client.headers["Authorization"] = f"Bearer {token}"
    return client, org, m, switch


def names(components, action):
    return sorted(c["full_name"] for c in components if c["action"] == action)


def test_preview_needs_the_bearer_token():
    assert TestClient(main.app).get("/v1/automation/preview").status_code == 401


def test_preview_is_the_discovery_report_and_writes_nothing(api):
    client, org, _, _ = api
    r = client.get("/v1/automation/preview")
    assert r.status_code == 200
    body = r.json()
    assert body["enabled"] is True and body["batchWill"] == "open" and body["openWindow"] is None
    assert body["report"] == discover(org).report()               # the same report the CLI prints
    comps = body["report"]["components"]
    assert names(comps, "Deactivate") == ["QuoteLineItem.Price_Override_Not_Negative", "RLM_QuoteLineItemRampTrigger",
                                          "RLM_Update_Quote_Billing_Info_From_Opportunity_Account"]
    assert names(comps, "Excluded") == ["ContractRecordTypeTrigger", "RLM_Submit_Order_on_Activation"]
    assert body["report"]["unmatched_exclusions"] == ["Flow:No_Such_Flow"]   # the typo warning (D-211)
    # read-only: no record, file, deploy, retrieve or flow change
    assert org.records == {} and org.files == {} and org.deploys == [] and org.retrieved == [] and org.flow_calls == []


def test_switch_off_means_automation_stays_on(api):
    client, _, _, switch = api
    switch["on"] = False
    body = client.get("/v1/automation/preview").json()
    assert body["enabled"] is False and body["batchWill"] == "automation_on"
    assert body["report"]["counts"]["Deactivate"] == 3            # still shown, for the settings modal


def test_a_batch_joins_the_window_this_process_holds(api):
    client, org, m, _ = api
    w = m.join(BATCH)
    deploys_before = len(org.deploys)
    body = client.get("/v1/automation/preview").json()
    assert body["batchWill"] == "join"
    win = body["openWindow"]
    assert win["name"] == w.name and win["status"] == "Active Window"
    off = [c for c in win["components"] if c["action"] == "Deactivate"]
    assert {c["state"] for c in off} == {"Deactivated"} and len(off) == 3
    assert {c["full_name"] for c in win["components"] if c["action"] == "Excluded"} == {
        "ContractRecordTypeTrigger", "RLM_Submit_Order_on_Activation"}
    assert len(org.deploys) == deploys_before and m.state()["holders"] == [BATCH]   # the window is untouched
    # in the real org what the window switched off is inactive, so fresh discovery doesn't list it (seen live on
    # AS-00020: Deactivate 0); the fake's discovery queries are static, so only the note is checked here
    assert w.name in body["note"] and "components" in body["note"]
    m.release(BATCH)


def test_no_note_without_a_window(api):
    client, _, _, _ = api
    assert client.get("/v1/automation/preview").json()["note"] is None


def test_a_window_from_elsewhere_blocks_the_next_batch(api, tmp_path):
    client, org, _, _ = api
    other = manager(org, tmp_path / "other")                      # another process (or a crashed one) holds it
    w = other.join(BATCH)
    other._stop_heartbeat()
    body = client.get("/v1/automation/preview").json()
    assert body["batchWill"] == "blocked" and body["openWindow"]["name"] == w.name
    other.release(BATCH)


def test_a_waiting_window_blocks_too(api):
    client, org, _, _ = api
    org.create("Automation_Snapshot__c", [{"Status__c": "Drifted"}])
    body = client.get("/v1/automation/preview").json()
    assert body["batchWill"] == "blocked" and body["openWindow"]["status"] == "Drifted"
    assert body["openWindow"]["components"] == []


def test_no_scope_object_is_a_422(api):
    client, org, _, _ = api
    org.scope = []
    r = client.get("/v1/automation/preview")
    assert r.status_code == 422 and "Automation_Scope_Object__mdt" in r.json()["detail"]


def test_an_unreachable_org_is_a_502(api):
    client, _, m, _ = api

    def down():
        raise ConnectionError("org down")
    m.org_factory = down
    r = client.get("/v1/automation/preview")
    assert r.status_code == 502 and "org down" in r.json()["detail"]
