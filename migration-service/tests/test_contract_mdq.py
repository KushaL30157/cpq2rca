"""Phase 31 offline tests: MDQ series -> RCA ramp lines (D-140..D-142). Shapes mirror fixtures M01-M07."""
from decimal import Decimal

from app.contracts import codes
from app.contracts.plan import build_plan
from app.contracts.reconcile import _collapse, expected_timelines
from app.contracts.validate import validate
from tests.test_contracts import catalog, discovery, line, order


def seg(lid, idx, qty, unit, year, key="K1", product="SUB", months=12, **kw):
    start = f"{2025 + year}-01-01"
    end = f"{2025 + year}-12-31" if months == 12 else f"{2025 + year}-06-30"
    return line(lid, product, qty, unit, qty * unit, ServiceDate=start, end=end, SBQQ__SegmentIndex__c=idx, SBQQ__SegmentKey__c=key, **kw)


def mdq_catalog(**extra):
    cat = catalog()
    for p in cat.products.values():
        p["canRamp"] = True
    cat.products["KIT"]["isBundle"] = True
    cat.products["SIB"] = {"id": "01tRSIB", "code": "SIB", "canRamp": True, "psm": "0jPA", "psmName": "Term Annual",
                           "modelType": "TermDefined", "termUnit": "Annual", "pbe": "01uSIB"}
    cat.components[("01tRKIT", "01tRSUB")] = cat.components[("01tRKIT", "01tRSIB")] = {
        "Id": "0dSPRC2", "ProductRelationshipTypeId": "0yoT", "DoesBundlePriceIncludeChild": False, "QuantityScaleMethod": "Constant"}
    for k, v in extra.items():
        setattr(cat, k, v)
    return cat


def m01():
    d = discovery([seg("S1", 1, 10, 100, 0), seg("S2", 2, 15, 110, 1), seg("S3", 3, 20, 120, 2)],
                  [{"Name": f"SUB-{i}", "SBQQ__OrderProduct__c": f"S{i}"} for i in (1, 2, 3)])
    d.original_orders[0]["EffectiveDate"] = "2025-01-01"
    return d


def test_m01_series_becomes_one_ramp_schedule_with_cpq_amounts():
    d = m01()
    assert validate(d) == []
    plan, blockers = build_plan(d, mdq_catalog())
    assert blockers == []
    recs = [ln["record"] for ln in plan.lines]
    assert len({r["RampIdentifier"] for r in recs}) == 1 and recs[0]["RampIdentifier"].startswith("RDI")
    assert len({r["SegmentIdentifier"] for r in recs}) == 3
    assert [(r["SegmentName"], r["IsPrimarySegment"], r["Quantity"], r["UnitPrice"], r["PricingTermCount"]) for r in recs] == [
        ("Year 1", True, 10, 100.0, 1), ("Year 2", False, 15, 110.0, 1), ("Year 3", False, 20, 120.0, 1)]
    assert [ln["expectedTotal"] for ln in plan.lines] == [Decimal("1000"), Decimal("1650"), Decimal("2400")]
    assert [r["Legacy_CPQ_Order_Item__c"] for r in recs] == ["S1", "S2", "S3"]
    again, _ = build_plan(m01(), mdq_catalog())                     # deterministic ids: a retry finds the same lines
    assert [ln["record"]["SegmentIdentifier"] for ln in again.lines] == [r["SegmentIdentifier"] for r in recs]
    t = expected_timelines(d, [])
    assert list(t) == ["S1"] and t["S1"]["periods"] == [["2025-01-01", "2025-12-31", 10], ["2026-01-01", "2026-12-31", 15],
                                                        ["2027-01-01", "2027-12-31", 20]]


def test_segment_rules_d142_and_amendment_block_d141():
    partial = discovery([seg("S1", 1, 4, 100, 0), seg("S2", 2, 4, 50, 1, months=6)])
    assert codes.MDQ_SEGMENT_NOT_SUPPORTED in [b[0] for b in validate(partial)]
    gap = discovery([seg("S1", 1, 4, 100, 0), seg("S3", 2, 4, 100, 2)])
    assert codes.MDQ_SEGMENT_NOT_SUPPORTED in [b[0] for b in validate(gap)]
    misnumbered = discovery([seg("S1", 1, 4, 100, 0), seg("S2", 3, 4, 100, 1)])
    assert codes.MDQ_SEGMENT_NOT_SUPPORTED in [b[0] for b in validate(misnumbered)]
    mixed = discovery([seg("S1", 1, 4, 100, 0), seg("S2", 2, 4, 100, 1, product="SUBM")])
    assert codes.MDQ_SEGMENT_NOT_SUPPORTED in [b[0] for b in validate(mixed)]
    amended = discovery([seg("S1", 1, 6, 100, 0), seg("S2", 2, 6, 100, 1)], amendments=[order("801O2", "a0zQ2", "170")])
    assert codes.MDQ_AMENDMENT_NOT_SUPPORTED in [b[0] for b in validate(amended)]


def test_ramp_not_enabled_blocks():
    cat = mdq_catalog()
    cat.products["SUB"]["canRamp"] = False
    plan, blockers = build_plan(m01(), cat)
    assert plan is None and blockers[0][0] == codes.RAMP_NOT_ENABLED


def test_two_series_get_two_ramp_identifiers():
    d = discovery([seg("A1", 1, 4, 100, 0, key="A"), seg("A2", 2, 6, 100, 1, key="A"),
                   seg("B1", 1, 7, 100, 0, key="B"), seg("B2", 2, 9, 100, 1, key="B")])
    plan, blockers = build_plan(d, mdq_catalog())
    assert blockers == []
    ramp = {ln["source"]: ln["record"]["RampIdentifier"] for ln in plan.lines}
    assert ramp["A1"] == ramp["A2"] != ramp["B1"] == ramp["B2"]
    assert set(expected_timelines(d, [])) == {"A1", "B1"}


def test_m05_ramped_bundle_repeats_parent_and_sibling_per_year_d105():
    # parent 24 months 100.01 total -> 50.00 / 50.01; sibling 24 months 120 -> 60 / 60; MDQ child 2 / 3
    parent = line("P", "KIT", 1, 100.01, 100.01, ServiceDate="2025-01-01", end="2026-12-31", sub="a1BP")
    kids = [seg("C1", 1, 2, 100, 0, key="M", parent=None, SBQQ__RequiredBy__c="P"),
            seg("C2", 2, 3, 100, 1, key="M", SBQQ__RequiredBy__c="P"),
            line("SIB1", "SIB", 1, 120, 120, ServiceDate="2025-01-01", end="2026-12-31", parent="P")]
    d = discovery([parent] + kids)
    assert [b[0] for b in validate(d)] == [codes.RAMPED_BUNDLE_NOT_SUPPORTED]     # gate G3 (D-143): blocked before writes
    plan, blockers = build_plan(d, mdq_catalog())                                # the per-year shape stays ready for B33
    assert blockers == []
    by = {ln["source"]: ln for ln in plan.lines}
    assert set(by) == {"P", "P#2", "C1", "C2", "SIB1", "SIB1#2"}
    assert (by["P"]["expectedTotal"], by["P#2"]["expectedTotal"]) == (Decimal("50.00"), Decimal("50.01"))
    assert (by["SIB1"]["expectedTotal"], by["SIB1#2"]["expectedTotal"]) == (Decimal("60.00"), Decimal("60.00"))
    assert by["P#2"]["key"] == f"ramp:{by['P#2']['record']['RampIdentifier']}:Year 2"
    assert "Legacy_CPQ_Order_Item__c" not in by["P#2"]["record"] and by["P"]["record"]["Legacy_CPQ_Order_Item__c"] == "P"
    assert by["P"]["record"]["RampIdentifier"] == by["P#2"]["record"]["RampIdentifier"] != by["C1"]["record"]["RampIdentifier"]
    rels = {(r["parent"], r["child"], r["root"]) for r in plan.relationships}
    assert rels == {("P", "C1", "P"), ("P#2", "C2", "P#2"), ("P", "SIB1", "P"), ("P#2", "SIB1#2", "P#2")}
    assert sum(ln["expectedTotal"] for ln in plan.lines) == Decimal("100.01") + 500 + 120


def test_collapse_merges_adjacent_equal_quantities():
    assert _collapse([("2025-01-01", "2025-12-31", 10), ("2026-01-01", "2026-12-31", 10), ("2027-01-01", "2027-12-31", 12)]) == [
        ("2025-01-01", "2026-12-31", 10), ("2027-01-01", "2027-12-31", 12)]
