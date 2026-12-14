"""Phase 39 offline tests: migrating a CPQ contract in place (CONTRACT_REUSE_SOURCE, D-158) and the links back to the CPQ
history on every RCA order (D-159). The org behaviour these rely on was proven live in the 39b spike (TC-02)."""
import pytest

from app.contracts import codes
from app.contracts import load as L
from app.contracts.plan import build_amendment_plans, build_plan
from app.contracts.lineage import build_events
from app.contracts.validate import validate
from app.migration import amendment_quote as aq
from tests.test_contract_amendments import amend_line, amendment
from tests.test_contracts import C, catalog, contract, discovery, line


class FakeOrg:
    """Answers the SOQL the loader sends for the contract target; records every create and patch."""

    def __init__(self, separate=None, source=None, rca_orders=()):
        self.separate, self.rca_orders = separate, list(rca_orders)
        self.source = source or {"Id": C, "Status": "Draft", "RCA_Managed__c": False}
        self.created: list[tuple[str, dict]] = []
        self.patched: list[tuple[str, str, dict]] = []
        self.usage: list[str] = []
        self.queries: list[str] = []

    def find_one(self, sf, obj, fields, key_field, key):
        if obj == "Contract":
            return self.separate
        return None

    def query(self, sf, soql):
        self.queries.append(soql)
        if soql.startswith("SELECT Id, Status, RCA_Managed__c FROM Contract"):
            return [self.source]
        if "FROM Order WHERE ContractId" in soql:
            return self.rca_orders
        if "FROM OrderAction" in soql:
            return []
        raise AssertionError(f"unexpected query {soql}")

    def create(self, sf, obj, record):
        self.created.append((obj, record))
        return {"Contract": "800NEW", "Order": "801NEW", "OrderAction": "0YaNEW"}[obj]

    def patch(self, sf, obj, rid, fields, code):
        self.patched.append((obj, rid, fields))


@pytest.fixture
def org(monkeypatch):
    def make(**kw):
        fake = FakeOrg(**kw)
        monkeypatch.setattr(L, "_find_one", fake.find_one)
        monkeypatch.setattr(L.rest, "query", fake.query)
        monkeypatch.setattr(L, "_create", fake.create)
        monkeypatch.setattr(L, "_patch", fake.patch)
        monkeypatch.setattr(L, "_ensure_usage", lambda sf, rid: fake.usage.append(rid))
        monkeypatch.setattr(L, "_ensure_lines", lambda sf, plan, oid, aid: {"I1": "802I1"})
        monkeypatch.setattr(L, "_ensure_relationships", lambda sf, plan, items: None)
        monkeypatch.setattr(L, "_price", lambda sf, oid, timing: None)
        monkeypatch.setattr(L, "_check_prices", lambda sf, plan, items: None)
        monkeypatch.setattr(L, "_wait_for_assets", lambda sf, plan, items, timing: {"I1": "02iA1"})
        return fake
    return make


def plan():
    p, blockers = build_plan(discovery([line("I1", "SUB", 5, 100, 500)]), catalog(), job_id="a1NJOB")
    assert blockers == []
    return p


# ---------------------------------------------------------------- which contract the RCA orders go on

def test_switch_off_and_nothing_started_creates_a_new_contract(org):
    org()
    assert L.contract_target(None, C, reuse_setting=False) == (None, False)


def test_switch_on_reuses_the_cpq_contract(org):
    fake = org()
    assert L.contract_target(None, C, reuse_setting=True) == (fake.source, True)


def test_a_separate_rca_contract_wins_whatever_the_switch(org):
    org(separate={"Id": "800RCA", "Status": "Activated"})
    assert L.contract_target(None, C, reuse_setting=True) == ({"Id": "800RCA", "Status": "Activated"}, False)


@pytest.mark.parametrize("state", [{"source": {"Id": C, "Status": "Activated", "RCA_Managed__c": True}},
                                   {"rca_orders": [{"Id": "801RCA"}]}])
def test_a_retry_started_in_place_stays_in_place_with_the_switch_off(org, state):
    fake = org(**state)
    contract, reused = L.contract_target(None, C, reuse_setting=False)
    assert reused and contract["Id"] == C
    if "rca_orders" in state:   # RCA orders on the CPQ contract are told apart from its CPQ orders by the legacy key
        assert any("Legacy_CPQ_Order__c != null" in q for q in fake.queries)


# ---------------------------------------------------------------- load() in place

def test_load_in_place_creates_no_contract_and_puts_the_order_on_the_cpq_contract(org):
    fake = org()
    result = L.load(None, plan(), mark_source=False, reuse=True)
    assert [obj for obj, _ in fake.created] == ["Order", "OrderAction"]
    order = dict(fake.created)["Order"]
    assert order["ContractId"] == C
    assert fake.usage[0] == C                                           # RLM usage on the CPQ contract itself
    assert ("Contract", C, {"Status": "Activated"}) in fake.patched     # Draft CPQ contract activated in place (spike Q3)
    assert (result.contract_id, result.reused, result.assets) == (C, True, {"I1": "02iA1"})


def test_load_in_place_leaves_an_activated_cpq_contract_alone(org):
    fake = org(source={"Id": C, "Status": "Activated", "RCA_Managed__c": False})
    L.load(None, plan(), mark_source=False, reuse=True)
    assert not [p for p in fake.patched if p[0] == "Contract"]


def test_load_with_the_switch_off_still_creates_the_rca_contract(org):
    fake = org()
    result = L.load(None, plan(), mark_source=False, reuse=False)
    assert fake.created[0][0] == "Contract" and fake.created[0][1]["Legacy_CPQ_Contract__c"] == C
    assert dict(fake.created)["Order"]["ContractId"] == "800NEW"
    assert (result.contract_id, result.reused) == ("800NEW", False)


# ---------------------------------------------------------------- the marker

def test_mark_in_place_sets_rca_managed(org):
    fake = org()
    L.mark(None, C, C)
    assert fake.patched == [("Contract", C, {"RCA_Managed__c": True})]


def test_mark_with_a_separate_contract_sets_the_d117_marker(org):
    fake = org()
    L.mark(None, C, "800NEW")
    assert fake.patched == [("Contract", C, {"Migrated_To_RCA_Contract__c": "800NEW"})]


def test_a_contract_migrated_in_place_is_not_started_again():
    d = discovery([line("I1", "SUB", 5, 100, 500)], contract=contract(RCA_Managed__c=True))
    assert validate(d) == [(codes.ALREADY_MIGRATED, "The contract was migrated in place: it is managed in RCA (D-158)")]


# ---------------------------------------------------------------- links to the CPQ history (both modes)

def test_initial_and_amendment_orders_link_the_cpq_order_quote_and_sales_deal():
    d = discovery([line("I1", "SUB", 10, 100, 1000),
                   amend_line("A1", "SUB", 5, 75, 375, revises="I1", start="2026-04-01", order_id="801O2")],
                  amendments=[amendment("801O2", "2026-04-01")],
                  quotes=[{"Id": "a0zQ1", "SBQQ__Opportunity2__c": "006OPP1"},
                          {"Id": "a0zQ2", "SBQQ__Opportunity2__c": "006OPP2"}])
    cat = catalog()
    base, blockers = build_plan(d, cat, job_id="a1NJOB")
    assert blockers == []
    assert {k: base.order[k] for k in ("Migrated_From_CPQ_Order__c", "Migrated_From_CPQ_Quote__c", "OpportunityId")} == \
        {"Migrated_From_CPQ_Order__c": "801O1", "Migrated_From_CPQ_Quote__c": "a0zQ1", "OpportunityId": "006OPP1"}
    events, lineage_blockers, _ = build_events(d)
    plans, blockers = build_amendment_plans(d, events, cat, base, job_id="a1NJOB")
    assert blockers == lineage_blockers == []
    assert {k: plans[0].order[k] for k in ("Migrated_From_CPQ_Order__c", "Migrated_From_CPQ_Quote__c", "OpportunityId")} == \
        {"Migrated_From_CPQ_Order__c": "801O2", "Migrated_From_CPQ_Quote__c": "a0zQ2", "OpportunityId": "006OPP2"}


def test_no_sales_deal_is_written_when_the_cpq_quote_has_none():
    p = build_plan(discovery([line("I1", "SUB", 5, 100, 500)], quotes=[{"Id": "a0zQ1"}]), catalog(), job_id="a1NJOB")[0]
    assert "OpportunityId" not in p.order
    assert p.order["Migrated_From_CPQ_Order__c"] == "801O1"


# ---------------------------------------------------------------- Phase 34 amendment quotes on a contract migrated in place

def test_amendment_quote_finds_a_master_contract_migrated_in_place(monkeypatch):
    sent = []

    def query(sf, soql):
        sent.append(soql)
        return [{"Id": C}] if "FROM Contract" in soql else []

    monkeypatch.setattr(aq.rest, "query", query)
    out = aq.discover(None, {"SBQQ__MasterContract__c": C}, [])
    assert out.rca_contract == C
    assert "Legacy_CPQ_Contract__c IN" in sent[0] and "RCA_Managed__c = true" in sent[0]
