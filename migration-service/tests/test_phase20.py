import json
from copy import deepcopy
from decimal import Decimal

import pytest

from app.core.config import Settings
from app.migration import codes, load_plan, reconcile
from app.migration.transform import transform_phase19
from app.migration.validate import validate_phase19
from test_phase19 import source
from test_phase19_load import Bulk, setup
from quote_fixtures import CPQ_ONE, CPQ_SUB, PSM_TERM, RCA_ONE, RCA_SUB, STD_PB, line

SHAPE = "Quote|false|Draft|bundle-ramp"
OPTIONS = {"SBQQ__RequiredBy__c": "parent", "SBQQ__OptionType__c": "Related Product", "SBQQ__Bundled__c": "false"}


def bundle(years=2, parent_total="100.01", parent_qty="1"):
    q, _, _ = source()
    rows = [
        dict(line("parent", q["Id"], CPQ_ONE, "Parent", "Renewable", parent_qty, parent_total, parent_total),
             SBQQ__Bundle__c="true", SBQQ__EffectiveStartDate__c="2027-01-01",
             SBQQ__EffectiveEndDate__c=f"{2026 + years}-12-31"),
        dict(line("sibling", q["Id"], "source-sibling", "Sibling", "Renewable", "1", "0", "0"),
             **{**OPTIONS, "SBQQ__Bundled__c": "true"}, SBQQ__ProductOption__c="sibling-option",
             SBQQ__EffectiveStartDate__c="2027-01-01", SBQQ__EffectiveEndDate__c=f"{2026 + years}-12-31"),
    ]
    for index in range(1, years + 1):
        rows.append(dict(line(f"mdq{index}", q["Id"], CPQ_SUB, "MDQ", "Renewable", str(index + 1), "100",
                              str((index + 1) * 100), seg=str(index)),
                         **OPTIONS, SBQQ__ProductOption__c="mdq-option", SBQQ__SegmentKey__c="mdq-series",
                         SBQQ__EffectiveStartDate__c=f"{2026 + index}-01-01",
                         SBQQ__EffectiveEndDate__c=f"{2026 + index}-12-31"))
    q, rows, x = source(q, rows)
    q["SBQQ__NetAmount__c"] = str(sum(Decimal(row["SBQQ__NetTotal__c"]) for row in rows))
    x.source_products["source-sibling"] = {"SBQQ__HasConfigurationAttributes__c": False}
    c = x.catalog
    c.rca_by_legacy["source-sibling"] = ["target-sibling"]
    for pid in ("target-sibling", RCA_ONE):
        c.psmo_by_product[pid] = [(PSM_TERM, "TermDefined", True)]
        c.pbe[pid, STD_PB, "USD", PSM_TERM] = f"pbe-{pid}"
    for pid, included in ((RCA_SUB, False), ("target-sibling", True)):
        c.components[RCA_ONE, pid] = [{"Id": f"component-{pid}", "ProductRelationshipTypeId": "relation",
                                       "QuantityScaleMethod": "Constant", "DoesBundlePriceIncludeChild": included}]
    return q, rows, x


def make_plan(q, rows, x):
    check = validate_phase19(q, rows, x, Settings())
    assert check.ok, check.error_message()
    return transform_phase19(q, check, "job")


@pytest.mark.parametrize("years, total, qty, amounts", [
    (2, "100.01", "1", ["50.00", "50.01"]),
    (3, "120.00", "2", ["40.00", "40.00", "40.00"]),
])
def test_bundle_allocations_preserve_lineage_and_segment_local_relationships(years, total, qty, amounts):
    plan = make_plan(*bundle(years, total, qty))
    assert len(plan.lines) == years * 3
    for year, expected in enumerate(amounts, 1):
        parent, child, sibling = f"parent:{year}", f"mdq{year}:{year}", f"sibling:{year}"
        assert plan.baseline.line_totals[parent] == Decimal(expected)
        assert plan.baseline.line_totals[sibling] == 0
        assert plan.lines[parent]["Quantity"] == qty and plan.lines[child]["Quantity"] == str(year + 1)
        assert plan.relationships[child]["MainQuoteLineId"] == plan.relationships[sibling]["RootQuoteLineId"] == parent
        assert plan.lines[parent].get("Legacy_Quote_Line__c") == ("parent" if year == 1 else None)
    raw = plan.snapshot(dict(zip(plan.lines, map(str, range(len(plan.lines))), strict=True)))
    assert json.loads(raw)["version"] == 3
    assert reconcile.saved_baseline(raw).lineage[f"parent:{years}"]["source"] == "parent"


@pytest.mark.parametrize("problem, message", [
    ("calendar gap", "contiguous"),
    ("calendar overlap", "contiguous"),
    ("missing component", "unique target catalog match"),
    ("nested", "flat"),
    ("mixed model", "selling model"),
    ("precision", "Unit-price precision"),
])
def test_bundle_holds_unverified_shapes(problem, message):
    q, rows, x = bundle(parent_qty="2" if problem == "precision" else "1")
    if problem in {"calendar gap", "calendar overlap"}:
        rows[-1]["SBQQ__EffectiveStartDate__c"] = "2028-01-02" if problem == "calendar gap" else "2027-12-31"
    elif problem == "missing component":
        x.catalog.components.clear()
    elif problem == "nested":
        rows[1]["SBQQ__Bundle__c"] = "true"
        for row in rows[2:]:
            row["SBQQ__RequiredBy__c"] = "sibling"
        x.catalog.components["target-sibling", RCA_SUB] = x.catalog.components[RCA_ONE, RCA_SUB]
    elif problem == "mixed model":
        rows[0]["SBQQ__Product__r.SBQQ__SubscriptionType__c"] = "One-time"
    check = validate_phase19(q, rows, x, Settings())
    assert not check.ok and message in check.error_message()


def proportional(rows, x, editable):
    """Phase 42 (MIG20 catalog since 2026-12-15): CPQ 'Component' options -> RCA Proportional components."""
    for row in rows[1:]:
        row["SBQQ__OptionType__c"] = "Component"
    for comps in x.catalog.components.values():
        comps[0].update(QuantityScaleMethod="Proportional", Quantity=1, IsQuantityEditable=editable)


def test_proportional_editable_component_keeps_its_ramp_quantities():
    q, rows, x = bundle()
    proportional(rows, x, editable=True)
    plan = make_plan(q, rows, x)
    assert [plan.lines[f"mdq{y}:{y}"]["Quantity"] for y in (1, 2)] == ["2", "3"]
    assert plan.relationships["mdq1:1"]["AssociatedQuantScaleMethod"] == "Proportional"


def test_proportional_fixed_component_must_equal_parent_times_component_quantity():
    q, rows, x = bundle()
    proportional(rows, x, editable=False)
    check = validate_phase19(q, rows, x, Settings())
    assert not check.ok and "quantity differs from its catalog relationship" in check.error_message()


def test_separate_ramp_beside_bundle_is_a_different_held_shape():
    q, rows, x = bundle()
    for row in rows[2:]:
        row["SBQQ__RequiredBy__c"] = ""
    check = validate_phase19(q, rows, x, Settings())
    assert "bundle-ramp" not in check.shape and not check.ok


def test_reprice_detects_wrong_allocations_with_same_quote_subtotal():
    plan = make_plan(*bundle())
    ids = dict(zip(plan.lines, map(str, range(len(plan.lines))), strict=True))
    baseline = reconcile.saved_baseline(plan.snapshot(ids))
    actual = [{"Id": ids[key], "TotalPrice": str(total)} for key, total in plan.baseline.line_totals.items()]
    quote = {"CurrencyIsoCode": "USD", "Subtotal": str(plan.baseline.subtotal)}
    assert reconcile._compare(baseline, quote, actual) == []
    actual[0]["TotalPrice"] = str(Decimal(actual[0]["TotalPrice"]) + 1)
    actual[1]["TotalPrice"] = str(Decimal(actual[1]["TotalPrice"]) - 1)
    errors = reconcile._compare(baseline, quote, actual)
    assert any("2027-01-01" in msg for msg in errors)
    assert all("Quote subtotal" not in msg for msg in errors)


@pytest.mark.parametrize("defect, message", [
    ("missing line", "missing or duplicate"),
    ("duplicate product", "missing or in the wrong segment"),
    ("cross-segment root", "segment-local option paths"),
])
def test_clone_readback_rejects_wrong_bundle_membership(monkeypatch, defect, message):
    plan = make_plan(*bundle())
    groups = [{"Id": "schedule", "Type": "RampScheduleGroup"}]
    saved_lines = []
    ids = {}
    for group_id, period in plan.groups.items():
        groups.append({"Id": group_id, "Type": "CPQQuoteGroup", "ParentQuoteLineGroupId": "schedule",
                       "IsRamped": True, "SegmentType": "Yearly", **period})
    for key, line_row in plan.lines.items():
        ids[key] = f"r-{key}"
        saved_lines.append({**line_row, "Id": ids[key], "QuoteLineGroupId": plan.line_groups[key],
                            "RampIdentifier": line_row["Product2Id"], "SegmentIdentifier": key})
    links = [load_plan._relationship(key, row, ids) for key, row in plan.relationships.items()]
    monkeypatch.setattr(load_plan, "_scoped", lambda sf, obj, fields, where: groups if obj == "QuoteLineGroup" else links)
    monkeypatch.setattr(load_plan, "_read_lines", lambda *args: saved_lines)
    assert load_plan._match_ramped_bundle(None, "target", plan, 2, verify_values=True) == ids
    if defect == "missing line":
        saved_lines.pop()
    elif defect == "duplicate product":
        saved_lines[-1]["Product2Id"] = saved_lines[-2]["Product2Id"]
        saved_lines[-1]["RampIdentifier"] = saved_lines[-2]["RampIdentifier"]
    else:
        links[-1]["RootQuoteLineId"] = ids["parent:1"]
    with pytest.raises(load_plan.WriteRejected, match=message):
        load_plan._match_ramped_bundle(None, "target", plan, 2)


def test_bundle_snapshot_capacity_reserves_target_ids_before_any_write(monkeypatch):
    plan = make_plan(*bundle())
    monkeypatch.setattr(load_plan.status, "MAX_SNAPSHOT", len(plan.snapshot()))
    bulk = Bulk()
    result = load_plan.load_plan(bulk, plan, bulk.track, [])
    assert result.error_code == codes.QUOTE_DATA_NOT_RECONCILABLE and bulk.calls == []


@pytest.mark.parametrize("pending, failure_code", [(False, codes.SF_LOAD_ERROR), (True, codes.LOAD_STATE_UNKNOWN)])
def test_bundle_clone_failure_and_unknown_write_recovery(monkeypatch, pending, failure_code):
    plan = make_plan(*bundle())
    bulk = Bulk()
    setup(monkeypatch, bulk)

    def fail(journal, quote_id, plan):
        if pending:
            journal.record({"kind": "unconfirmed", "label": "clone bundle"})
        raise load_plan.WriteRejected("Clone did not complete")

    monkeypatch.setattr(load_plan, "_load_ramped_bundle", fail)
    result = load_plan.load_plan(bulk, plan, deepcopy(bulk.track), [])
    assert result.error_code == failure_code
    assert bool(bulk.quote) == pending
    if pending:
        calls = len(bulk.calls)
        retry = load_plan.load_plan(bulk, plan, deepcopy(bulk.track), [])
        assert retry.error_code == failure_code and len(bulk.calls) == calls
