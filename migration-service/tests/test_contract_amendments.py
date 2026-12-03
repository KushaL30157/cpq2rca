"""Phase 30 offline tests: amendment lineage, amendment plans, timelines and the amount tolerance (D-135/D-136/D-137).
Shapes mirror the Phase 23 fixtures (K07/K08/K09/K10/K13/K14, #00000100) and the Phase 30a gates."""
from decimal import Decimal

import pytest

from app.contracts import codes, load
from app.contracts.lineage import build_events
from app.contracts.plan import build_amendment_plans, build_plan, per_term_price
from app.contracts.reconcile import expected_timelines
from tests.test_contracts import catalog, discovery, line, order


def amend_line(lid, product, qty, unit, total, revises=None, action="Quantity Increase", start="2026-07-01", order_id="801O2", **kw):
    return line(lid, product, qty, unit, total, order_id=order_id, SBQQ__RevisedOrderProduct__c=revises, SBQQ__ContractAction__c=action,
                ServiceDate=start, **kw)


def amendment(oid="801O2", eff="2026-07-01", number="139"):
    return order(oid, "a0zQ" + oid[-1], number, EffectiveDate=eff)


def plans_for(d):
    cat = catalog()
    initial, blockers = build_plan(d, cat)
    assert blockers == []
    events, lineage_blockers, _ = build_events(d)
    assert lineage_blockers == []
    plans, blockers = build_amendment_plans(d, events, cat, initial)
    assert blockers == []
    return events, plans


def test_k07_quantity_increase_amends_the_migrated_entitlement():
    d = discovery([line("I1", "SUB", 10, 100, 1000), amend_line("A1", "SUB", 5, 50, 250, revises="I1")],
                  amendments=[amendment()])
    events, plans = plans_for(d)
    (ln,) = plans[0].lines
    assert ln["kind"] == "amend" and ln["root"] == "I1"
    assert ln["record"] | {} == {"Product2Id": "01tRSUB", "PricebookEntryId": "01uSUB", "ServiceDate": "2026-07-01",
                                 "Legacy_CPQ_Order_Item__c": "A1", "Quantity": 5, "StartQuantity": 10, "UnitPrice": 100.0,
                                 "EndDate": "2026-12-31", "BillingFrequency2": "Annual", "PeriodBoundary": "Anniversary"}
    assert ln["expectedTotal"] == Decimal("250")
    assert plans[0].order["Legacy_CPQ_Order__c"] == "801O2" and plans[0].order["EffectiveDate"] == "2026-07-01"
    assert expected_timelines(d, events)["I1"]["periods"] == [["2026-01-01", "2026-06-30", 10], ["2026-07-01", "2026-12-31", 15]]


def test_k08_decrease_and_k10_cancel():
    d = discovery([line("I1", "SUB", 10, 100, 1000), amend_line("A1", "SUB", -3, 50, -150, revises="I1", action="Quantity Decrease")],
                  amendments=[amendment()])
    events, plans = plans_for(d)
    assert plans[0].lines[0]["kind"] == "amend" and plans[0].lines[0]["record"]["Quantity"] == -3
    assert expected_timelines(d, events)["I1"]["periods"][-1] == ["2026-07-01", "2026-12-31", 7]
    d = discovery([line("I1", "SUB", 5, 100, 500), amend_line("A1", "SUB", -5, 33.33, -166.65, revises="I1", action="Cancel",
                                                              start="2026-09-01")],
                  amendments=[amendment(eff="2026-09-01")])
    events, plans = plans_for(d)
    ln = plans[0].lines[0]
    assert (ln["kind"], ln["record"]["Quantity"], ln["record"]["StartQuantity"], ln["record"]["UnitPrice"]) == ("cancel", -5, 5, 100.0)
    assert expected_timelines(d, events)["I1"]["periods"] == [["2026-01-01", "2026-08-31", 5]]


def test_k09_net_new_recurring_and_one_time_products():
    d = discovery([line("I1", "SUB", 5, 100, 500),
                   amend_line("A1", "SUBM", 2, 50, 100, action="New"),
                   amend_line("A2", "ONE", 1, 500, 500, action="New", sub=None, contract_id=None)],
                  amendments=[amendment()])
    events, plans = plans_for(d)
    rec, one = plans[0].lines
    assert rec["kind"] == "add"
    assert rec["record"]["UnitPrice"] == float(per_term_price(50, "2026-07-01", "2026-12-31", "Months"))
    assert "StartQuantity" not in rec["record"] and rec["record"]["EndDate"] == "2026-12-31"
    assert one["kind"] == "add" and one["record"]["UnitPrice"] == 500 and "EndDate" not in one["record"]
    t = expected_timelines(d, events)
    assert t["A1"]["periods"] == [["2026-07-01", "2026-12-31", 2]] and t["A2"]["one_time"]


def test_k14_two_amendments_in_sequence_then_cancel():
    d = discovery([line("I1", "SUB", 10, 100, 1000),
                   amend_line("A1", "SUB", 5, 75, 375, revises="I1", start="2026-04-01", order_id="801O2"),
                   amend_line("A2", "SUB", -15, 25, -375, revises="A1", action="Cancel", start="2026-10-01", order_id="801O3")],
                  amendments=[amendment("801O2", "2026-04-01"), amendment("801O3", "2026-10-01", "150")])
    events, plans = plans_for(d)
    assert [p.lines[0]["kind"] for p in plans] == ["amend", "cancel"]
    assert plans[1].lines[0]["root"] == "I1"                       # A2 revises A1 -> root resolves to I1
    assert plans[1].lines[0]["record"]["StartQuantity"] == 15 and plans[1].lines[0]["record"]["Quantity"] == -15
    assert expected_timelines(d, events)["I1"]["periods"] == [["2026-01-01", "2026-03-31", 10], ["2026-04-01", "2026-09-30", 15]]


def test_00000100_same_day_amendment_merges_into_one_period_d137():
    d = discovery([line("I1", "SUB", 1, 100, 100, ServiceDate="2026-12-01", EndDate="2027-11-30"),
                   amend_line("A1", "SUB", 4, 100, 400, revises="I1", start="2026-12-01", EndDate="2027-11-30")],
                  amendments=[amendment(eff="2026-12-01")])
    events, _ = build_events(d)[0], None
    assert expected_timelines(d, events)["I1"]["periods"] == [["2026-12-01", "2027-11-30", 5]]


def test_k13_new_bundle_component_gets_no_change_parent_and_relationship():
    # The new device's order line has no RequiredBy: the parent comes from the quote line path (Phase 30a finding)
    qline = {"SBQQ__SegmentIndex__c": None,
             "SBQQ__RequiredBy__r": {"SBQQ__UpgradedSubscription__r": {"SBQQ__OrderProduct__c": "P"}}}
    d = discovery([line("P", "KIT", 1, 500, 500, end=None, sub=None),
                   amend_line("A1", "ONE", 1, 300, 300, action="New", sub=None, contract_id=None, SBQQ__QuoteLine__r=qline)],
                  amendments=[amendment()])
    events, plans = plans_for(d)
    kinds = [ln["kind"] for ln in plans[0].lines]
    assert kinds == ["nochange", "add"]
    parent = plans[0].lines[0]
    assert parent["record"]["Quantity"] == 0 and parent["record"]["StartQuantity"] == 1 and parent["root"] == "P"
    assert plans[0].relationships[0]["parent"] == "nochange:P" and plans[0].relationships[0]["child"] == "A1"


def test_lineage_blockers():
    base = [line("I1", "SUB", 10, 100, 1000)]
    swap = discovery(base + [amend_line("A1", "SUB", 1, 50, 50, revises="I1", action="Swap")], amendments=[amendment()])
    assert build_events(swap)[1][0][0] == codes.UNSUPPORTED_CONTRACT_ACTION
    outside = discovery(base + [amend_line("A1", "SUB", 1, 50, 50, revises="IX")], amendments=[amendment()])
    assert build_events(outside)[1][0][0] == codes.LINEAGE_CONFLICT
    one_time = discovery([line("I1", "ONE", 1, 500, 500, end=None, sub=None), amend_line("A1", "ONE", 1, 500, 500, revises="I1")],
                         amendments=[amendment()])
    assert build_events(one_time)[1][0][0] == codes.AMENDMENT_ON_ONE_TIME
    draft = discovery(base, amendments=[amendment()])
    draft.amendment_orders[0]["Status"] = "Draft"
    assert build_events(draft)[2] == ["139"] and build_events(draft)[0] == []


@pytest.mark.parametrize("unit,start,end,term,expected", [(50, "2026-07-01", "2026-12-31", "Annual", "100.00"),
                                                         (33.33, "2026-09-01", "2026-12-31", "Annual", "99.99"),
                                                         (50, "2026-07-01", "2026-12-31", "Months", "8.33"),
                                                         (50, "2026-07-15", "2026-12-31", "Annual", None)])
def test_per_term_price(unit, start, end, term, expected):
    got = per_term_price(unit, start, end, term)
    assert (str(got) if got is not None else None) == expected


def test_tolerance_records_variance_and_blocks_beyond_d135(monkeypatch):
    d = discovery([line("I1", "SUB", 10, 100, 1000), amend_line("A1", "SUB", 5, 50, 250, revises="I1")], amendments=[amendment()])
    _, plans = plans_for(d)
    rca = {"OI1": 252.05}
    monkeypatch.setattr(load, "query_in", lambda sf, tpl, ids: [{"Id": i, "TotalLineAmount": rca[i]} for i in ids])
    variances = load._check_tolerance(None, plans[0], {"A1": "OI1"}, 1.0)
    assert variances == [{"code": "P-RCA-SUB", "kind": "amend", "cpq": "250.00", "rca": "252.05", "diff": "2.05"}]
    with pytest.raises(load.LoadError) as e:
        load._check_tolerance(None, plans[0], {"A1": "OI1"}, 0.5)
    assert e.value.code == codes.PRICE_MISMATCH
