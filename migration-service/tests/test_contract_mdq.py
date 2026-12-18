"""Phase 31 offline tests: MDQ series -> RCA ramp lines (D-140..D-142). Shapes mirror fixtures M01-M07."""
from decimal import Decimal

from app.contracts import codes
from app.contracts.lineage import build_events
from app.contracts.plan import RAMP_SEGMENT_FIELDS, build_amendment_plans, build_plan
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
    # Phase 42 (D-184): an amendment that adds a NEW MDQ series is still blocked
    new_series = discovery([seg("S1", 1, 6, 100, 0), seg("S2", 2, 6, 100, 1),
                            seg("N1", 1, 2, 100, 1, key="K2", order_id="801O2", SBQQ__ContractAction__c="New")],
                           amendments=[order("801O2", "a0zQ2", "170")])
    assert codes.MDQ_AMENDMENT_NOT_SUPPORTED in [b[0] for b in validate(new_series)]


def tc11():
    """TC-11 / spike P42: ramp 10 (2026) / 15 (2027), then from 2026-07-01 +2 on both segments (CPQ 100 + 200)."""
    return discovery([seg("S1", 1, 10, 100, 1), seg("S2", 2, 15, 100, 2),
                      line("A1", "SUB", 2, 50, 100, order_id="801O2", ServiceDate="2026-07-01", end="2026-12-31",
                           SBQQ__SegmentIndex__c=1, SBQQ__SegmentKey__c="K1", SBQQ__RevisedOrderProduct__c="S1",
                           SBQQ__ContractAction__c="Quantity Increase"),
                      line("A2", "SUB", 2, 100, 200, order_id="801O2", ServiceDate="2027-01-01", end="2027-12-31",
                           SBQQ__SegmentIndex__c=2, SBQQ__SegmentKey__c="K1", SBQQ__RevisedOrderProduct__c="S2",
                           SBQQ__ContractAction__c="Quantity Increase")],
                     amendments=[order("801O2", "a0zQ2", "380", EffectiveDate="2026-07-01")])


def test_tc11_ramp_amendment_amends_each_segment_with_its_ramp_fields_d184():
    d = tc11()
    assert validate(d) == []
    cat = mdq_catalog()
    initial, blockers = build_plan(d, cat)
    assert blockers == []
    events, lineage_blockers, _ = build_events(d)
    assert lineage_blockers == []
    plans, blockers = build_amendment_plans(d, events, cat, initial, pin_cpq_total=True)
    assert blockers == []
    seg_fields = {ln["source"]: {k: ln["record"][k] for k in RAMP_SEGMENT_FIELDS} for ln in initial.lines}
    (ap,) = plans
    assert [(ln["kind"], ln["root"]) for ln in ap.lines] == [("amend", "S1"), ("amend", "S2")]
    for ln, (start, end, start_qty, total) in zip(ap.lines, [("2026-07-01", "2026-12-31", 10, 100), ("2027-01-01", "2027-12-31", 15, 200)]):
        r = ln["record"]
        assert {k: r[k] for k in RAMP_SEGMENT_FIELDS} == seg_fields[ln["root"]]
        assert (r["ServiceDate"], r["EndDate"], r["Quantity"], r["StartQuantity"], r["UnitPrice"]) == (start, end, 2, start_qty, 100.0)
        assert r["CPQ_Net_Total__c"] == total and ln["expectedTotal"] == Decimal(total)
    assert expected_timelines(d, events)["S1"]["periods"] == [
        ["2026-01-01", "2026-06-30", 10], ["2026-07-01", "2026-12-31", 12], ["2027-01-01", "2027-12-31", 17]]


def test_ramp_segment_cancellation_and_non_quantity_actions_stay_blocked_d184():
    d = tc11()
    for ln in d.lines:
        if ln["Id"] in ("A1", "A2"):
            ln["Quantity"] = -10 if ln["Id"] == "A1" else -15
            ln["SBQQ__ContractAction__c"] = "Quantity Decrease"
    events, _, _ = build_events(d)
    cat = mdq_catalog()
    initial, _ = build_plan(d, cat)
    _, blockers = build_amendment_plans(d, events, cat, initial)
    assert codes.MDQ_AMENDMENT_NOT_SUPPORTED in [b[0] for b in blockers]
    upgrade = tc11()
    upgrade.lines[2]["SBQQ__ContractAction__c"] = "Upgrade"
    assert codes.MDQ_AMENDMENT_NOT_SUPPORTED in [b[0] for b in validate(upgrade)]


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


def m05(amendments=()):
    """TC-10 / M05 shape: parent 24 months (100), MDQ child 2 / 3, flat sibling 24 months (120)."""
    parent = line("P", "KIT", 1, 100, 100, ServiceDate="2025-01-01", end="2026-12-31", sub="a1BP")
    kids = [seg("C1", 1, 2, 100, 0, key="M", parent=None, SBQQ__RequiredBy__c="P"),
            seg("C2", 2, 3, 100, 1, key="M", SBQQ__RequiredBy__c="P"),
            line("SIB1", "SIB", 1, 120, 120, ServiceDate="2025-01-01", end="2026-12-31", parent="P")]
    return discovery([parent] + kids, amendments=amendments)


def test_m05_ramped_bundle_is_flattened_d185():
    d = m05()
    assert validate(d) == []
    cat = mdq_catalog()
    cat.products["KIT"].update(psmName="Term Annual", modelType="TermDefined", termUnit="Annual")   # as MIG20-RCA-PARENT
    plan, blockers = build_plan(d, cat)
    assert blockers == []
    by = {ln["source"]: ln for ln in plan.lines}
    assert set(by) == {"P", "C1", "C2", "SIB1"}
    assert plan.relationships == [] and all(ln["parent"] is None for ln in plan.lines)
    assert {ln["source"] for ln in plan.lines if ln.get("flattenedFrom") == "P"} == {"P", "C1", "C2", "SIB1"}
    assert [(by[s]["record"]["SegmentName"], by[s]["record"]["Quantity"]) for s in ("C1", "C2")] == [("Year 1", 2), ("Year 2", 3)]
    assert "RampIdentifier" not in by["P"]["record"] and "RampIdentifier" not in by["SIB1"]["record"]
    assert (by["P"]["record"]["UnitPrice"], by["P"]["record"]["PricingTermCount"]) == (50.0, 2)
    assert sum(ln["expectedTotal"] for ln in plan.lines) == Decimal("720")
    assert set(expected_timelines(d, [])) == {"P", "C1", "SIB1"}


def test_ramped_bundle_with_amendments_stays_blocked_d185():
    d = m05(amendments=[order("801O2", "a0zQ2", "170")])
    assert codes.RAMPED_BUNDLE_NOT_SUPPORTED in [b[0] for b in validate(d)]


def test_collapse_merges_adjacent_equal_quantities():
    assert _collapse([("2025-01-01", "2025-12-31", 10), ("2026-01-01", "2026-12-31", 10), ("2027-01-01", "2027-12-31", 12)]) == [
        ("2025-01-01", "2026-12-31", 10), ("2027-01-01", "2027-12-31", 12)]
