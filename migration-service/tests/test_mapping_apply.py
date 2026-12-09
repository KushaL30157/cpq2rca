"""Phase 36c (D-154): custom mappings applied in the quote migration, offline."""
from copy import deepcopy
from types import SimpleNamespace

import pytest

from app.core.config import Settings
from app.mappings import apply, rules
from app.mappings.apply import CustomValueInvalid, Mapping, MappingSet, convert, for_run
from app.mappings.cache import MappingCache
from app.migration import amendment_quote as aq
from app.migration import load_plan
from app.workers import tasks
from quote_fixtures import CPQ_SUB
from test_mapping_catalog import _standard_plans
from test_phase19 import source
from test_phase20 import bundle, make_plan
from tests.test_amendment_quote import SUB, extracted, lineage, rest_line, rest_quote
from tests.test_amendment_quote import catalog as aq_catalog


def meta(name, type_="string", **kw):
    return {"name": name, "label": name, "type": type_, "createable": True, "updateable": True, **kw}


def mapping(pair, target, tmeta, source=None, smeta=None, constant=None, mid="a1R000000000001AAA", name="MFM-0001"):
    kind = rules.FIELD_COPY if source else rules.CONSTANT
    return Mapping(mid, name, rules.PAIRS[pair], kind, target, source, constant, smeta, tmeta)


NOTE = mapping("quote", "Description", meta("Description", "textarea", length=32000), constant="Migrated from CPQ")
LINE_NOTE = mapping("quote_line", "Description", meta("Description", length=255), source="SBQQ__Description__c",
                    smeta=meta("SBQQ__Description__c", "textarea", length=255), mid="a1R000000000002AAA", name="MFM-0002")
LINE_SEATS = mapping("quote_line", "Seats__c", meta("Seats__c", "double", precision=18, scale=0), source="Seats_Src__c",
                     smeta=meta("Seats_Src__c", "double", precision=18, scale=0), mid="a1R000000000003AAA", name="MFM-0003")
SET = MappingSet([NOTE, LINE_NOTE, LINE_SEATS])


# ------------------------------------------------------------------ no mappings = exactly the built-in plan

def test_an_empty_set_changes_no_plan_and_no_snapshot():
    for plan in _standard_plans():
        before = deepcopy(plan)
        MappingSet().apply_quote_plan(plan, {}, {})
        assert plan == before and plan.custom is None
        assert plan.snapshot() == before.snapshot() and "customMappings" not in plan.snapshot()


def test_an_empty_amendment_set_changes_nothing():
    lines = [rest_line("L1", CPQ_SUB, "P-CPQ-SUB", 15, 10, 250.0, sub=SUB)]
    base, _ = aq.build(rest_quote(), lines, extracted(), lineage(), aq_catalog(), "a1NJOB000000001AAA")
    same, _ = aq.build(rest_quote(), lines, extracted(), lineage(), aq_catalog(), "a1NJOB000000001AAA", MappingSet())
    assert same == base and same.snapshot() == base.snapshot()


# ------------------------------------------------------------------ values reach the plan

def test_values_reach_the_header_and_every_line():
    q, rows, x = source()
    rows[0]["SBQQ__Description__c"], rows[0]["Seats_Src__c"] = "Line one", "12.0"
    plan = make_plan(q, rows, x)
    SET.apply_quote_plan(plan, q, {r["Id"]: r for r in rows})
    assert plan.header["Description"] == "Migrated from CPQ"
    assert plan.lines["one"]["Description"] == "Line one" and plan.lines["one"]["Seats__c"] == "12"
    assert plan.lines["two"]["Description"] is None                    # no CPQ value: explicitly empty
    assert plan.custom_fields("QuoteLineItem") == {"Description", "Seats__c"}
    assert plan.custom_fields("Quote") == {"Description"}
    assert '"customMappings":[' in plan.snapshot() and '"target":"Quote.Description"' in plan.snapshot()
    assert "customMappingsSkipped" not in plan.snapshot()


def test_bundle_ramp_copies_take_their_cpq_line_value():
    q, rows, x = bundle()
    for row in rows:
        row["SBQQ__Description__c"] = f"from {row['Id']}"
    plan = make_plan(q, rows, x)
    SET.apply_quote_plan(plan, q, {r["Id"]: r for r in rows})
    copies = [key for key in plan.lines if key.startswith("parent:")]
    assert len(copies) == 2 and all(plan.lines[k]["Description"] == "from parent" for k in copies)
    assert all(row["Description"] == f"from {plan.baseline.lineage[key]['source']}" for key, row in plan.lines.items())


def test_custom_fields_are_never_compared_or_restored(monkeypatch):
    """D-154: an org automation that overwrites a custom-mapped field doesn't fail or change the load."""
    q, rows, x = source()
    plan = make_plan(q, rows, x)
    SET.apply_quote_plan(plan, q, {r["Id"]: r for r in rows})
    saved = {**plan.header, "Description": "overwritten by the org"}
    patches = []
    monkeypatch.setattr(load_plan, "_scoped", lambda *a, **k: [saved])
    monkeypatch.setattr(load_plan, "_patch", lambda journal, obj, rows: patches.append(rows))
    load_plan._restore_header(SimpleNamespace(sf=None), "0Q0X", plan.header, plan.custom_fields("Quote"))
    assert patches == []
    with pytest.raises(load_plan.WriteRejected):                    # without the ignore list it would patch and fail
        load_plan._restore_header(SimpleNamespace(sf=None), "0Q0X", plan.header)
    assert patches and "Description" in patches[0][0]


def test_custom_fields_need_no_update_access():
    q, rows, x = source()
    plan = make_plan(q, rows, x)
    before = deepcopy(plan)
    SET.apply_quote_plan(plan, q, {r["Id"]: r for r in rows})

    class Caps:
        def writable(self, obj, fields, operation="createable"):
            return operation != "updateable" or "Description" not in fields

        def readable(self, obj, fields):
            return True

        def object(self, name):
            return {"deletable": True}
    assert load_plan.target_access_errors(plan, Caps()) == load_plan.target_access_errors(before, Caps())


def test_amendment_quote_header_and_every_line_cancel_included():
    lines = [rest_line("L1", CPQ_SUB, "P-CPQ-SUB", 0, 10, -166.65, sub=SUB, SBQQ__Description__c="cancelled seat",
                       Seats_Src__c=3.0)]
    plan, errors = aq.build(rest_quote(net="-166.65"), lines, extracted(), lineage(), aq_catalog(), "a1NJOB000000001AAA", SET)
    assert not errors and plan.lines[0]["action"] == "Cancel"
    assert plan.header["Description"] == "Migrated from CPQ"
    assert plan.lines[0]["record"]["Description"] == "cancelled seat" and plan.lines[0]["record"]["Seats__c"] == "3"
    assert '"customMappings"' in plan.snapshot()


# ------------------------------------------------------------------ value conversion

def test_convert_writes_canonical_strings():
    assert convert("12.50", meta("a", "currency"), meta("b", "double")) == "12.5"
    assert convert(12.0, meta("a", "double"), meta("b", "int")) == "12"
    assert convert(True, meta("a", "boolean"), meta("b", "boolean")) == "true"
    assert convert("false", meta("a", "boolean"), meta("b", "boolean")) == "false"
    assert convert("2026-01-31", meta("a", "date"), meta("b", "date")) == "2026-01-31"
    assert convert("2026-01-31T10:00:00.000+0530", meta("a", "datetime"), meta("b", "datetime")) == "2026-01-31T04:30:00.000Z"
    assert convert("2026-01-31T04:30:00.000Z", meta("a", "datetime"), meta("b", "datetime")) == "2026-01-31T04:30:00.000Z"
    assert convert("  hello ", meta("a"), meta("b")) == "hello"
    assert convert("", meta("a"), meta("b")) is None and convert(None, meta("a", "double"), meta("b", "double")) is None


REGION = mapping("quote", "Region__c", meta("Region__c", "picklist", restrictedPicklist=True,
                                            picklistValues=[{"value": "EMEA", "active": True}]),
                 source="Region_Src__c", smeta=meta("Region_Src__c", "picklist"))


def test_a_value_the_target_cannot_take_is_detected():
    assert REGION.value({"Region_Src__c": "EMEA"}) == "EMEA"
    with pytest.raises(CustomValueInvalid, match="restricted target picklist"):
        REGION.value({"Region_Src__c": "LATAM"})
    short = mapping("quote", "Code__c", meta("Code__c", length=3), source="Src__c", smeta=meta("Src__c", length=3))
    with pytest.raises(CustomValueInvalid, match="longer than 3"):
        short.value({"Src__c": "ABCD"})


def test_a_bad_value_is_left_out_and_noted_never_failing_the_quote():
    q, rows, x = source()
    q["Region_Src__c"] = "LATAM"
    plan = make_plan(q, rows, x)
    MappingSet([REGION]).apply_quote_plan(plan, q, {r["Id"]: r for r in rows})
    assert "Region__c" not in plan.header
    assert len(plan.custom["skipped"]) == 1 and "LATAM" in plan.custom["skipped"][0]
    assert '"customMappingsSkipped"' in plan.snapshot()


def test_a_bad_amendment_line_value_is_left_out():
    seats = mapping("quote_line", "Seats__c", meta("Seats__c", "double", precision=18, scale=0), source="Seats_Src__c",
                    smeta=meta("Seats_Src__c", "double"))
    lines = [rest_line("L1", CPQ_SUB, "P-CPQ-SUB", 15, 10, 250.0, sub=SUB, Seats_Src__c="not a number")]
    plan, errors = aq.build(rest_quote(), lines, extracted(), lineage(), aq_catalog(), "a1NJOB000000001AAA",
                            MappingSet([seats]))
    assert not errors and "Seats__c" not in plan.lines[0]["record"]
    assert "not a number" in plan.custom["skipped"][0] and '"customMappingsSkipped"' in plan.snapshot()


# ------------------------------------------------------------------ for_run: once per batch, from the cache

class Caps:
    """CapabilityCache stand-in; its client fails the test if anything queries Salesforce."""

    def __init__(self, describes):
        self.describes = describes
        self.client = SimpleNamespace(request=lambda *a, **k: pytest.fail("for_run must not call Salesforce"))

    def object(self, name):
        fields = self.describes.get(name)
        return None if fields is None else {"fields": fields}


DESCRIBES = {"SBQQ__Quote__c": [meta("SBQQ__Notes__c", "textarea", length=255)],
             "Quote": [meta("Description", "textarea", length=32000), meta("Email", "email", length=80)],
             "SBQQ__QuoteLine__c": [], "QuoteLineItem": [], "Order": [meta("Description", "textarea", length=32000)]}


def record(rid, pair, target, kind="Constant", source=None, constant="x", name="MFM-0001"):
    return {"Id": rid, "Name": name, "Pair__c": rules.PAIRS[pair].picklist, "Mapping_Type__c": kind,
            "Target_Object__c": rules.PAIRS[pair].target_object, "Target_Field__c": target, "Source_Field__c": source,
            "Constant_Value__c": constant, "Active__c": True}


def cache_with(*records):
    cache = MappingCache()
    for r in records:
        cache.put(r)
    cache.loaded = True
    return cache


ON = Settings(custom_mappings_enabled=True)


def test_for_run_is_empty_when_switched_off_and_never_loads():
    cache = MappingCache()
    assert not for_run(Caps(DESCRIBES), "quote", Settings(custom_mappings_enabled=False), cache)
    assert not cache.loaded


def test_for_run_validates_the_partition_from_the_cache():
    cache = cache_with(record("a1R000000000001AAA", "quote", "Description", "Field Copy", "SBQQ__Notes__c", None),
                       record("a1R000000000002AAA", "order", "Description", name="MFM-0002"))
    result = for_run(Caps(DESCRIBES), "quote", ON, cache)
    assert [m.target_field for m in result.mappings] == ["Description"] and result.source_fields("SBQQ__Quote__c") == ["SBQQ__Notes__c"]


def test_for_run_skips_a_mapping_that_is_no_longer_valid():
    cache = cache_with(record("a1R000000000001AAA", "quote", "Email"),                 # now built-in
                       record("a1R000000000002AAA", "quote", "Gone__c", name="MFM-0002"),  # field deleted
                       record("a1R000000000003AAA", "quote", "Description", name="MFM-0003"))
    result = for_run(Caps(DESCRIBES), "quote", ON, cache)
    assert [m.name for m in result.mappings] == ["MFM-0003"]
    notes = " ".join(result.skipped)
    assert "MFM-0001 (Quote.Email)" in notes and "MFM-0002 (Quote.Gone__c)" in notes


def test_for_run_runs_without_custom_mappings_when_they_cannot_be_loaded():
    def broken():
        raise RuntimeError("down")
    result = for_run(Caps(DESCRIBES), "quote", ON, MappingCache(), sf_factory=broken)
    assert not result.mappings and "could not be loaded" in result.skipped[0]


def test_skipped_mappings_are_noted_in_the_snapshot():
    q, rows, x = source()
    plan = make_plan(q, rows, x)
    MappingSet([NOTE], ["Skipped, no longer valid: MFM-0009 (Quote.Gone__c)"]).apply_quote_plan(plan, q, {})
    assert plan.header["Description"] == "Migrated from CPQ"
    assert "MFM-0009" in plan.snapshot() and '"customMappingsSkipped"' in plan.snapshot()


# ------------------------------------------------------------------ the worker

def test_run_batch_validates_once_and_passes_the_set_to_every_chunk(monkeypatch):
    seen = []
    monkeypatch.setattr(tasks, "BulkClient", lambda: SimpleNamespace(sf=None))
    monkeypatch.setattr(tasks, "CapabilityCache", lambda sf: "caps")
    monkeypatch.setattr(tasks, "for_run", lambda caps, partition, s: (seen.append(("for_run", partition)), SET)[1])
    monkeypatch.setattr(tasks, "migrate_chunk", lambda *a: seen.append(("chunk", a[5])))
    monkeypatch.setattr(tasks, "get_settings", lambda: Settings(chunk_size=1, reprice_enabled=False))
    monkeypatch.setattr(tasks, "_set_batch_quietly", lambda *a, **k: None)
    request = SimpleNamespace(batchId="B", jobs=[SimpleNamespace(model_dump=lambda i=i: {"jobId": i}) for i in ("1", "2")])
    tasks.run_batch(request, "r")
    assert seen == [("for_run", "quote"), ("chunk", SET), ("chunk", SET)]


# ------------------------------------------------------------------ contract migration (36d)

from app.contracts import discover as contract_discover                       # noqa: E402
from app.contracts.lineage import build_events                                # noqa: E402
from app.contracts.plan import build_amendment_plans, build_plan              # noqa: E402
from tests.test_contract_amendments import amend_line, amendment              # noqa: E402
from tests.test_contract_mdq import m01, mdq_catalog                          # noqa: E402
from tests.test_contracts import catalog as contract_catalog                  # noqa: E402
from tests.test_contracts import discovery, line                              # noqa: E402

C_NOTE = mapping("contract", "Description", meta("Description", "textarea", length=32000), source="ContractNumber",
                 smeta=meta("ContractNumber", "string", length=30), mid="a1R000000000011AAA", name="MFM-0011")
O_REF = mapping("order", "PoNumber", meta("PoNumber", length=80), source="OrderNumber",
                smeta=meta("OrderNumber", "string", length=30), mid="a1R000000000012AAA", name="MFM-0012")
OI_NOTE = mapping("order_item", "Description", meta("Description", length=255), source="Line_Note__c",
                  smeta=meta("Line_Note__c", length=255), mid="a1R000000000013AAA", name="MFM-0013")
CONTRACT_SET = MappingSet([C_NOTE, O_REF, OI_NOTE])


def _amended():
    qline = {"SBQQ__SegmentIndex__c": None, "SBQQ__RequiredBy__r": {"SBQQ__UpgradedSubscription__r": {"SBQQ__OrderProduct__c": "P"}}}
    d = discovery([line("I1", "SUB", 10, 100, 1000, Line_Note__c="initial"),
                   line("P", "KIT", 1, 500, 500, end=None, sub=None, Line_Note__c="kit"),
                   amend_line("A1", "SUB", 5, 75, 375, revises="I1", start="2026-04-01", order_id="801O2", Line_Note__c="more"),
                   amend_line("N1", "ONE", 1, 300, 300, action="New", sub=None, contract_id=None, order_id="801O2",
                              SBQQ__QuoteLine__r=qline, Line_Note__c="component")],
                  amendments=[amendment("801O2", "2026-04-01")])
    cat = contract_catalog()
    plan, blockers = build_plan(d, cat, job_id="a1NJOB")
    assert blockers == []
    events, lineage_blockers, _ = build_events(d)
    assert lineage_blockers == []
    plans, blockers = build_amendment_plans(d, events, cat, plan, job_id="a1NJOB", pin_cpq_total=True)
    assert blockers == []
    return d, plan, plans


def test_an_empty_set_changes_no_contract_plan():
    d, plan, plans = _amended()
    before = deepcopy((plan, plans))
    assert MappingSet().apply_contract(d, plan, plans) is None
    assert (plan, plans) == before


def test_contract_values_reach_contract_orders_and_lines():
    d, plan, plans = _amended()
    summary = CONTRACT_SET.apply_contract(d, plan, plans)
    assert plan.contract["Description"] == "00000100"
    assert plan.order["PoNumber"] == d.original_order["OrderNumber"]
    assert {ln["source"]: ln["record"].get("Description") for ln in plan.lines} == {"I1": "initial", "P": "kit"}
    assert plans[0].order["PoNumber"] == plans[0].cpq_order["OrderNumber"]
    by_kind = {ln["kind"]: ln for ln in plans[0].lines}
    assert by_kind["amend"]["record"]["Description"] == "more"
    assert "Description" not in by_kind["nochange"]["record"]                 # no CPQ line of its own
    assert [m["target"] for m in summary["mappings"]] == ["Contract.Description", "Order.PoNumber", "OrderItem.Description"]
    assert "skipped" not in summary


def test_mdq_ramp_copies_take_their_cpq_line_value():
    d = m01()
    for row in d.lines:
        row["Line_Note__c"] = f"note {row['Id']}"
    plan, blockers = build_plan(d, mdq_catalog())
    assert blockers == []
    MappingSet([OI_NOTE]).apply_contract(d, plan, [])
    assert all(ln["record"]["Description"] == f"note {ln['source'].split('#')[0]}" for ln in plan.lines)


def test_a_bad_contract_value_is_left_out_and_noted():
    d, plan, plans = _amended()
    short = mapping("contract", "Description", meta("Description", length=3), source="ContractNumber",
                    smeta=meta("ContractNumber", "string", length=30))
    summary = MappingSet([short], ["Skipped, no longer valid: MFM-0019 (Order.Gone__c)"]).apply_contract(d, plan, plans)
    assert "Description" in plan.contract and plan.contract["Description"].startswith("Created by")   # built-in value kept
    assert any("longer than 3" in s for s in summary["skipped"]) and any("MFM-0019" in s for s in summary["skipped"])


def test_discover_adds_the_custom_source_fields(monkeypatch):
    seen = []
    monkeypatch.setattr(contract_discover.rest, "query", lambda sf, soql: seen.append(soql) or [])
    contract_discover.discover(None, "800C", {"Contract": ["Region__c", "Id"]})
    fields = [x.strip() for x in seen[0].split(" FROM ")[0].removeprefix("SELECT ").split(",")]
    assert fields[-1] == "Region__c" and fields.count("Id") == 1
    seen.clear()
    contract_discover.discover(None, "800C")
    assert seen[0] == f"SELECT {contract_discover.CONTRACT_FIELDS} FROM Contract WHERE Id = '800C'"
