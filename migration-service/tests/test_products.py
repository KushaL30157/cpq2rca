"""Phase 43d preview tests without catalog writes."""
from copy import deepcopy
import json
from types import SimpleNamespace

import pytest

from app.core.config import Settings
from app.mappings import catalog, rules
from app.mappings.apply import Mapping, MappingSet
from app.products import discover, selling
from app.products.config import ProductConfig
from app.products.plan import Plan
from app.products.preview import make_preview
from app.workers import product_tasks

ROOT, NESTED, LEAF, SHARED, OTHER = (f"01t{n:012d}AAA" for n in range(1, 6))
STD, CPQ_BOOK, BOOK = (f"01s{n:012d}AAA" for n in range(1, 4))
MODEL = "psm"
DEFAULT_POLICY = "Default Proration Policy"
PARENT, CHILD = discover.PARENT, discover.CHILD


class PermissiveDescribe:
    def object(self, obj):
        return {"createable": True, "updateable": True}

    def field(self, obj, name):
        return {"createable": True, "updateable": True}


def product(pid, **fields):
    return {"Id": pid, "Name": pid, "ProductCode": pid, "IsActive": True, "Family": "Test",
            "SBQQ__SubscriptionType__c": "One-time", "SBQQ__ConfigurationType__c": "Allowed", **fields}


def feature(fid, pid, **fields):
    return {"Id": fid, PARENT: pid, "Name": fid, "SBQQ__MinOptionCount__c": 1,
            "SBQQ__MaxOptionCount__c": 2, "SBQQ__OptionSelectionMethod__c": "Click", **fields}


def option(oid, parent, child, feature_id=None, **fields):
    return {"Id": oid, PARENT: parent, CHILD: child, "SBQQ__Feature__c": feature_id,
            "SBQQ__Type__c": "Component", "SBQQ__Required__c": True, "SBQQ__Selected__c": True,
            "SBQQ__Quantity__c": "2", "SBQQ__MinQuantity__c": "1", "SBQQ__MaxQuantity__c": "4",
            "SBQQ__QuantityEditable__c": True, **fields}


def price(eid, pid, book, currency="USD", value="37.25", **fields):
    return {"Id": eid, "Product2Id": pid, "Pricebook2Id": book, "UnitPrice": value, "CurrencyIsoCode": currency,
            "IsActive": True, "UseStandardPrice": False, **fields}


def config(*ids, books=None, **options):
    return ProductConfig(selection="selected", product_ids=list(ids), price_books=books or
                         [{"source_id": STD, "mode": "reuse"}], **options)


@pytest.fixture
def inventory():
    return discover.Inventory(
        selected={ROOT, OTHER},
        products={pid: product(pid) for pid in (ROOT, NESTED, LEAF, SHARED, OTHER)},
        features={ROOT: [feature("f1", ROOT)]},
        options={
            ROOT: [option("a", ROOT, NESTED, "f1"), option("b", ROOT, SHARED)],
            NESTED: [option("c", NESTED, LEAF)],
            LEAF: [option("d", LEAF, SHARED)],
            OTHER: [option("e", OTHER, SHARED)],
        },
        source_entries=[price(f"source-{n}", pid, STD) for n, pid in enumerate((ROOT, NESTED, LEAF, SHARED, OTHER))],
        targets={
            "ProductCatalog": [{"Id": "catalog", "Name": "Migrated Products", "CatalogType": "Sales"}],
            "ProductRelationshipType": [{"Id": "relationship", "MainProductRoleCat": "Bundle",
                                         "AssociatedProductRoleCat": "BundleComponent"}],
            "Pricebook2": [
                {"Id": STD, "IsStandard": True, "IsActive": True, "Name": "Standard"},
                {"Id": CPQ_BOOK, "IsStandard": False, "IsActive": True, "Name": "CPQ custom"},
                {"Id": BOOK, "IsStandard": False, "IsActive": True, "Name": "RCA custom"},
            ],
            "ProductSellingModel": [{"Id": MODEL, "Name": "One Time", "Status": "Active",
                                     "SellingModelType": "OneTime", "PricingTerm": None, "PricingTermUnit": None}],
            "ProrationPolicy": [{"Id": "policy", "Name": DEFAULT_POLICY}],
        },
    )


def preview(data, choices=None, caps=None, mappings=None):
    return make_preview(Plan(caps or PermissiveDescribe(), data, choices or config(*sorted(data.selected)),
                             mappings or MappingSet()).complete(DEFAULT_POLICY))


def records(result, obj, action=None):
    return [row for row in result["records"] if row["object"] == obj and (action is None or row["action"] == action)]


def test_nested_bundle_shared_product_and_quantity_updates(inventory):
    inventory.products[SHARED]["SBQQ__Component__c"] = True
    result = preview(inventory, config(ROOT, OTHER, structures={"bundle"}))
    assert result["canExecute"]
    assert result["summary"]["bundleProducts"] == 4
    assert result["summary"]["dependentProducts"] == 3
    assert result["summary"]["productFeatures"] == 1
    product_creates = records(result, "Product2", "create")
    assert len(product_creates) == 5
    shared = next(row for row in product_creates if row["source_id"] == SHARED)
    assert shared["fields"]["IsSoldOnlyWithOtherProds"] and "Type" not in shared["fields"]
    assert len(records(result, "ProductCategoryProduct", "create")) == 4
    groups = records(result, "ProductComponentGroup", "create")
    assert len(groups) == 5
    assert next(row for row in groups if row["source_id"] == "f1")["fields"]["MaxBundleComponents"] == "2"
    components = records(result, "ProductRelatedComponent", "create")
    assert len(components) == 5
    assert sum(c["fields"]["ChildProductId"] == {"ref": shared["key"]} for c in components) == 3
    assert all("MinQuantity" not in c["fields"] for c in components)
    updates = records(result, "ProductRelatedComponent", "update")
    assert len(updates) == 5
    assert all(r["fields"]["IsQuantityEditable"] and r["fields"]["MaxQuantity"] == "4" for r in updates)
    bundle_order = [r["source_id"] for r in records(result, "Product2", "update")]
    assert bundle_order.index(ROOT) < bundle_order.index(NESTED) < bundle_order.index(LEAF)


def test_optional_defaults_and_group_limits_are_deferred_until_conversion(inventory):
    inventory.options[ROOT][0].update(SBQQ__Required__c=False, SBQQ__Selected__c=False)
    result = preview(inventory)
    assert result["canExecute"]
    group = next(row for row in records(result, "ProductComponentGroup", "create") if row["source_id"] == "f1")
    component = next(row for row in records(result, "ProductRelatedComponent", "create") if row["source_id"] == "a")
    settings = next(row for row in records(result, "ProductRelatedComponent", "update") if row["source_id"] == "a")
    limits = next(row for row in records(result, "ProductComponentGroup", "update") if row["source_id"] == "f1")
    assert component["fields"]["IsDefaultComponent"] is True
    assert settings["fields"]["IsDefaultComponent"] is False and settings["fields"]["IsQuantityEditable"] is True
    assert "MaxBundleComponents" not in group["fields"] and limits["fields"]["MaxBundleComponents"] == "2"
    assert component["stage"] < 65 < settings["stage"] < limits["stage"]
    inventory.products[ROOT]["SBQQ__ConfigurationType__c"] = "Disabled"
    static = preview(inventory)
    assert not static["canExecute"] and any(i["code"] == "STATIC_OPTION_NOT_SUPPORTED" for i in static["issues"])


@pytest.mark.parametrize(("change", "code"), [
    ({"SBQQ__Quantity__c": "NaN"}, "INVALID_QUANTITY"),
    ({"SBQQ__Feature__c": "not-on-parent"}, "INVALID_FEATURE"),
    ({"SBQQ__Selected__c": False}, "REQUIRED_CONFLICT"),
    ({CHILD: "missing-child"}, "CHILD_PRODUCT_MISSING"),
    ({CHILD: ROOT}, "BUNDLE_CYCLE"),
])
def test_bundle_validation_blocks_ancestors(inventory, change, code):
    inventory.options[LEAF][0].update(change)
    result = preview(inventory)
    assert not result["canExecute"] and code in {i["code"] for i in result["issues"]}
    assert next(p for p in result["products"] if p["sourceId"] == ROOT)["outcome"] == "Blocked"


def test_dynamic_component_pending_rolls_up_bundle_and_price_book_only_has_no_entries(inventory):
    inventory.features[NESTED] = [feature("dynamic", NESTED, SBQQ__OptionSelectionMethod__c="Dynamic")]
    inventory.pending[SHARED].add("MDQ_RAMP:dimension")
    result = preview(inventory, config(ROOT, OTHER, include_price_entries=False))
    assert result["canExecute"]
    assert not records(result, "PricebookEntry")
    assert all(not row["runtimeReady"] for row in result["products"])
    root = next(row for row in result["products"] if row["sourceId"] == ROOT)
    assert {"MDQ_RAMP:dimension", "DYNAMIC_FEATURE_AND_FILTER:dynamic", "PRICE_ENTRIES_NOT_SELECTED"} <= set(
        root["pendingDependencies"]
    )
    assert next(r for r in records(result, "ProductComponentGroup") if r["source_id"] == "dynamic")["action"] == "skip"


@pytest.mark.parametrize(("subscription", "months", "kind", "term", "unit"), [
    ("One-time", None, "OneTime", None, None),
    ("Renewable", 12, "TermDefined", 1, "Annual"),
    ("Renewable", 18, "TermDefined", 18, "Months"),
    ("Evergreen", 3, "Evergreen", 1, "Quarterly"),
])
def test_selling_model_resolution(subscription, months, kind, term, unit):
    resolved = selling.resolve({"SBQQ__SubscriptionType__c": subscription, "SBQQ__SubscriptionTerm__c": months,
                                "SBQQ__SubscriptionPricing__c": "Fixed Price"})
    assert (resolved.kind, resolved.term, resolved.unit) == (kind, term, unit)


def test_missing_term_and_multiple_linked_products(inventory):
    inventory.products[SHARED].update(SBQQ__SubscriptionType__c="Renewable", SBQQ__SubscriptionPricing__c="Fixed Price")
    inventory.targets["Product2"] = [{"Id": "one", "Legacy_CPQ_Product__c": ROOT, "IsActive": True},
                                     {"Id": "two", "Legacy_CPQ_Product__c": ROOT, "IsActive": True}]
    result = preview(inventory)
    assert not result["canExecute"]
    assert {"AMBIGUOUS_TARGET", "NO_SELLING_MODEL", "DEPENDENCY_FAILED"} <= {i["code"] for i in result["issues"]}


def test_multi_book_prices_copy_list_amount_and_add_prerequisites_per_currency(inventory):
    inventory.selected = {SHARED}
    inventory.source_entries = [
        price("std-eur", SHARED, STD, "EUR", "80"), price("legacy-eur", SHARED, CPQ_BOOK, "EUR", "100"),
        price("legacy-usd", SHARED, CPQ_BOOK, "USD", "110"),
    ]
    result = preview(inventory, config(SHARED, books=[{"source_id": CPQ_BOOK, "mode": "existing", "target_id": BOOK}]))
    assert result["canExecute"]
    rows = records(result, "PricebookEntry", "create")
    assert sorted((r["stage"], r["fields"]["CurrencyIsoCode"], r["fields"]["UnitPrice"]) for r in rows) == [
        (81, "EUR", "80"), (81, "USD", "110"), (82, "EUR", "100"), (82, "USD", "110"),
    ]
    assert result["priceBookTargets"] == {CPQ_BOOK: BOOK}
    assert all(r["fields"]["ProductSellingModelId"] == MODEL for r in rows)


def test_conflicting_prices_from_two_mapped_books(inventory):
    alt = "01s000000000000004"
    inventory.targets["Pricebook2"].append({"Id": alt, "IsStandard": False, "IsActive": True, "Name": "Alt"})
    inventory.selected = {SHARED}
    inventory.source_entries += [price("custom", SHARED, CPQ_BOOK, value=25), price("alt", SHARED, alt, value=30)]
    result = preview(inventory, config(SHARED, books=[{"source_id": src, "mode": "existing", "target_id": BOOK}
                                                      for src in (CPQ_BOOK, alt)]))
    assert not result["canExecute"] and "PBE_CONFLICT" in {i["code"] for i in result["issues"]}


def test_inherited_price_is_created_then_set_to_inherit(inventory):
    inventory.selected = {SHARED}
    inventory.source_entries = [price("std", SHARED, STD, value="125"),
                                price("inherited", SHARED, CPQ_BOOK, value="125", UseStandardPrice=True)]
    choices = config(SHARED, books=[{"source_id": CPQ_BOOK, "mode": "existing", "target_id": BOOK}])
    result = preview(inventory, choices)
    assert result["canExecute"]
    std, custom = records(result, "PricebookEntry", "create")
    update = records(result, "PricebookEntry", "update")[0]
    assert std["fields"]["UnitPrice"] == custom["fields"]["UnitPrice"] == "125"
    assert update["fields"] == {"Id": {"ref": custom["key"]}, "UseStandardPrice": True}
    assert std["stage"] < custom["stage"] < update["stage"]
    inventory.source_entries[0]["UnitPrice"] = "120"
    result = preview(inventory, choices)
    assert not result["canExecute"] and "PBE_CONFLICT" in {i["code"] for i in result["issues"]}


def test_reuse_preserves_existing_price_and_model(inventory):
    inventory.selected = {SHARED}
    target = "RCA"
    inventory.targets["Product2"] = [{"Id": target, "Legacy_CPQ_Product__c": SHARED, "IsActive": True, "Name": "Kept"}]
    inventory.targets["ProductSellingModelOption"] = [{"Id": "association", "Product2Id": target, "IsDefault": True,
                                                        "ProductSellingModelId": MODEL}]
    inventory.targets["PricebookEntry"] = [price("existing", target, STD, value="99", ProductSellingModelId=MODEL)]
    result = preview(inventory)
    entry = records(result, "PricebookEntry", "reuse")[0]
    assert result["canExecute"] and entry["fields"] == {} and entry["before"]["UnitPrice"] == "99"
    assert result["products"][0]["pendingDependencies"] == ["EXISTING_PRICE_DIFFERS"]
    assert records(result, "Product2", "reuse")[0]["target_id"] == target


def test_hash_ignores_order_and_bulk_job_ids_but_detects_price_changes(inventory):
    original = preview(inventory)
    reordered = deepcopy(inventory)
    reordered.query_jobs = ["another Salesforce Bulk job"]
    reordered.source_entries.reverse()
    reordered.options[ROOT].reverse()
    assert preview(reordered)["planHash"] == original["planHash"]
    reordered.source_entries[0]["UnitPrice"] = "500"
    assert preview(reordered)["planHash"] != original["planHash"]


def test_product_review_mapping_coverage_and_readonly_picklist_validation(inventory):
    inventory.products[ROOT].update(Description="copied", StockKeepingUnit="abc", QuantityUnitOfMeasure="Each",
                                    CurrencyIsoCode="USD", SBQQ__Component__c=True)
    builtins = {key for r in records(preview(inventory), "Product2") for key in r["fields"] if key != "Id"}
    assert builtins == catalog.targets("product", "Product2")
    mapping = Mapping("map", "Label", rules.PAIRS["product"], rules.CONSTANT, "Product_Label__c", None, "Custom",
                      None, {"type": "string", "length": 20})
    row = records(preview(inventory, mappings=MappingSet([mapping])), "Product2", "create")[0]
    assert row["fields"]["Product_Label__c"] == "Custom"

    class RestrictedDescribe(PermissiveDescribe):
        def field(self, obj, name):
            if obj == "Product2" and name == "QuantityUnitOfMeasure":
                return {"createable": True, "type": "picklist", "restrictedPicklist": True,
                        "picklistValues": [{"value": "Box", "active": True}]}
            return super().field(obj, name)

    result = preview(inventory, caps=RestrictedDescribe())
    assert not result["canExecute"]
    assert any(i["code"] == "FIELD_NOT_WRITABLE" and "QuantityUnitOfMeasure" in i["message"] for i in result["issues"])


def test_worker_only_writes_preview_tracking_and_file(monkeypatch, inventory):
    result = preview(inventory)
    patches, created, files = [], [], []
    batch = {"Id": STD, "Type__c": "Product Preview", "Status__c": "Submitted",
             "Configuration__c": config(ROOT, OTHER).model_dump_json()}
    monkeypatch.setattr(product_tasks, "query_in", lambda sf, query, ids: [batch] if "FROM Migration_Batch" in query else [])
    monkeypatch.setattr(product_tasks, "build_preview", lambda *args: result)
    monkeypatch.setattr(product_tasks.rest, "patch_records", lambda sf, obj, rows:
                        patches.append((obj, rows)) or [{"success": True} for _ in rows])
    monkeypatch.setattr(product_tasks.rest, "create_records", lambda sf, obj, rows:
                        created.append((obj, rows)) or [f"job-{i}" for i in range(len(rows))])
    monkeypatch.setattr(product_tasks.rest, "upload_file", lambda sf, title, filename, data, pid:
                        files.append((filename, json.loads(data), pid)))
    org_id = "00D123456789012"
    sf = SimpleNamespace(auth=SimpleNamespace(token=lambda: SimpleNamespace(org_id=org_id)))
    product_tasks._run(sf, STD, org_id, "preview-request", Settings(
        product_migration_enabled=True, expected_org_id=org_id
    ))
    assert all(obj == "Migration_Batch__c" for obj, _ in patches)
    assert len(created) == 1 and created[0][0] == "Migration_Job__c" and len(created[0][1]) == 5
    assert len({r["Idempotency_Key__c"] for r in created[0][1]}) == 5
    assert all(not r["Runtime_Ready__c"] and r["Outcome__c"] is None for r in created[0][1])
    assert files[0][1]["planHash"] == result["planHash"] == patches[-1][1][0]["Preview_Hash__c"]


def test_discovery_fetches_each_shared_child_once(monkeypatch, inventory):
    fetched = []

    class ReadableDescribe(PermissiveDescribe):
        client = None

        def readable(self, obj, fields):
            return True

    def query_in(sf, query, ids):
        ids = set(ids)
        if "FROM Product2 WHERE Id IN" in query:
            fetched.extend(sorted(ids))
            return [inventory.products[pid] for pid in ids]
        if "FROM SBQQ__ProductOption__c WHERE" in query:
            return [row for pid in ids for row in inventory.options.get(pid, [])]
        if "FROM SBQQ__ProductFeature__c WHERE" in query:
            return [row for pid in ids for row in inventory.features.get(pid, [])]
        pytest.fail(query)

    def bulk_query(query):
        assert "IsActive = true AND SBQQ__SubscriptionType__c != null" in query
        assert "Legacy_CPQ_Product__c = null" in query
        return [inventory.products[ROOT], inventory.products[OTHER]], "query-job"

    choices = ProductConfig(selection="all", price_books=[{"source_id": STD, "mode": "reuse"}])
    monkeypatch.setattr(discover, "query_in", query_in)
    monkeypatch.setattr(discover, "discover_dependencies", lambda caps, result: None)
    monkeypatch.setattr(discover, "discover_targets", lambda caps, config, result: None)
    data = discover.discover(ReadableDescribe(), choices, MappingSet(), SimpleNamespace(query=bulk_query))
    assert set(data.products) == set(inventory.products)
    assert sorted(fetched) == sorted([NESTED, LEAF, SHARED])
    assert data.query_jobs == ["query-job"]


def test_preview_endpoint_is_feature_gated_and_idempotent(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    from app.api import main
    from app.api.idempotency import IdempotencyStore

    settings = Settings(product_migration_enabled=False, expected_org_id="00D123456789012")
    calls = []
    monkeypatch.setattr(main, "get_settings", lambda: settings)
    monkeypatch.setattr(main, "_store", IdempotencyStore(tmp_path / "requests.db"))
    monkeypatch.setattr(main, "run_product_preview", lambda *args: calls.append(args))
    client = TestClient(main.app)
    token = client.post("/oauth/token", data={"grant_type": "client_credentials", "client_id": settings.service_client_id,
                                              "client_secret": settings.service_client_secret}).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    body = {"batchId": STD, "orgId": settings.expected_org_id}
    url = "/v1/product-migrations"
    assert client.post(url, json=body).status_code == 401
    assert client.post(url, json=body, headers=headers).status_code == 403
    settings.product_migration_enabled = True
    assert client.post(url, json={**body, "orgId": "00D123456789013"}, headers=headers).status_code == 403
    assert client.post(url, json={**body, "mode": "RUN"}, headers=headers).status_code == 422
    accepted = client.post(url, json=body, headers=headers)
    assert accepted.status_code == 202 and calls == [(STD, settings.expected_org_id, accepted.json()["requestId"])]
    repeated = client.post(url, json={**body, "batchId": STD[:15]}, headers=headers)
    assert repeated.status_code == 409 and repeated.json()["requestId"] == accepted.json()["requestId"]
    assert len(calls) == 1
