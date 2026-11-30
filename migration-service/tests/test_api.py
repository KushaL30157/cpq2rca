"""Phase 8: basic positive-flow tests for the gateway (D-50)."""
import pytest
from types import SimpleNamespace
from fastapi.testclient import TestClient

from app.api import main
from app.api.idempotency import IdempotencyStore


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "_store", IdempotencyStore(tmp_path / "requests.db"))
    monkeypatch.setattr(main, "run_batch", lambda request, request_id: None)   # offline: never run the real pipeline
    return TestClient(main.app)


def token(client) -> str:
    s = main.get_settings()
    r = client.post("/oauth/token", data={"grant_type": "client_credentials",
                                          "client_id": s.service_client_id, "client_secret": s.service_client_secret})
    assert r.status_code == 200
    return r.json()["access_token"]


BODY = {"batchId": "a1MTEST000000000AA", "orgId": "00DdN000012SXAg", "requestedBy": "005TEST",
        "jobs": [{"jobId": "a1NTEST000000001AA", "cpqQuoteId": "a0zTEST000000001AA", "attempt": 1}]}


def test_healthz(client):
    assert client.get("/healthz").json() == {"status": "ok"}


def test_post_accepted_then_repeat_is_409(client):
    headers = {"Authorization": f"Bearer {token(client)}"}
    first = client.post("/v1/migrations", json=BODY, headers=headers)
    assert first.status_code == 202
    assert first.json()["accepted"] == 1
    again = client.post("/v1/migrations", json=BODY, headers=headers)
    assert again.status_code == 409
    assert again.json()["requestId"] == first.json()["requestId"]


def test_post_without_token_is_401(client):
    assert client.post("/v1/migrations", json=BODY).status_code == 401


def test_fixture_mode_checks_job_ownership_for_migration_and_reprice(client, monkeypatch):
    job = BODY["jobs"][0]
    settings = main.get_settings().model_copy(update={"phase19_fixture_quote_ids": {job["cpqQuoteId"]}})
    monkeypatch.setattr(main, "get_settings", lambda: settings)
    sf = SimpleNamespace(auth=SimpleNamespace(token=lambda: SimpleNamespace(org_id=BODY["orgId"])))
    monkeypatch.setattr(main, "SalesforceClient", lambda: sf)
    rows = [{"Id": job["jobId"], "CPQ_Quote__c": "a0zOTHER00000001AA"}]
    monkeypatch.setattr(main.rest, "query", lambda *_: rows)
    headers = {"Authorization": f"Bearer {token(client)}"}
    assert client.post("/v1/migrations", json=BODY, headers=headers).status_code == 403
    assert client.post("/v1/reprices", json={"jobIds": [job["jobId"]]}, headers=headers).status_code == 403
    rows[0]["CPQ_Quote__c"] = job["cpqQuoteId"]
    assert client.post("/v1/migrations", json=BODY, headers=headers).status_code == 202
