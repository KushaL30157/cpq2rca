"""Phase 15: offline tests for the reprice (no network). The live run is documented in Phase-15."""
import threading
import time

import pytest
from fastapi.testclient import TestClient

from app.api import main
from app.migration import reprice
from app.migration.reprice import RepriceItem, reprice_items
from app.sf.rca import PlaceResult, parse_response, place_body


# ---------- rca.py ----------
def test_body_is_header_only_force_config_skip():
    b = place_body("0Q0TEST000000001AA")
    assert b["pricingPref"] == "Force"
    assert b["configurationPref"]["configurationMethod"] == "Skip"
    assert not any(b["configurationPref"]["configurationOptions"].values())
    [rec] = b["graph"]["records"]
    assert rec["record"] == {"attributes": {"type": "Quote", "method": "PATCH", "id": "0Q0TEST000000001AA"}}


def test_200_with_isSuccess_false_is_a_failure():
    r = parse_response(200, {"isSuccess": False, "errorResponse": [{"errorCode": "UNKNOWN_EXCEPTION", "message": "boom"}]})
    assert not r.ok and r.errors == ["UNKNOWN_EXCEPTION: boom"]


def test_success_and_400_list_body():
    assert parse_response(200, {"isSuccess": True, "errorResponse": [], "salesTransactionId": "x"}).ok
    r = parse_response(400, [{"errorCode": "POST_BODY_PARSE_ERROR", "message": "bad"}])
    assert not r.ok and "POST_BODY_PARSE_ERROR" in r.errors[0]


# ---------- reprice.py ----------
ITEMS = [RepriceItem("j1", "q1"), RepriceItem("j2", "q2"), RepriceItem("j3", "q3"), RepriceItem("j4", "q4")]


def test_all_priced_first_pass():
    calls = []
    out = reprice_items(ITEMS, place=lambda q: calls.append(q) or PlaceResult(True),
                        statuses=lambda ids: {i: "CompletedWithTax" for i in ids}, settle_s=0)
    assert all(o.ok and o.attempts == 1 for o in out.values())
    assert sorted(calls) == ["q1", "q2", "q3", "q4"]


def test_stuck_quote_gets_exactly_one_rerun_then_succeeds():
    state = {"q1": "CompletedWithTax", "q2": "Saving", "q3": "CompletedWithTax", "q4": "CompletedWithTax"}
    tries = {}

    def place(q):
        tries[q] = tries.get(q, 0) + 1
        if q == "q2" and tries[q] == 2:
            state["q2"] = "CompletedWithTax"
        return PlaceResult(True)

    out = reprice_items(ITEMS, place=place, statuses=lambda ids: {i: state[i] for i in ids}, settle_s=0)
    assert out["j2"].ok and out["j2"].attempts == 2
    assert tries == {"q1": 1, "q2": 2, "q3": 1, "q4": 1}


def test_still_failing_after_rerun_reports_status_and_error():
    out = reprice_items([RepriceItem("j1", "q1")],
                        place=lambda q: PlaceResult(False, ["TIMEOUT: no response within 60 s"]),
                        statuses=lambda ids: {i: "Saving" for i in ids}, settle_s=0)
    o = out["j1"]
    assert not o.ok and o.attempts == 2
    assert "Saving" in o.error and "TIMEOUT" in o.error


def test_timeout_but_quote_priced_counts_as_success():
    out = reprice_items([RepriceItem("j1", "q1")], place=lambda q: PlaceResult(False, ["TIMEOUT"]),
                        statuses=lambda ids: {i: "CompletedWithTax" for i in ids}, settle_s=0)
    assert out["j1"].ok and out["j1"].attempts == 1


def test_quotes_run_in_parallel_up_to_concurrency():
    active, peak, lock = [0], [0], threading.Lock()

    def place(q):
        with lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        time.sleep(0.05)
        with lock:
            active[0] -= 1
        return PlaceResult(True)

    items = [RepriceItem(f"j{n}", f"q{n}") for n in range(12)]
    reprice_items(items, place=place, statuses=lambda ids: {i: "CompletedWithTax" for i in ids}, concurrency=5, settle_s=0)
    assert peak[0] == 5                                  # no grouping: 5 at a time, whatever the Opportunity


def test_on_call_reports_every_call():
    seen = []
    reprice_items(ITEMS, place=lambda q: PlaceResult(True), statuses=lambda ids: {i: "CompletedWithTax" for i in ids},
                  settle_s=0, on_call=lambda job, r: seen.append(job))
    assert sorted(seen) == ["j1", "j2", "j3", "j4"]


# ---------- POST /v1/reprices ----------
@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main, "run_reprice", lambda key, **kw: None)   # offline; leaves the key claimed (=> 409 test)
    reprice._running.clear()
    yield TestClient(main.app)
    reprice._running.clear()


def auth(client) -> dict:
    s = main.get_settings()
    r = client.post("/oauth/token", data={"grant_type": "client_credentials",
                                          "client_id": s.service_client_id, "client_secret": s.service_client_secret})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_reprice_endpoint_202_then_409_while_running(client):
    h = auth(client)
    first = client.post("/v1/reprices", json={"batchId": "a1MTEST000000000AA"}, headers=h)
    assert first.status_code == 202 and first.json()["accepted"] == "batch a1MTEST000000000AA"
    assert client.post("/v1/reprices", json={"batchId": "a1MTEST000000000AA"}, headers=h).status_code == 409


def test_reprice_endpoint_validation_and_auth(client):
    h = auth(client)
    assert client.post("/v1/reprices", json={}, headers=h).status_code == 422
    assert client.post("/v1/reprices", json={"jobIds": ["not-an-id!"]}, headers=h).status_code == 422
    assert client.post("/v1/reprices", json={"jobIds": ["a1NTEST000000001AA"]}).status_code == 401
    assert client.post("/v1/reprices", json={"jobIds": ["a1NTEST000000001AA"]}, headers=h).status_code == 202


# ---------- tasks.run_reprice (I/O faked) ----------
def test_run_reprice_skips_priced_and_keeps_earlier_succeeded(monkeypatch):
    from app.workers import tasks
    rows = [
        {"Id": "jOK", "Reprice_Status__c": "Succeeded", "RCA_Quote__c": "q1",
         "RCA_Quote__r": {"CalculationStatus": "CompletedWithTax"}},
        {"Id": "jNEW", "Reprice_Status__c": None, "RCA_Quote__c": "q2",
         "RCA_Quote__r": {"CalculationStatus": "CompletedWithTax"}},
        {"Id": "jTODO", "Reprice_Status__c": None, "RCA_Quote__c": "q3",
         "RCA_Quote__r": {"CalculationStatus": "NotStarted"}},
    ]
    writes, batch_writes = [], []
    monkeypatch.setattr(tasks.status, "set_batch", lambda sf, b, **f: batch_writes.append(f))
    monkeypatch.setattr(tasks, "select_reprice_jobs", lambda sf, b, j: rows)
    monkeypatch.setattr(tasks.status, "update_jobs", lambda sf, ups: writes.extend(ups))
    monkeypatch.setattr(tasks.reprice, "reprice_quotes",
                        lambda sf, items, *a, **k: {it.job_id: reprice.RepriceOutcome(True, "CompletedWithTax") for it in items})
    assert reprice.try_start("k")
    counts = tasks.run_reprice("k", batch_id="b", sf=object())
    assert counts == {"Succeeded": 1, "Failed": 0, "Skipped": 2}
    assert not any(w["Id"] == "jOK" for w in writes)                      # earlier Succeeded left untouched
    assert {"Id": "jNEW", "Reprice_Status__c": "Skipped", "Reprice_Error__c": None} in writes
    assert [w["Reprice_Status__c"] for w in writes if w["Id"] == "jTODO"] == ["Queued", "Succeeded"]
    assert batch_writes[0]["Reprice_Status__c"] == "In Progress" and "Reprice_Started_At__c" in batch_writes[0]
    assert batch_writes[-1]["Reprice_Status__c"] == "Completed" and "Reprice_Completed_At__c" in batch_writes[-1]
    assert reprice.try_start("k")                                         # key released
    reprice.finish("k")


def test_run_reprice_batch_with_nothing_to_do_is_skipped_and_failure_is_with_errors(monkeypatch):
    from app.workers import tasks
    batch_writes = []
    monkeypatch.setattr(tasks.status, "set_batch", lambda sf, b, **f: batch_writes.append(f))
    monkeypatch.setattr(tasks.status, "update_jobs", lambda sf, ups: None)
    monkeypatch.setattr(tasks, "select_reprice_jobs", lambda sf, b, j: [])
    reprice.try_start("k0")
    tasks.run_reprice("k0", batch_id="b", sf=object())
    assert batch_writes[-1]["Reprice_Status__c"] == "Skipped"

    rows = [{"Id": "j1", "Reprice_Status__c": None, "RCA_Quote__c": "q1", "RCA_Quote__r": {"CalculationStatus": "NotStarted"}}]
    monkeypatch.setattr(tasks, "select_reprice_jobs", lambda sf, b, j: rows)
    monkeypatch.setattr(tasks.reprice, "reprice_quotes",
                        lambda sf, items, *a, **k: {"j1": reprice.RepriceOutcome(False, "Saving", "stuck")})
    reprice.try_start("k1")
    assert tasks.run_reprice("k1", batch_id="b", sf=object())["Failed"] == 1
    assert batch_writes[-1]["Reprice_Status__c"] == "Completed With Errors"
