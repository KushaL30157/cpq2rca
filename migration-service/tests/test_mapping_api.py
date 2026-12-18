"""Phase 36 (D-152/D-153): the custom mapping endpoints and the in-memory cache, offline against a fake Salesforce."""
import re

import pytest
from fastapi.testclient import TestClient

from app.api import main
from app.api import mappings as mappings_api
from app.core.config import Settings
from app.mappings.cache import CACHE

ORG = "00DdN000012SXAg"
USER = "005dN00000ABCDEFGH"


class Response:
    def __init__(self, status_code, body=None):
        self.status_code, self._body = status_code, body
        self.text = str(body)

    def json(self):
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.text)


def fld(name, type_="string", **kw):
    return {"name": name, "label": name, "type": type_, "createable": True, "updateable": True, **kw}


class FakeSF:
    """The few REST calls store.py and the describes make, over an in-memory Migration_Field_Mapping__c table."""
    version = "v68.0"

    def __init__(self):
        self.records: dict[str, dict] = {}
        self.calls: list[tuple[str, str]] = []
        self.fail_writes = False
        self.seq = 0
        self.describes = {
            "SBQQ__Quote__c": [fld("SBQQ__Notes__c", "textarea", length=255), fld("SBQQ__Account__c", "reference")],
            "Quote": [fld("Description", "textarea", length=32000), fld("Email", "email", length=80),
                      fld("Note__c", length=255), fld("Seats__c", "double", precision=5, scale=0)],
            "OrderItem": [fld("Description", length=255)],
        }

    def request(self, method, path, **kw):
        self.calls.append((method, path))
        m = re.match(r"sobjects/(\w+)/describe$", path)
        if m:
            fields = self.describes.get(m.group(1))
            return Response(404) if fields is None else Response(200, {"queryable": True, "fields": fields})
        if path == "query":
            q = kw["params"]["q"]
            m = re.search(r"WHERE Id = '(\w+)'", q)
            rows = [self.records[m.group(1)]] if m and m.group(1) in self.records else [] if m else list(self.records.values())
            return Response(200, {"done": True, "records": [self._row(r) for r in rows]})
        if self.fail_writes:
            return Response(500, "boom")
        if method == "POST" and path == "composite/sobjects":
            rec = {k: v for k, v in kw["json"]["records"][0].items() if k != "attributes"}
            key = rec.get("Unique_Key__c")
            if key and any(r.get("Unique_Key__c") == key for r in self.records.values()):
                return Response(200, [{"success": False, "errors": [{"statusCode": "DUPLICATE_VALUE"}]}])
            self.seq += 1
            rid = f"a2X{self.seq:015d}"
            self.records[rid] = {"Id": rid, "Name": f"MFM-{self.seq:04d}", **rec}
            return Response(200, [{"id": rid, "success": True}])
        if method == "PATCH" and path == "composite/sobjects":
            out = []
            for rec in kw["json"]["records"]:
                self.records[rec["Id"]].update({k: v for k, v in rec.items() if k != "attributes"})
                out.append({"id": rec["Id"], "success": True})
            return Response(200, out)
        m = re.match(r"sobjects/Migration_Field_Mapping__c/(\w+)$", path)
        if method == "DELETE" and m:
            return Response(204) if self.records.pop(m.group(1), None) else Response(404, "not found")
        raise AssertionError(f"unexpected call {method} {path}")

    @staticmethod
    def _row(r):
        row = dict(r)
        row["Requested_By__r"] = {"Name": "Console User"} if r.get("Requested_By__c") else None
        row["Deactivated_By__r"] = {"Name": "Console User"} if r.get("Deactivated_By__c") else None
        return row

    def queries(self):
        return sum(1 for method, path in self.calls if path == "query")


@pytest.fixture
def sf(monkeypatch):
    fake = FakeSF()
    CACHE.reset()
    monkeypatch.setattr(mappings_api, "sf_client", lambda: fake)
    monkeypatch.setattr(mappings_api, "get_settings", lambda: Settings(custom_mappings_enabled=True, expected_org_id=ORG))
    yield fake
    CACHE.reset()


@pytest.fixture
def api():
    client = TestClient(main.app)
    s = main.get_settings()
    token = client.post("/oauth/token", data={"grant_type": "client_credentials", "client_id": s.service_client_id,
                                              "client_secret": s.service_client_secret}).json()["access_token"]
    client.headers["Authorization"] = f"Bearer {token}"
    return client


def body(**kw):
    return {"orgId": ORG, "requestedBy": USER, "pair": "quote", "mappingType": "Constant", "targetField": "Note__c",
            "constantValue": "Migrated", "description": "marks migrated quotes", **kw}


def quote_rows(api, **params):
    data = api.get("/v1/mappings", params=params).json()
    quote = data["partitions"][0]["objects"][0]
    assert quote["targetObject"] == "Quote" and quote["pair"] == "quote"
    return data, [r for r in quote["rows"] if r["origin"] == "custom"]


def test_everything_needs_the_bearer_token(sf):
    client = TestClient(main.app)
    assert client.get("/v1/mappings").status_code == 401
    assert client.get("/v1/mappings/candidates", params={"pair": "quote"}).status_code == 401
    assert client.post("/v1/mappings/custom", json=body()).status_code == 401


def test_switched_off_serves_only_the_built_in_mapping(api, monkeypatch):
    fake = FakeSF()
    CACHE.reset()
    monkeypatch.setattr(mappings_api, "sf_client", lambda: fake)
    monkeypatch.setattr(mappings_api, "get_settings", lambda: Settings(custom_mappings_enabled=False, expected_org_id=ORG))
    data = api.get("/v1/mappings").json()
    assert data["customEnabled"] is False
    assert not any(o["editable"] for p in data["partitions"] for o in p["objects"])
    assert fake.calls == []
    assert api.get("/v1/mappings/candidates", params={"pair": "quote"}).status_code == 403
    assert api.post("/v1/mappings/custom", json=body()).status_code == 403
    assert api.post("/v1/mappings/reload", json={"orgId": ORG}).status_code == 403


def test_editable_tabs_match_supported_pairs(api, sf):
    data = api.get("/v1/mappings").json()
    editable = {(p["key"], o["targetObject"]) for p in data["partitions"] for o in p["objects"] if o["editable"]}
    assert editable == {("quote", "Quote"), ("quote", "QuoteLineItem"), ("contract", "Contract"),
                        ("contract", "Order"), ("contract", "OrderItem"), ("product", "Product2")}


def test_candidates_come_from_the_describes(api, sf):
    r = api.get("/v1/mappings/candidates", params={"pair": "quote"}).json()
    assert [c["name"] for c in r["sources"]] == ["SBQQ__Notes__c"]            # the reference is left out
    assert {c["name"] for c in r["targets"]} == {"Description", "Note__c", "Seats__c"}   # Email is built-in
    assert api.get("/v1/mappings/candidates", params={"pair": "nope"}).status_code == 422


def test_validate_is_a_dry_run(api, sf):
    r = api.post("/v1/mappings/custom/validate", json=body(targetField="Email")).json()
    assert r["ok"] is False and r["issues"][0]["rule"] == "TARGET_RESERVED"
    assert api.post("/v1/mappings/custom/validate", json=body()).json()["ok"] is True
    assert sf.records == {}


def test_create_writes_salesforce_then_the_cache(api, sf):
    data, rows = quote_rows(api)
    version = data["version"]
    r = api.post("/v1/mappings/custom", json=body(constantValue=" Migrated "))
    assert r.status_code == 201, r.text
    mapping = r.json()["mapping"]
    assert mapping["targetField"] == "Note__c" and mapping["kind"] == "Constant" and mapping["constantValue"] == "Migrated"
    rec = sf.records[mapping["id"]]
    assert rec["Unique_Key__c"] == "Quote.Note__c" and rec["Requested_By__c"] == USER and rec["Pair__c"] == "SBQQ__Quote__c to Quote"
    assert '"target"' in rec["Validation_Snapshot__c"]

    queries = sf.queries()
    data, rows = quote_rows(api)
    assert [r["targetField"] for r in rows] == ["Note__c"] and rows[0]["requestedBy"] == "Console User"
    assert data["version"] > version
    assert sf.queries() == queries                       # served from the cache: no Salesforce read


def test_invalid_mapping_is_422_and_writes_nothing(api, sf):
    r = api.post("/v1/mappings/custom", json=body(mappingType="Field Copy", constantValue=None,
                                                    sourceField="SBQQ__Notes__c", targetField="Seats__c"))
    assert r.status_code == 422
    assert r.json()["issues"][0]["rule"] == "TYPE_MISMATCH"
    assert sf.records == {}


def test_duplicate_target_is_409(api, sf):
    assert api.post("/v1/mappings/custom", json=body()).status_code == 201
    r = api.post("/v1/mappings/custom", json=body(constantValue="Other"))
    assert r.status_code == 422 and r.json()["issues"][0]["rule"] == "TARGET_DUPLICATE"   # caught by the cache
    CACHE.reset()
    CACHE.loaded = True                                    # a cache that missed the first record: Salesforce refuses
    r = api.post("/v1/mappings/custom", json=body(constantValue="Other"))
    assert r.status_code == 409
    assert len(sf.records) == 1 and CACHE.records() == []


def test_failed_write_leaves_the_cache_unchanged(api, sf):
    api.get("/v1/mappings")
    version = CACHE.version
    sf.fail_writes = True
    r = api.post("/v1/mappings/custom", json=body())
    assert r.status_code == 502 and "Salesforce refused" in r.json()["detail"]
    assert CACHE.records(include_inactive=True) == [] and CACHE.version == version


def test_deactivate_then_delete(api, sf):
    rid = api.post("/v1/mappings/custom", json=body()).json()["mapping"]["id"]
    action = {"orgId": ORG, "requestedBy": USER}
    r = api.post(f"/v1/mappings/custom/{rid}/deactivate", json=action)
    assert r.status_code == 200 and r.json()["mapping"]["active"] is False
    assert sf.records[rid]["Unique_Key__c"] is None and sf.records[rid]["Deactivated_By__c"] == USER
    assert quote_rows(api)[1] == []
    assert [r["id"] for r in quote_rows(api, includeInactive=True)[1]] == [rid]
    assert api.post(f"/v1/mappings/custom/{rid}/deactivate", json=action).status_code == 409
    # the target is free again
    assert api.post("/v1/mappings/custom", json=body(constantValue="Again")).status_code == 201

    r = api.delete(f"/v1/mappings/custom/{rid}", params=action)
    assert r.status_code == 200 and rid not in sf.records and CACHE.get(rid) is None
    assert api.delete(f"/v1/mappings/custom/{rid}", params=action).status_code == 404
    assert api.delete("/v1/mappings/custom/quote:1", params=action).status_code == 422   # built-in row keys


def test_org_and_user_are_checked(api, sf):
    assert api.post("/v1/mappings/custom", json=body(orgId="00D000000000001")).status_code == 403
    assert api.post("/v1/mappings/custom", json=body(requestedBy="not-a-user")).status_code == 422
    assert sf.records == {}


def test_reload_replaces_the_cache(api, sf):
    api.get("/v1/mappings")
    sf.records["a2X999999999999999"] = {"Id": "a2X999999999999999", "Name": "MFM-0999", "Pair__c": "Order to Order",
                                       "Mapping_Type__c": "Constant", "Target_Object__c": "Order",
                                       "Target_Field__c": "Description", "Constant_Value__c": "x", "Active__c": True}
    assert CACHE.get("a2X999999999999999") is None
    r = api.post("/v1/mappings/reload", json={"orgId": ORG})
    assert r.status_code == 200 and r.json()["count"] == 1
    order = api.get("/v1/mappings").json()["partitions"][1]["objects"][1]
    assert order["targetObject"] == "Order" and order["rows"][-1]["id"] == "a2X999999999999999"


def test_a_load_failure_still_serves_the_built_in_mapping(api, sf, monkeypatch):
    def broken():
        raise RuntimeError("Salesforce unreachable")
    monkeypatch.setattr(mappings_api, "sf_client", broken)
    r = api.get("/v1/mappings")
    assert r.status_code == 200
    assert "could not be loaded" in r.json()["customError"]
    assert r.json()["partitions"][0]["objects"][0]["rows"]
