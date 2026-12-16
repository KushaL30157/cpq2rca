"""43e/43f execution, recovery, reconciliation, refresh and rollback tests."""
from copy import deepcopy
from types import SimpleNamespace

import httpx
import pytest

from app.core.config import Settings
from app.products import load, reindex, report, verify
from app.products.ledger import ACTIONS, BULK_TITLE, Ledger, MutationRejected, mapping_key
from app.products.preview import SCHEMA_VERSION, fingerprint
from app.products.rollback import rollback
from app.sf.bulk import IngestResult
from app.workers import product_tasks

ROOT, CHILD, FLAT = ("01t000000000001AAA", "01t000000000002AAA", "01t000000000003AAA")


def row(key, obj, owners, fields, *, action="create", stage=10, target_id=None, before=None):
    return {"stage": stage, "key": key, "object": obj, "source_object": "Product2",
            "source_id": owners[0], "action": action, "fields": fields, "target_id": target_id, "before": before,
            "owners": owners, "reason": "fixture"}


def product(pid, *, children=(), outcome="Create"):
    return {"sourceId": pid, "outcome": outcome, "structure": "bundle" if children else "standalone",
            "pendingDependencies": [], "unverifiedChecks": [],
            "source": {"product": {}, "options": [{"SBQQ__OptionalSKU__c": child} for child in children]}}


def preview(records, products):
    data = {"records": records, "products": products, "configuration": {}, "canExecute": True,
            "schemaVersion": SCHEMA_VERSION, "priceBookTargets": {}, "sourcePriceBooks": []}
    return {**data, "planHash": fingerprint(data)}


class Store:
    """A fake org with persistent Files and ledger state across Loader instances."""
    batch_id = "test-batch"

    def __init__(self):
        self.rows, self.targets, self.files = {}, {}, {}
        self.delete_order = []
        self.n = 0
        self.reject = set()

    def get(self, change):
        return self.rows.get(mapping_key(change))

    def commit(self, changes):
        for change, rid in changes:
            key = mapping_key(change)
            if key in self.rows:
                assert self.rows[key]["Target_Id__c"] == rid
                continue
            self.rows[key] = {"Id": f"ledger-{key}", "Target_Id__c": rid, "Target_Object__c": change["object"],
                              "Action__c": ACTIONS[change["action"]], "Mapping_Key__c": key}

    def mutate(self, change, fields, before=None):
        if change["key"] in self.reject:
            raise MutationRejected("record rejected")
        rid = fields.get("Id") or f"target-{self.n}"
        self.n += 1
        self.targets.setdefault((change["object"], rid), {"Id": rid}).update(fields)
        self.commit([(change, rid)])
        return rid

    def upload(self, title, payload):
        self.files[title] = deepcopy(payload)

    def versions(self, title):
        return [{"Title": key, "Id": key} for key in self.files if key.startswith(title)]

    def download(self, fid):
        return self.files[fid]

    def rolled_back(self, record, call=None):
        if call and call["method"] == "DELETE":
            self.delete_order.append(record["Target_Object__c"])
            self.targets.pop((record["Target_Object__c"], record["Target_Id__c"]))
        record["Action__c"] = "Rolled Back"


@pytest.fixture
def memory(monkeypatch):
    store = Store()

    def target_rows(sf, obj, ids, fields):
        return [value.copy() for (name, rid), value in store.targets.items() if name == obj and rid in ids]

    def existing(sf, obj, fields):
        return {load.identity(obj, data) for (name, _), data in store.targets.items() if name == obj}

    monkeypatch.setattr(load, "existing_identities", existing)
    monkeypatch.setattr(load, "target_rows", target_rows)
    monkeypatch.setattr(verify, "target_rows", target_rows)
    monkeypatch.setattr("app.products.rollback.target_rows", target_rows)
    monkeypatch.setattr(verify, "query_in", lambda sf, q, ids: [])
    return store


def product_change(pid):
    return row(f"product:{pid}", "Product2", [pid], {"Legacy_CPQ_Product__c": pid, "Name": "RCA"})


def test_partial_failure_and_resume_write_only_missing_catalog_rows(memory):
    a, b, c = [product_change(pid) for pid in (ROOT, CHILD, FLAT)]
    link = row("component:abc", "ProductRelatedComponent", [ROOT],
               {"ParentProductId": {"ref": a["key"]}, "ChildProductId": {"ref": b["key"]},
                "ProductComponentGroupId": "existing-group"}, stage=60)
    plan = preview([a, b, c, link], [product(ROOT, children=[CHILD]), product(CHILD), product(FLAT)])
    memory.reject.add(b["key"])
    first = load.Loader(None, memory, plan, bulk=object()).apply()
    assert first.failed_products == {ROOT, CHILD}
    assert set(first.ids) == {a["key"], c["key"]}
    actual, faults = verify.reconcile(None, first)
    summary = report.build_report(None, first, actual, faults, {"status": "Pending"})["products"]
    assert {r["sourceId"]: r["outcome"] for r in summary} == {ROOT: "Partial", CHILD: "Failed", FLAT: "Migrated"}
    memory.reject.clear()
    retried = load.Loader(None, memory, plan, bulk=object()).apply()
    assert not retried.failures
    assert set(retried.ids) == {a["key"], b["key"], c["key"], link["key"]}
    assert all(retried.ids[k] == first.ids[k] for k in first.ids)
    assert len(memory.targets) == len(memory.rows) == 4


def test_resume_from_durable_bulk_manifest_after_lost_response(memory):
    change = product_change(ROOT)
    plan = preview([change], [product(ROOT)])
    result = IngestResult("bulk-A", "JobComplete",
                          successful=[{**change["fields"], "sf__Id": "insert-confirmed"}])

    class InterruptedBulk:
        calls = 0

        def ingest(self, obj, op, records, on_started):
            self.calls += 1
            on_started("bulk-A")
            memory.targets[(obj, "insert-confirmed")] = {"Id": "insert-confirmed", **records[0]}
            raise RuntimeError("network interruption after upload")

        def recover_ingest(self, job_id):
            assert job_id == "bulk-A"
            return result

    bulk = InterruptedBulk()
    with pytest.raises(RuntimeError, match="network interruption"):
        load.Loader(None, memory, plan, bulk_min_rows=1, bulk=bulk).apply()
    assert BULK_TITLE + "bulk-A" in memory.files and not memory.rows
    resumed = load.Loader(None, memory, plan, bulk_min_rows=1, bulk=bulk).apply()
    assert resumed.ids == {change["key"]: "insert-confirmed"} and bulk.calls == 1
    assert memory.get(change)["Action__c"] == "Created"
    load.Loader(None, memory, plan, bulk_min_rows=1, bulk=bulk).apply()
    assert len(memory.rows) == len(memory.targets) == 1


def test_rollback_removes_owned_records_in_reverse_order_and_preserves_reuse(memory, monkeypatch):
    a = product_change(ROOT)
    existing = row("model:shared", "ProductSellingModel", [ROOT], {}, action="reuse", target_id="shared", stage=20)
    price = row("entry:a", "PricebookEntry", [ROOT],
                {"Product2Id": {"ref": a["key"]}, "ProductSellingModelId": "shared", "Pricebook2Id": "standard",
                 "UnitPrice": "20", "CurrencyIsoCode": "USD", "IsActive": True}, stage=81)
    plan = preview([a, existing, price], [product(ROOT)])
    sf = SimpleNamespace(version="v68.0")
    loaded = load.Loader(sf, memory, plan, bulk=object()).apply()
    monkeypatch.setattr("app.products.rollback.external_references", lambda *args: {})
    result = rollback(sf, memory, loaded)
    assert result["complete"] and result["refreshPending"]
    assert memory.delete_order == ["PricebookEntry", "Product2"]
    assert memory.get(existing)["Action__c"] == "Reused"
    another = rollback(sf, memory, loaded)
    assert another["complete"] and not another["removedOrRestored"]


def test_rollback_protects_a_used_product_and_its_prices(memory, monkeypatch):
    a, b = product_change(ROOT), product_change(CHILD)
    price = row("entry:a", "PricebookEntry", [ROOT],
                {"Product2Id": {"ref": a["key"]}, "Pricebook2Id": "shared", "UnitPrice": "20"}, stage=81)
    plan = preview([a, b, price], [product(ROOT), product(CHILD)])
    sf = SimpleNamespace(version="v68.0")
    loaded = load.Loader(sf, memory, plan, bulk=object()).apply()
    root = loaded.ids[a["key"]]
    monkeypatch.setattr("app.products.rollback.external_references", lambda *args: {root: "Used by a QuoteLineItem"})
    result = rollback(sf, memory, loaded)
    assert not result["complete"]
    assert {r["key"] for r in result["retained"]} == {a["key"], price["key"]}
    assert memory.get(b)["Action__c"] == "Rolled Back"


def test_reconciliation_and_rollback_detect_external_field_changes(memory, monkeypatch):
    a = product_change(ROOT)
    plan = preview([a], [product(ROOT)])
    sf = SimpleNamespace(version="v68.0")
    loaded = load.Loader(sf, memory, plan, bulk=object()).apply()
    target = loaded.ids[a["key"]]
    memory.targets["Product2", target]["Name"] = "Changed later"
    actual, differences = verify.reconcile(sf, loaded)
    assert differences[0]["differences"] == [{"field": "Name", "expected": "RCA", "actual": "Changed later"}]
    result = report.build_report(sf, loaded, actual, differences, {"status": "Pending"})
    assert result["products"][0]["outcome"] == "Partial"
    monkeypatch.setattr("app.products.rollback.external_references", lambda *args: {})
    outcome = rollback(sf, memory, loaded)
    assert not outcome["complete"] and "changed" in outcome["retained"][0]["reason"]
    assert not memory.delete_order


def test_preview_hash_is_checked_before_catalog_writes():
    plan = preview([product_change(ROOT)], [product(ROOT)])
    product_tasks._safe_plan(plan, plan["planHash"])
    changed = deepcopy(plan)
    changed["records"][0]["fields"]["Name"] = "Edited"
    with pytest.raises(product_tasks.ExecutionBlocked, match="PREVIEW_STALE"):
        product_tasks._safe_plan(changed, plan["planHash"])


def test_execute_retry_and_rollback_route_contract(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    from app.api import main
    from app.api.idempotency import IdempotencyStore

    org = "00D000000000001AAA"
    settings = Settings(product_migration_enabled=True, expected_org_id=org)
    calls = []
    monkeypatch.setattr(main, "get_settings", lambda: settings)
    monkeypatch.setattr(main, "_store", IdempotencyStore(tmp_path / "requests.db"))

    def run(batch, org_id, request, mode):
        calls.append((batch, org_id, mode))
        product_tasks.release_write(request)

    monkeypatch.setattr(main, "run_product_mutation", run)
    client = TestClient(main.app)
    token = client.post("/oauth/token", data={"grant_type": "client_credentials", "client_id": settings.service_client_id,
                                             "client_secret": settings.service_client_secret}).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    url = "/v1/product-migrations"
    body = {"batchId": ROOT, "orgId": org, "mode": "EXECUTE"}
    assert client.post(url, json=body, headers=headers).status_code == 202
    assert client.post(url, json=body, headers=headers).status_code == 409
    assert client.post(url, json={**body, "mode": "RETRY"}, headers=headers).status_code == 202
    path = f"{url}/{ROOT}/rollback"
    assert client.post(path, json={"orgId": org, "confirm": False}, headers=headers).status_code == 422
    assert client.post(path, json={"orgId": org, "confirm": True}, headers=headers).status_code == 202
    assert calls == [(ROOT, org, mode) for mode in ("EXECUTE", "RETRY", "ROLLBACK")]


def test_rest_catalog_and_ledger_updates_share_atomic_composite(monkeypatch):
    a = product_change(ROOT)
    monkeypatch.setattr("app.products.ledger.query_in", lambda *args: [])

    class SF:
        version = "v68.0"

        def request(self, method, path, json):
            assert (method, path) == ("POST", "composite")
            assert json["allOrNone"] is True
            target, journal = json["compositeRequest"]
            assert target["body"]["Legacy_CPQ_Product__c"] == ROOT
            assert journal["body"]["Target_Id__c"] == "@{target.id}"
            assert journal["body"]["Action__c"] == "Created"
            return httpx.Response(200, request=httpx.Request(method, f"https://test/{path}"),
                                  json={"compositeResponse": [
                                      {"referenceId": "target", "httpStatusCode": 201, "body": {"id": "target"}},
                                      {"referenceId": "ledger", "httpStatusCode": 201, "body": {"id": "ledger"}},
                                  ]})

    ledger = Ledger(SF(), "preview-batch")
    assert ledger.mutate(a, a["fields"]) == "target"
    assert ledger.get(a)["Target_Id__c"] == "target"


def test_refresh_confirms_changed_watermarks_and_pricing_sync(monkeypatch):
    snapshot_id = "1Av000000000001AAA"
    settings = Settings(product_refresh_enabled=True, product_decision_tables=["Pricing"],
                        product_index_snapshot_id=snapshot_id, product_pricing_sync_origin="test",
                        product_pricing_recipe_id="01t000000000004AAA")
    tables = iter([[{"DeveloperName": "Pricing", "LastSyncDate": stamp,
                     "RefreshStatus": "Completed", "UsageType": "DefaultPricing", "RefreshFailureReason": None}]
                   for stamp in ("2026-12-01", "2026-12-15")])
    indexes = iter([{"snapshotIndexes": [{"indexType": "PRODUCT", "lastBuildStatus": "COMPLETED",
                                          "completedDate": stamp}]} for stamp in ("2026-12-01", "2026-12-15")])
    monkeypatch.setattr(reindex, "_tables", lambda *args: next(tables))
    monkeypatch.setattr(reindex, "_snapshot", lambda *args: next(indexes))
    paths = []

    def request(method, path, **kw):
        paths.append(path)
        body = ([{"isSuccess": True, "outputValues": {"status": "Queued"}}] if path.startswith("actions/")
                else {"success": True} if "/sync/" in path else {"errors": []})
        return httpx.Response(200, request=httpx.Request(method, f"https://test/{path}"), json=body)

    result = reindex.refresh(SimpleNamespace(request=request), settings)
    assert result["status"] == result["index"] == result["priceSync"] == "Completed"
    assert paths == ["actions/standard/refreshDecisionTable", "connect/core-pricing/sync/test", "connect/pcm/index/deploy"]


def test_runtime_verification_needs_real_descendants_and_matching_list_price():
    body = {"products": [{"id": "parent", "prices": [{"listPrice": 31}], "qualificationContext": {"isQualified": True},
                          "productComponentGroups": [
        {"components": [{"id": "child", "productCode": "child-code"}]}
    ]}]}

    def request(method, path, **kw):
        return httpx.Response(200, request=httpx.Request(method, f"https://test/{path}"), json=body)

    client = SimpleNamespace(request=request)
    assert verify.probe_runtime(client, "parent", "book", "model", "USD", "cat", {"child"}, 31)["passed"]
    assert not verify.probe_runtime(client, "parent", "book", "model", "USD", "cat", {"child"}, 32)["passed"]
    assert not verify.probe_runtime(client, "parent", "book", "model", "USD", "cat", {"missing"}, 31)["passed"]
    body["products"][0]["qualificationContext"]["isQualified"] = False
    assert not verify.probe_runtime(client, "parent", "book", "model", "USD", "cat", {"child"}, 31)["passed"]
