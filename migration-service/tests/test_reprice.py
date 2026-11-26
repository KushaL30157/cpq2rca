"""Phase 15/16: offline tests for the reprice (no network). The live run is documented in Phase-15."""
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
    assert r.error_text() == "HTTP 200: UNKNOWN_EXCEPTION: boom"


def test_sync_success_needs_isSuccess_true_and_no_errors():
    sync = parse_response(201, {"isSuccess": True, "errorResponse": [], "salesTransactionId": "0Q0x"})
    assert sync.ok and not sync.is_async
    assert not parse_response(201, {"isSuccess": True, "errorResponse": [{"errorCode": "E", "message": "m"}]}).ok
    assert not parse_response(201, {"errorResponse": []}).ok                        # isSuccess missing
    r = parse_response(400, [{"errorCode": "POST_BODY_PARSE_ERROR", "message": "bad"}])
    assert not r.ok and r.error_text() == "HTTP 400: POST_BODY_PARSE_ERROR: bad"


def test_async_response_is_detected_from_tracker_url_or_id():
    url = parse_response(201, {"isSuccess": True, "errorResponse": [],
                               "statusURL": "/services/data/v68.0/sobjects/AsyncOperationTracker/16PdN000000AbCdUAK"})
    assert url.is_async and url.tracker_id == "16PdN000000AbCdUAK"
    bare = parse_response(201, {"isSuccess": True, "errorResponse": [], "details": {"trackerId": "16PdN000000AbCd"}})
    assert bare.is_async and bare.tracker_id == "16PdN000000AbCd"
    assert not parse_response(201, {"isSuccess": True, "errorResponse": [], "salesTransactionId": "0Q0dN000003MK6PSAW"}).is_async


# ---------- reprice.py ----------
ITEMS = [RepriceItem("j1", "q1"), RepriceItem("j2", "q2"), RepriceItem("j3", "q3"), RepriceItem("j4", "q4")]
OK = PlaceResult(True, http_status=201)


def test_sync_success_from_the_response_only_and_one_call_each():
    calls, results = [], []
    out = reprice_items(ITEMS, place=lambda q: calls.append(q) or OK,
                        trackers=lambda ids: pytest.fail("no tracker polling for sync"),
                        on_result=lambda j, o: results.append(j))
    assert all(o.ok for o in out.values())
    assert sorted(calls) == ["q1", "q2", "q3", "q4"] and sorted(results) == ["j1", "j2", "j3", "j4"]


def test_failure_is_final_no_retry():
    calls = []
    fail = PlaceResult(False, ["TIMEOUT: no response within 60 s"])
    out = reprice_items([RepriceItem("j1", "q1")], place=lambda q: calls.append(q) or fail)
    assert calls == ["q1"]
    assert not out["j1"].ok and "TIMEOUT" in out["j1"].error


def test_async_polls_tracker_until_completed():
    polls, asyncs = iter([{"16P1": {"Status": "Submitted"}}, {"16P1": {"Status": "InProgress"}},
                          {"16P1": {"Status": "Completed"}}]), []
    out = reprice_items([RepriceItem("j1", "q1"), RepriceItem("j2", "q2")],
                        place=lambda q: PlaceResult(True, tracker_id="16P1") if q == "q1" else OK,
                        trackers=lambda ids: next(polls), sleep=lambda s: None,
                        on_async=lambda j, t: asyncs.append((j, t)))
    assert asyncs == [("j1", "16P1")]
    assert out["j1"].ok and out["j1"].tracker_id == "16P1" and out["j2"].ok


def test_async_tracker_failure_carries_the_response():
    out = reprice_items([RepriceItem("j1", "q1")], place=lambda q: PlaceResult(True, tracker_id="16P1"),
                        trackers=lambda ids: {"16P1": {"Status": "Failure", "Response": "pricing failed: X"}},
                        sleep=lambda s: None)
    assert not out["j1"].ok and "Failure" in out["j1"].error and "pricing failed: X" in out["j1"].error


def test_async_timeout():
    now = [0.0]
    out = reprice_items([RepriceItem("j1", "q1")], place=lambda q: PlaceResult(True, tracker_id="16P1"),
                        trackers=lambda ids: {"16P1": {"Status": "InProgress"}}, poll_s=5, async_timeout_s=12,
                        clock=lambda: now[0], sleep=lambda s: now.__setitem__(0, now[0] + s))
    assert not out["j1"].ok and out["j1"].error.startswith("ASYNC_TIMEOUT") and "InProgress" in out["j1"].error


def test_async_tracker_not_readable_fails():
    out = reprice_items([RepriceItem("j1", "q1")], place=lambda q: PlaceResult(True, tracker_id="16P1"),
                        trackers=lambda ids: {}, sleep=lambda s: None)
    assert not out["j1"].ok and out["j1"].error.startswith("TRACKER_NOT_FOUND")


def test_quotes_run_in_parallel_up_to_concurrency():
    active, peak, lock = [0], [0], threading.Lock()

    def place(q):
        with lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        time.sleep(0.05)
        with lock:
            active[0] -= 1
        return OK

    reprice_items([RepriceItem(f"j{n}", f"q{n}") for n in range(12)], place=place, concurrency=5)
    assert peak[0] == 5                                  # no grouping: 5 at a time, whatever the Opportunity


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
def fake_reprice(decide):
    def run(sf, items, *a, on_result=None, on_async=None, **k):
        out = {}
        for it in items:
            out[it.job_id] = decide(it)
            on_result(it.job_id, out[it.job_id])
        return out
    return run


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
    monkeypatch.setattr(tasks.reprice, "reprice_quotes", fake_reprice(lambda it: reprice.RepriceOutcome(True)))
    assert reprice.try_start("k")
    counts = tasks.run_reprice("k", batch_id="b", sf=object())
    assert counts == {"Succeeded": 1, "Failed": 0, "Skipped": 2}
    assert not any(w["Id"] == "jOK" for w in writes)                      # earlier Succeeded left untouched
    assert {"Id": "jNEW", "Reprice_Status__c": "Skipped", "Reprice_Error__c": None} in writes
    assert [w["Reprice_Status__c"] for w in writes if w["Id"] == "jTODO"] == ["Queued", "Succeeded"]
    assert [w.get("Reprice_Tracker_Id__c", "-") for w in writes if w["Id"] == "jTODO"] == [None, "-"]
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
    monkeypatch.setattr(tasks.reprice, "reprice_quotes", fake_reprice(lambda it: reprice.RepriceOutcome(False, "HTTP 400: X")))
    reprice.try_start("k1")
    assert tasks.run_reprice("k1", batch_id="b", sf=object())["Failed"] == 1
    assert batch_writes[-1]["Reprice_Status__c"] == "Completed With Errors"


def test_reprice_batch_with_onlyUnpriced_false_reprices_priced_jobs(monkeypatch):
    """Phase 17 (Reprice Selected): every job of the Reprice batch is repriced, priced or not."""
    from app.workers import tasks
    rows = [{"Id": "jP", "Reprice_Status__c": "Queued", "RCA_Quote__c": "q1", "RCA_Quote__r": {"CalculationStatus": "CompletedWithTax"}},
            {"Id": "jU", "Reprice_Status__c": "Queued", "RCA_Quote__c": "q2", "RCA_Quote__r": {"CalculationStatus": "NotStarted"}}]
    repriced, batch_writes = [], []
    monkeypatch.setattr(tasks.status, "set_batch", lambda sf, b, **f: batch_writes.append(f))
    monkeypatch.setattr(tasks.status, "update_jobs", lambda sf, ups: None)
    monkeypatch.setattr(tasks, "select_reprice_jobs", lambda sf, b, j: rows)
    monkeypatch.setattr(tasks.reprice, "reprice_quotes",
                        fake_reprice(lambda it: repriced.append(it.quote_id) or reprice.RepriceOutcome(True)))
    reprice.try_start("kb")
    counts = tasks.run_reprice("kb", batch_id="rb", only_unpriced=False, sf=object())
    assert sorted(repriced) == ["q1", "q2"] and counts == {"Succeeded": 2, "Failed": 0, "Skipped": 0}
    assert batch_writes[-1]["Reprice_Status__c"] == "Completed"
