"""Phase 33 offline tests: replayed amendment lines pinned to the CPQ net total (CONTRACT_PIN_CPQ_TOTAL).
Off must be exactly the Phase 30 behaviour; on adds CPQ_Net_Total__c to amend / cancel / add lines only."""
import importlib.util
import re
from pathlib import Path

import pytest

from app.contracts import codes, load
from app.contracts.lineage import build_events
from app.contracts.plan import build_amendment_plans, build_plan, day_based_per_term_price, pin_fields
from tests.test_contract_amendments import amend_line, amendment
from tests.test_contracts import catalog, discovery, line

REPO = Path(__file__).resolve().parents[2]


def plans(d, pin):
    cat = catalog()
    initial, blockers = build_plan(d, cat)
    assert blockers == []
    events, lineage_blockers, _ = build_events(d)
    assert lineage_blockers == []
    return initial, *build_amendment_plans(d, events, cat, initial, pin_cpq_total=pin)


def k14_with_new_products():
    return discovery([line("I1", "SUB", 10, 100, 1000),
                      amend_line("A1", "SUB", 5, 75, 375, revises="I1", start="2026-04-01", order_id="801O2"),
                      amend_line("N1", "SUBM", 2, 50, 100, action="New", start="2026-04-01", order_id="801O2"),
                      amend_line("N2", "ONE", 1, 500, 500, action="New", start="2026-04-01", order_id="801O2", sub=None, contract_id=None),
                      amend_line("A2", "SUB", -15, 25, -375, revises="A1", action="Cancel", start="2026-10-01", order_id="801O3")],
                     amendments=[amendment("801O2", "2026-04-01"), amendment("801O3", "2026-10-01", "150")])


def test_switch_off_is_the_phase30_plan():
    d = k14_with_new_products()
    _, off, blockers = plans(d, False)
    assert blockers == []
    assert all("CPQ_Net_Total__c" not in ln["record"] for p in off for ln in p.lines)
    cat = catalog()
    default, _ = build_amendment_plans(d, build_events(d)[0], cat, build_plan(d, cat)[0])    # no switch passed at all
    assert [p.snapshot() for p in off] == [p.snapshot() for p in default]


def test_switch_on_pins_every_amend_cancel_add_line_to_the_cpq_total():
    d = k14_with_new_products()
    initial, on, blockers = plans(d, True)
    assert blockers == []
    got = {ln["source"]: (ln["kind"], ln["record"].get("CPQ_Net_Total__c")) for p in on for ln in p.lines}
    assert got == {"A1": ("amend", 375.0), "N1": ("add", 100.0), "N2": ("add", 500.0), "A2": ("cancel", -375.0)}
    assert all("CPQ_Net_Total__c" not in ln["record"] for ln in initial.lines)        # initial sale untouched
    _, off, _ = plans(d, False)
    for p_on, p_off in zip(on, off):                                                    # nothing else changes
        for a, b in zip(p_on.lines, p_off.lines):
            assert {k: v for k, v in a["record"].items() if k not in load.PIN_FIELDS} == b["record"]


def test_bundle_no_change_parent_never_carries_the_value():
    qline = {"SBQQ__SegmentIndex__c": None, "SBQQ__RequiredBy__r": {"SBQQ__UpgradedSubscription__r": {"SBQQ__OrderProduct__c": "P"}}}
    d = discovery([line("P", "KIT", 1, 500, 500, end=None, sub=None),
                   amend_line("A1", "ONE", 1, 300, 300, action="New", sub=None, contract_id=None, SBQQ__QuoteLine__r=qline)],
                  amendments=[amendment()])
    _, on, _ = plans(d, True)
    parent, child = on[0].lines
    assert parent["kind"] == "nochange" and "CPQ_Net_Total__c" not in parent["record"]
    assert child["record"]["CPQ_Net_Total__c"] == 300.0


def test_mid_month_net_new_is_blocked_off_and_allowed_on():
    d = discovery([line("I1", "SUB", 5, 100, 500), amend_line("N1", "SUB", 2, 45.75, 91.5, action="New", start="2026-07-15")],
                  amendments=[amendment(eff="2026-07-15")])
    cat = catalog()
    initial, _ = build_plan(d, cat)
    events = build_events(d)[0]
    _, blockers = build_amendment_plans(d, events, cat, initial)
    assert blockers[0][0] == codes.PARTIAL_TERM_NOT_SUPPORTED
    on, blockers = build_amendment_plans(d, events, cat, initial, pin_cpq_total=True)
    assert blockers == []
    rec = on[0].lines[0]["record"]
    assert rec["CPQ_Net_Total__c"] == 91.5 and rec["UnitPrice"] == float(day_based_per_term_price(91.5, 2, "2026-07-15", "2026-12-31", "Annual"))


@pytest.mark.parametrize("total,qty,start,end,term,expected", [
    (250, 5, "2026-07-01", "2026-12-31", "Annual", "99.18"),    # 250 / 5 * 365 / 184
    (91.5, 2, "2026-07-15", "2026-12-31", "Annual", "98.23"),
    (100, 2, "2026-07-01", "2026-12-31", "Months", "8.27"),
    (100, 2, "2026-07-01", None, "Annual", None)])
def test_day_based_per_term_price(total, qty, start, end, term, expected):
    got = day_based_per_term_price(total, qty, start, end, term)
    assert (str(got) if got is not None else None) == expected


def test_exact_check_when_pinned(monkeypatch):
    d = discovery([line("I1", "SUB", 10, 100, 1000), amend_line("A1", "SUB", 5, 50, 250, revises="I1")], amendments=[amendment()])
    _, on, _ = plans(d, True)
    rca = {}
    monkeypatch.setattr(load, "query_in", lambda sf, tpl, ids: [{"Id": i, "TotalLineAmount": rca[i]} for i in ids])
    rca["OI1"] = 250.0
    assert load._check_tolerance(None, on[0], {"A1": "OI1"}, 1.0, exact=True) == []
    rca["OI1"] = 250.01                                             # one cent of rounding is accepted, and recorded
    assert load._check_tolerance(None, on[0], {"A1": "OI1"}, 1.0, exact=True)[0]["diff"] == "0.01"
    rca["OI1"] = 252.05                                             # within 1 %, but the procedure didn't pin it: block
    with pytest.raises(load.LoadError) as e:
        load._check_tolerance(None, on[0], {"A1": "OI1"}, 1.0, exact=True)
    assert e.value.code == codes.PRICE_MISMATCH and "pinned" in str(e.value)
    assert load._check_tolerance(None, on[0], {"A1": "OI1"}, 1.0)[0]["diff"] == "2.05"   # switch off: Phase 30 rule


def test_resume_patches_a_line_without_the_value(monkeypatch):
    d = discovery([line("I1", "SUB", 10, 100, 1000), amend_line("A1", "SUB", 5, 50, 250, revises="I1")], amendments=[amendment()])
    _, on, _ = plans(d, True)
    stored, patches = {"OI1": (None, None)}, []
    monkeypatch.setattr(load, "query_in", lambda sf, tpl, ids: [{"Id": i, **dict(zip(load.PIN_FIELDS, stored[i]))} for i in ids])
    monkeypatch.setattr(load, "_patch", lambda sf, obj, rid, body, code: patches.append((obj, rid, body)))
    assert load._ensure_pinned_totals(None, on[0], {"A1": "OI1"}) is True
    assert patches == [("OrderItem", "OI1", {"CPQ_Net_Total__c": 250.0, "CPQ_Net_Total_Per_Unit__c": 50.0})]
    stored["OI1"], patches[:] = (250.0, None), []          # a Draft order left by the per-line pin (K19): per-unit added
    assert load._ensure_pinned_totals(None, on[0], {"A1": "OI1"}) is True
    assert patches == [("OrderItem", "OI1", {"CPQ_Net_Total_Per_Unit__c": 50.0})]
    stored["OI1"], patches[:] = (250.0, 50.0), []
    assert load._ensure_pinned_totals(None, on[0], {"A1": "OI1"}) is False and patches == []
    _, off, _ = plans(d, False)
    assert load._ensure_pinned_totals(None, off[0], {"A1": "OI1"}) is False


def test_per_unit_value_lets_a_split_cancel_add_up_to_cpq():
    """D-148 (K19): cancel of 15 (10 from the sale + 5 from amendment 1) for 3 months, CPQ -375. RCA prices it as two
    details (-10, -5); V3 sets each to per-unit x its quantity: -250 and -125, the line -375."""
    pin = pin_fields(-375, -15)
    assert pin == {"CPQ_Net_Total__c": -375.0, "CPQ_Net_Total_Per_Unit__c": 25.0}
    assert [pin["CPQ_Net_Total_Per_Unit__c"] * q for q in (-10, -5)] == [-250.0, -125.0]
    third = pin_fields(100, 3)["CPQ_Net_Total_Per_Unit__c"]                        # 33.3333333333 (10 places)
    assert round(third * 3, 2) == 100.0
    assert pin_fields(500, 0) == {"CPQ_Net_Total__c": 500.0}                        # no quantity: no per-unit value


# ---------- the org pricing metadata (scripts/phase33/build_pricing_metadata.py) ----------

def _builder():
    spec = importlib.util.spec_from_file_location("bpm", REPO / "scripts/phase33/build_pricing_metadata.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def built():
    b = _builder()
    esd = (b.BACKUP / b.ESD).read_text(encoding="utf-8")
    return b, esd, b.build_procedure(esd)


def test_v1_ships_unchanged_and_v2_is_v1_plus_the_guarded_group(built):
    b, esd, deploy = built
    v1_old = re.search(r"<versions>.*?</versions>", esd, re.S).group(0)
    v1_new, v2 = re.findall(r"<versions>.*?</versions>", deploy, re.S)
    assert v1_new == v1_old and "<status>Active</status>" in v1_new          # the live version is not touched
    assert "<status>Inactive</status>" in v2 and "<fullName>RLM_DefaultPricingProcedure_V2</fullName>" in v2
    group = re.findall(r"<steps>(?:(?!</steps>).)*?<parentStep>ApplymigratedCPQnettotal</parentStep>.*?</steps>", v2, re.S)
    assert len(group) == 2
    assert "<operator>IsNotNull</operator>" in group[0] and "<sourceFieldName>CPQNetTotal__c</sourceFieldName>" in group[0]
    assert "<value>TotalLineAmount</value>" in group[1] and "<value>ItemNetTotalPrice</value>" in group[1]
    assert v2.count("<steps>") == v1_old.count("<steps>") + 3


def test_existing_steps_keep_their_order_in_v2(built):
    _, esd, deploy = built
    def top_level(v):
        out = []
        for s in re.findall(r"<steps>.*?</steps>", v, re.S):
            if "<parentStep>" not in s:
                out.append((int(re.search(r"<sequenceNumber>(\d+)</sequenceNumber>", s).group(1)),
                            re.search(r"\n            <name>([^<]+)</name>", s).group(1)))
        return [n for _, n in sorted(out)]
    v1 = top_level(re.search(r"<versions>.*?</versions>", esd, re.S).group(0))
    v2 = top_level(re.findall(r"<versions>.*?</versions>", deploy, re.S)[1])
    assert [n for n in v2 if n != "ApplymigratedCPQnettotal"] == v1
    assert v2.index("ApplymigratedCPQnettotal") == v2.index("AssignTotalLineAmounttoItemSubtotalandItemNetTotalPricetoItemTotalPrice") - 1


@pytest.fixture(scope="module")
def built_v3():
    b = _builder()
    esd = (b.BACKUP_V2 / b.ESD).read_text(encoding="utf-8")
    return b, esd, b.build_v3(esd)


def test_v3_keeps_v1_and_active_v2_and_adds_the_per_unit_group(built_v3):
    b, esd, deploy = built_v3
    old = re.findall(r"<versions>.*?</versions>", esd, re.S)
    new = re.findall(r"<versions>.*?</versions>", deploy, re.S)
    assert new[:2] == old and "<status>Active</status>" in old[1]             # V1 and the live V2 are not touched
    v3 = new[2]
    assert "<fullName>RLM_DefaultPricingProcedure_V3</fullName>" in v3 and "<status>Inactive</status>" in v3
    assert "<versionNumber>3</versionNumber>" in v3 and "CPQNetTotal__c" not in v3
    group = re.findall(r"<steps>(?:(?!</steps>).)*?<parentStep>ApplymigratedCPQnettotalperunit</parentStep>.*?</steps>", v3, re.S)
    assert len(group) == 3
    assert "<sourceFieldName>CPQNetTotalPerUnit__c</sourceFieldName>" in group[0]
    assert "<value>CPQNetTotalPerUnit__c * LineItemQuantity</value>" in group[1] and "<value>ItemNetTotalPrice</value>" in group[1]
    assert "<value>TotalLineAmount</value>" in group[2]
    v1_steps = [n for n in _top_level(old[0])]
    v3_steps = _top_level(v3)
    assert [n for n in v3_steps if n != "ApplymigratedCPQnettotalperunit"] == v1_steps
    assert v3_steps.index("ApplymigratedCPQnettotalperunit") == v3_steps.index(
        "AssignTotalLineAmounttoItemSubtotalandItemNetTotalPricetoItemTotalPrice") - 1


def _top_level(v):
    out = []
    for s in re.findall(r"<steps>.*?</steps>", v, re.S):
        if "<parentStep>" not in s:
            out.append((int(re.search(r"<sequenceNumber>(\d+)</sequenceNumber>", s).group(1)),
                        re.search(r"\n            <name>([^<]+)</name>", s).group(1)))
    return [n for _, n in sorted(out)]
