"""Phase 36 drift guard (D-151): the Review Mapping catalog (app/mappings/catalog.py) must describe exactly what the
migration code writes. The real builders and loaders run on the existing test fixtures; every field they write must be
in the catalog, and every catalog row must be written by some fixture (or be on the explicit list below, with a reason).
If this fails after a code change, update app/mappings/catalog.py together with the code."""
from copy import deepcopy

import pytest
from fastapi.testclient import TestClient

from app.api import main
from app.contracts.lineage import build_events
from app.contracts.plan import build_amendment_plans, build_plan
from app.core.config import Settings
from app.mappings import catalog
from app.migration import amendment_quote as aq
from app.migration import load_plan
from app.migration.transform import transform_phase19
from app.migration.validate import validate_phase19
from app.sf.bulk import IngestResult
from quote_fixtures import CPQ_SUB, catalog as quote_catalog
from test_phase19 import source
from test_phase20 import bundle, make_plan
from tests.test_amendment_quote import SUB, build, rest_line, rest_quote
from tests.test_contract_amendments import amend_line, amendment
from tests.test_contract_mdq import m01, mdq_catalog
from tests.test_contracts import catalog as contract_catalog
from tests.test_contracts import discovery, line

ALIASES = {"Quote.Legacy_Quote__c": "QuoteId"}       # the Bulk upsert sets QuoteId through the parent's external Id

# Catalog rows no offline fixture writes, and why. Keep this list short and honest.
NOT_OBSERVED = {
    ("quote", "QuoteLineItem", "UnitPriceUplift"): "patched on a live ramp anchor only (test_phase19_load covers it)",
    ("quote", "QuoteLineGroup", "Type"): "group ramp schedule parent: needs RCA's native ramp calls",
    ("quote", "QuoteLineGroup", "ParentQuoteLineGroupId"): "group ramp schedule parent: needs RCA's native ramp calls",
    ("quote", "QuoteLineGroup", "IsRamped"): "set by RCA's group ramp call, not a field write",
    ("quote", "QuoteLineGroup", "SegmentType"): "set by RCA's group ramp call, not a field write",
    ("quote", "QuoteLineGroup", "SortOrder"): "set by RCA's group ramp call, not a field write",
    ("quote", "QuoteLineItemAttribute", "AttributePicklistValueId"): "picklist attribute: no fixture (C12 not verified)",
    ("contract", "Contract", "Migrated_To_RCA_Contract__c"): "written on the source CPQ contract by load.mark",
    ("contract", "Contract", "RCA_Managed__c"): "in-place mode: written on the source CPQ contract by load.mark",
}
# Objects whose records only the loaders create (keys and Ids): checked by reading the loader code, not by fixtures.
LOADER_ONLY = {("contract", "OrderAction"), ("contract", "AppUsageAssignment")}
LOADER_FIELDS = {("contract", "Order", "ContractId"), ("contract", "OrderItem", "OrderId"),
                 ("contract", "OrderItem", "OrderActionId"), ("contract", "OrderItemRelationship", "MainOrderItemId"),
                 ("contract", "OrderItemRelationship", "AssociatedOrderItemId"),
                 ("contract", "OrderItemRelationship", "RootOrderItemId"),
                 ("quote", "QuoteLineRelationship", "AssociatedQuoteLineId")}


class Seen:
    def __init__(self):
        self.fields: set[tuple[str, str, str]] = set()

    def add(self, partition: str, obj: str, rows) -> None:
        for row in rows:
            for key in row:
                if key not in ("Id", "attributes"):
                    self.fields.add((partition, obj, ALIASES.get(key, key)))


# ------------------------------------------------------------------ quote fixtures

def _standard_plans():
    plans = []
    q, rows, x = source()                                        # subscription + one-time, discount, full address
    q.update({f"SBQQ__{side}{part}__c": f"{side} {part}" for side in ("Billing", "Shipping")
              for part in ("Name", "Street", "City", "State", "PostalCode", "Country")}, **{"SBQQ__PrimaryContact__r.Fax": "+1 0"})
    plans.append(make_plan(q, rows, x))

    q, rows, x = source()                                        # 24 months: per-year unit price
    q["SBQQ__NetAmount__c"] = "240"
    rows = [dict(rows[0], SBQQ__SubscriptionTerm__c="24", SBQQ__Quantity__c="1", SBQQ__EffectiveQuantity__c="1",
                 SBQQ__NetPrice__c="240", SBQQ__NetTotal__c="240")]
    plans.append(make_plan(q, rows, x))

    q, rows, x = source()                                        # line ramp (MDQ): SegmentName
    rows = [dict(rows[0], Id=f"s{i}", SBQQ__Quantity__c=qty, SBQQ__EffectiveQuantity__c=qty, SBQQ__NetPrice__c="100",
                 SBQQ__NetTotal__c=total, SBQQ__SegmentIndex__c=str(i), SBQQ__SegmentKey__c="series",
                 SBQQ__EffectiveStartDate__c=f"{2026 + i}-01-01", SBQQ__EffectiveEndDate__c=f"{2026 + i}-12-31",
                 SBQQ__SegmentLabel__c=f"Year {i}") for i, qty, total in ((1, "2", "200"), (2, "3", "300"))]
    q, rows, x = source(q, rows)
    q["SBQQ__NetAmount__c"] = "500"
    x.catalog.ramp_eligible[x.catalog.rca_by_legacy[CPQ_SUB][0]] = True
    plans.append(make_plan(q, rows, x))

    q, rows, x = source()                                        # CPQ group with dates and a discount
    q["SBQQ__LineItemsGrouped__c"] = "true"
    for row in rows:
        row["SBQQ__Group__c"] = "g1"
    x.groups[q["Id"]] = [{"Id": "g1", "Name": "Group 1", "SBQQ__StartDate__c": "2026-12-01", "SBQQ__EndDate__c": "2027-11-30",
                          "SBQQ__AdditionalDiscountRate__c": "10", "SBQQ__Optional__c": "false",
                          "SBQQ__SeparateContract__c": "false", "SBQQ__SubscriptionTerm__c": "12"}]
    plans.append(make_plan(q, rows, x))

    q, rows, x = source()                                        # configuration attribute (Discount (%))
    x.configurations[CPQ_SUB] = [{"SBQQ__TargetField__c": "Discount (%)", "SBQQ__ApplyToProductOptions__c": "false"}]
    x.catalog.attribute_definitions["0tjATTR"] = {"Id": "0tjATTR", "DataType": "Percent"}
    settings = Settings(quote_attribute_mappings={CPQ_SUB: {"SBQQ__Discount__c": {"definition_id": "0tjATTR"}}})
    check = validate_phase19(q, rows, x, settings)
    assert check.ok, check.error_message()
    plans.append(transform_phase19(q, check, "job"))

    plans.append(make_plan(*bundle()))                           # bundle ramp (Phase 20): copies per year + relationships
    return plans


def _observe_quote_plan(seen: Seen, plan) -> None:
    seen.add("quote", "Quote", [plan.header])
    seen.add("quote", "QuoteLineItem", plan.lines.values())
    seen.add("quote", "QuoteLineGroup", plan.groups.values())
    seen.add("quote", "QuoteLineRelationship", plan.relationships.values())
    seen.add("quote", "QuoteLineItemAttribute", [r for rows in plan.attributes.values() for r in rows])


class RecordingBulk:
    """Records every Bulk row and REST create the Phase 19 loader sends; reports every row as saved."""

    def __init__(self, seen: Seen):
        self.sf, self.seen, self.quote, self.calls = self, seen, None, 0

    def ingest(self, obj, operation, rows, external_id=None, on_started=None):
        self.calls += 1
        on_started(f"bulk{self.calls}")
        if operation != "delete":
            self.seen.add("quote", obj, rows)
        if (obj, operation) == ("Quote", "upsert"):
            self.quote = {"Id": "target", **rows[0]}
        if (obj, operation) == ("Quote", "update"):
            self.quote.update(rows[0])
        return IngestResult(f"bulk{self.calls}", "JobComplete",
                            successful=[{**row, "sf__Id": f"id{i}"} for i, row in enumerate(rows)])

    def ingest_state(self, jid):
        return "JobComplete"


def _observe_quote_load(seen: Seen, plan, monkeypatch) -> None:
    bulk = RecordingBulk(seen)
    track = {"Id": "job"}
    monkeypatch.setattr(load_plan.status, "update_jobs", lambda sf, updates: track.update(updates[0]))
    monkeypatch.setattr(load_plan, "_find_quote", lambda sf, source_id: bulk.quote)
    monkeypatch.setattr(load_plan, "verify_plan", lambda *args: None)
    monkeypatch.setattr(load_plan, "_restore_header", lambda *args: None)

    def create(sf, obj, rows):
        seen.add("quote", obj, rows)
        return [f"{obj}{i}" for i in range(len(rows))]
    monkeypatch.setattr(load_plan.rest, "create_records", create)
    outcome = load_plan.load_plan(bulk, plan, deepcopy(track), [])
    assert outcome.ok, outcome.errors


def _amendment_plans():
    up, errors = build(rest_quote(), [rest_line("L1", CPQ_SUB, "P-CPQ-SUB", 15, 10, 250.0, sub=SUB)])
    assert not errors
    cancel, errors = build(rest_quote(net="-500"), [rest_line("L1", CPQ_SUB, "P-CPQ-SUB", 0, 10, -500.0, sub=SUB)])
    assert not errors
    new, errors = build(rest_quote(net="100"), [rest_line("N1", CPQ_SUB, "P-CPQ-SUB", 2, None, 100.0, net_price=50.0)])
    assert not errors, errors
    return [up, cancel, new]


def _observe_amendment_load(seen: Seen, plan, monkeypatch) -> None:
    def create_many(sf, obj, rows):
        seen.add("quote", obj, rows)
        return [f"{obj}{i}" for i in range(len(rows))]
    monkeypatch.setattr(aq, "_create_many", create_many)
    monkeypatch.setattr(aq.rest, "query", lambda sf, soql: [])
    monkeypatch.setattr(aq, "_patch", lambda sf, obj, rid, fields, code: seen.add("quote", obj, [fields]))
    aq.load(None, plan)


# ------------------------------------------------------------------ contract fixtures

def _contract_plans():
    initial = []
    d = discovery([line("I1", "SUB", 5, 100, 500), line("I2", "ONE", 1, 500, 500, end=None, contract_id=None, sub=None),
                   line("P", "KIT", 2, 500, 1000, end=None, sub=None),
                   line("C1", "ONE", 2, 0, 0, end=None, sub=None, parent="P")],
                  [{"Name": "SUB-0", "SBQQ__OrderProduct__c": "I1"}])
    d.original_orders[0].update({f"{side}{part}": f"{side} {part}" for side in ("Billing", "Shipping")
                                 for part in ("Street", "City", "State", "PostalCode", "Country")}, ShipToContactId="003SHIP")
    d.quotes = [{"Id": "a0zQ1", "SBQQ__Opportunity2__c": "006OPP"}]          # Phase 39: the sales deal
    plan, blockers = build_plan(d, contract_catalog(), job_id="a1NJOB")
    assert blockers == []
    initial.append(plan)
    plan, blockers = build_plan(m01(), mdq_catalog())                 # MDQ ramp
    assert blockers == []
    initial.append(plan)

    amendments = []
    qline = {"SBQQ__SegmentIndex__c": None, "SBQQ__RequiredBy__r": {"SBQQ__UpgradedSubscription__r": {"SBQQ__OrderProduct__c": "P"}}}
    for d in (
        discovery([line("I1", "SUB", 10, 100, 1000),                     # increase, new recurring + one-time, then cancel
                   amend_line("A1", "SUB", 5, 75, 375, revises="I1", start="2026-04-01", order_id="801O2"),
                   amend_line("N1", "SUBM", 2, 50, 100, action="New", start="2026-04-01", order_id="801O2"),
                   amend_line("N2", "ONE", 1, 500, 500, action="New", start="2026-04-01", order_id="801O2", sub=None,
                              contract_id=None),
                   amend_line("A2", "SUB", -15, 25, -375, revises="A1", action="Cancel", start="2026-10-01",
                              order_id="801O3")],
                  amendments=[amendment("801O2", "2026-04-01"), amendment("801O3", "2026-10-01", "150")],
                  quotes=[{"Id": "a0zQ2", "SBQQ__Opportunity2__c": "006OPP2"}]),
        discovery([line("P", "KIT", 1, 500, 500, end=None, sub=None),     # new component under a bundle: No Change parent
                   amend_line("A1", "ONE", 1, 300, 300, action="New", sub=None, contract_id=None, SBQQ__QuoteLine__r=qline)],
                  amendments=[amendment()]),
    ):
        cat = contract_catalog()
        base, blockers = build_plan(d, cat, job_id="a1NJOB")
        assert blockers == []
        events, lineage_blockers, _ = build_events(d)
        assert lineage_blockers == []
        plans, blockers = build_amendment_plans(d, events, cat, base, job_id="a1NJOB", pin_cpq_total=True)
        assert blockers == []
        amendments.extend(plans)
    return initial, amendments


# ------------------------------------------------------------------ the guard

@pytest.fixture
def seen(monkeypatch) -> Seen:
    out = Seen()
    for plan in _standard_plans():
        _observe_quote_plan(out, plan)
        if not plan.bundle_segments and not plan.ramps:
            with monkeypatch.context() as m:
                _observe_quote_load(out, plan, m)
    for plan in _amendment_plans():
        out.add("quote", "Quote", [plan.header])
        out.add("quote", "QuoteLineItem", [ln["record"] for ln in plan.lines])
        with monkeypatch.context() as m:
            _observe_amendment_load(out, plan, m)
    initial, amendments = _contract_plans()
    for plan in initial:
        out.add("contract", "Contract", [plan.contract])
        out.add("contract", "Order", [plan.order])
        out.add("contract", "OrderItem", [ln["record"] for ln in plan.lines])
        out.add("contract", "OrderItemRelationship", [r["record"] for r in plan.relationships])
    for plan in amendments:
        out.add("contract", "Order", [plan.order])
        out.add("contract", "OrderItem", [ln["record"] for ln in plan.lines])
        out.add("contract", "OrderItemRelationship", [r["record"] for r in plan.relationships])
    return out


def _catalog_fields() -> set[tuple[str, str, str]]:
    return {(p.key, o.target_object, name) for p in catalog.PARTITIONS for o in p.objects
            for name in catalog.targets(p.key, o.target_object)}


def test_every_written_field_is_in_the_catalog(seen):
    missing = sorted(seen.fields - _catalog_fields())
    assert not missing, f"The migration writes fields the Review Mapping catalog doesn't list: {missing}"


def test_every_catalog_row_is_written_by_the_code(seen):
    expected = {f for f in _catalog_fields() if f not in NOT_OBSERVED and f not in LOADER_FIELDS
                and (f[0], f[1]) not in LOADER_ONLY and f[0] != "product"}  # product fixtures live in test_products.py
    unused = sorted(expected - seen.fields)
    assert not unused, f"Catalog rows no fixture writes (stale row, or add it to NOT_OBSERVED with a reason): {unused}"


def test_loader_only_fields_are_still_in_the_loader_code():
    """Fields only the loaders write (record Ids and keys) are checked against the loader source text."""
    import inspect

    from app.contracts import load as contract_load
    code = {"contract": inspect.getsource(contract_load), "quote": inspect.getsource(load_plan)}
    for partition, _, name in LOADER_FIELDS:
        assert f'"{name}"' in code[partition], name
    code = code["contract"]
    for name in ("OrderAction", "AppUsageAssignment", "AppUsageType", "RecordId", "SourceAssetId"):
        assert name in code, name


def test_quote_partition_comes_first_with_quote_and_quote_line_tabs():
    body = catalog.as_json()
    assert [p["key"] for p in body["partitions"]] == ["quote", "contract", "product"]
    quote = body["partitions"][0]
    assert quote["endpoint"] == "/v1/migrations"
    assert [o["targetObject"] for o in quote["objects"]][:2] == ["Quote", "QuoteLineItem"]
    assert [o["sourceObject"] for o in quote["objects"]][:2] == ["SBQQ__Quote__c", "SBQQ__QuoteLine__c"]
    assert body["partitions"][1]["endpoint"] == "/v1/contract-migrations"
    keys = [r["key"] for p in body["partitions"] for o in p["objects"] for r in o["rows"]]
    assert len(keys) == len(set(keys))
    assert all(r["kind"] in {"Direct", "Derived", "Lookup", "Constant", "Generated"} and r["description"]
               for p in body["partitions"] for o in p["objects"] for r in o["rows"])


def test_get_mappings_needs_the_bearer_token_and_serves_the_catalog(monkeypatch):
    from app.api import mappings as mappings_api
    from app.core.config import Settings
    monkeypatch.setattr(mappings_api, "get_settings", lambda: Settings(custom_mappings_enabled=False))
    client = TestClient(main.app)
    assert client.get("/v1/mappings").status_code == 401
    s = main.get_settings()
    token = client.post("/oauth/token", data={"grant_type": "client_credentials", "client_id": s.service_client_id,
                                              "client_secret": s.service_client_secret}).json()["access_token"]
    r = client.get("/v1/mappings", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    body = r.json()
    assert body["customEnabled"] is False and body["customError"] is None
    for p in body["partitions"]:            # the custom-mapping keys are extra; the built-in rows are the catalog's
        for o in p["objects"]:
            assert o.pop("editable") is False
            o.pop("pair")
    assert {"partitions": body["partitions"]} == catalog.as_json()
