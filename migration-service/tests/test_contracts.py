"""Phase 26-28 offline tests: contract validation, plan and the endpoint. Discovery rows mirror real org shapes
(contract #00000100 and the Phase 23 fixtures)."""
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.api import main
from app.api.idempotency import IdempotencyStore
from app.contracts import codes
from app.contracts.discover import Discovery
from app.contracts.plan import Catalog, _whole_months, build_plan
from app.contracts.validate import validate

C = "800dN00000WjcjRQAR"


def contract(**kw):
    row = {"Id": C, "ContractNumber": "00000100", "AccountId": "001A", "StartDate": "2026-01-01", "EndDate": "2026-12-31",
           "ContractTerm": 12, "Status": "Draft", "SBQQ__Quote__c": "a0zQ1", "SBQQ__Quote__r": {"SBQQ__Type__c": "Quote"},
           "Legacy_CPQ_Contract__c": None}
    row.update(kw)
    return row


def order(oid="801O1", quote="a0zQ1", number="102", st="Activated", **kw):
    return {"Id": oid, "OrderNumber": number, "Status": st, "Type": "New", "EffectiveDate": "2026-01-01", "Pricebook2Id": "01sPB",
            "CurrencyIsoCode": "USD", "SBQQ__Contracted__c": True, "SBQQ__Quote__c": quote, "BillingCity": "Pune",
            "ShippingCity": "Mumbai", "BillToContactId": None, **kw}


def line(lid, product, qty, unit, total, end="2026-12-31", contract_id=C, order_id="801O1", parent=None, sub="a1BS", **kw):
    return {"Id": lid, "OrderId": order_id, "Product2Id": product, "Product2": {"ProductCode": product}, "Quantity": qty,
            "UnitPrice": unit, "TotalPrice": total, "ServiceDate": "2026-01-01", "EndDate": end, "SBQQ__Contract__c": contract_id,
            "SBQQ__Subscription__c": sub, "SBQQ__RequiredBy__c": parent, "SBQQ__QuoteLine__r": {"SBQQ__SegmentIndex__c": None}, **kw}


def discovery(lines, subs=None, amendments=(), **kw):
    d = Discovery(C, contract=kw.pop("contract", contract()), original_orders=[order()], amendment_orders=list(amendments),
                  lines=lines, subscriptions=subs or [], primary_contact="003PC", quotes=kw.pop("quotes", []))
    return d


def catalog(**extra):
    cat = Catalog(products={
        "SUB": {"id": "01tRSUB", "code": "P-RCA-SUB", "psm": "0jPA", "psmName": "Term Annual", "modelType": "TermDefined",
                "termUnit": "Annual", "pbe": "01uSUB"},
        "SUBM": {"id": "01tRSUBM", "code": "MIG23-RCA-SUB-M", "psm": "0jPM", "psmName": "Term Monthly", "modelType": "TermDefined",
                 "termUnit": "Months", "pbe": "01uSUBM"},
        "ONE": {"id": "01tRONE", "code": "P-RCA-ONE", "psm": "0jPO", "psmName": "One-Time", "modelType": "OneTime",
                "termUnit": None, "pbe": "01uONE"},
        "KIT": {"id": "01tRKIT", "code": "KIT", "psm": "0jPO", "psmName": "One-Time", "modelType": "OneTime", "termUnit": None, "pbe": "01uKIT"},
    })
    cat.components[("01tRKIT", "01tRONE")] = {"Id": "0dSPRC", "ProductRelationshipTypeId": "0yoT", "DoesBundlePriceIncludeChild": True,
                                              "QuantityScaleMethod": "Proportional"}
    for k, v in extra.items():
        setattr(cat, k, v)
    return cat


def test_contract_00000100_is_no_longer_blocked_by_its_amendment():
    """Phase 30: committed amendments are replayed (lineage.py), not blocked."""
    lines = [line("I1", "SUB", 1, 100, 100), line("I2", "ONE", 1, 500, 500, end=None, contract_id=None, sub=None),
             line("I3", "SUB", 4, 100, 400, order_id="801O2", SBQQ__RevisedOrderProduct__c="I1",
                  SBQQ__ContractAction__c="Quantity Increase")]
    subs = [{"Name": "SUB-0", "SBQQ__OrderProduct__c": "I1"}, {"Name": "SUB-1", "SBQQ__OrderProduct__c": "I3"}]
    d = discovery(lines, subs, amendments=[order("801O2", "a0zQ2", "103")])
    assert validate(d) == []


def test_initial_sale_plan_keeps_cpq_amounts_and_includes_one_time_line_d118():
    d = discovery([line("I1", "SUB", 5, 100, 500), line("I2", "ONE", 1, 500, 500, end=None, contract_id=None, sub=None)],
                  [{"Name": "SUB-0", "SBQQ__OrderProduct__c": "I1"}])
    assert validate(d) == []
    plan, blockers = build_plan(d, catalog(), job_id="a1NJOB")
    assert blockers == []
    sub, one = plan.lines
    assert sub["record"] | {} == {"Product2Id": "01tRSUB", "PricebookEntryId": "01uSUB", "Quantity": 5, "ServiceDate": "2026-01-01",
                                  "Legacy_CPQ_Order_Item__c": "I1", "UnitPrice": 100.0, "EndDate": "2026-12-31", "PricingTermCount": 1,
                                  "BillingFrequency2": "Annual", "PeriodBoundary": "Anniversary"}
    assert one["record"]["UnitPrice"] == 500.0 and "EndDate" not in one["record"]
    assert [ln["expectedTotal"] for ln in plan.lines] == [Decimal("500"), Decimal("500")]
    assert plan.contract["Legacy_CPQ_Contract__c"] == C and plan.contract["Status"] == "Draft"
    assert plan.order["BillToContactId"] == "003PC"          # falls back to the quote primary contact (Phase 24)
    assert plan.order["Migration_Job__c"] == "a1NJOB" and plan.order["Legacy_CPQ_Order__c"] == "801O1"


def test_monthly_selling_model_spreads_the_cpq_term_price():
    d = discovery([line("I1", "SUBM", 5, 120, 600)], [{"Name": "S", "SBQQ__OrderProduct__c": "I1"}])
    plan, _ = build_plan(d, catalog())
    rec = plan.lines[0]["record"]
    assert (rec["UnitPrice"], rec["PricingTermCount"], rec["BillingFrequency2"]) == (10.0, 12, "Monthly")
    assert Decimal(str(rec["UnitPrice"])) * rec["Quantity"] * rec["PricingTermCount"] == plan.lines[0]["expectedTotal"]


def test_partial_term_is_blocked_not_repriced():
    d = discovery([line("I1", "SUB", 1, 50, 50, end="2026-06-30")], [{"Name": "S", "SBQQ__OrderProduct__c": "I1"}])
    plan, blockers = build_plan(d, catalog())
    assert plan is None and blockers[0][0] == codes.PARTIAL_TERM_NOT_SUPPORTED


def test_bundle_relationship_and_missing_component():
    d = discovery([line("P", "KIT", 2, 500, 1000, end=None, sub=None), line("C1", "ONE", 2, 0, 0, end=None, sub=None, parent="P")])
    plan, blockers = build_plan(d, catalog())
    assert blockers == []
    rel = plan.relationships[0]
    assert (rel["parent"], rel["child"], rel["root"]) == ("P", "C1", "P")
    assert rel["record"]["AssociatedOrderItemPricing"] == "IncludedInBundlePrice"
    plan, blockers = build_plan(d, catalog(components={}))
    assert plan is None and blockers[0][0] == codes.UNMAPPED_BUNDLE_COMPONENT


def test_unmapped_product_shared_order_renewal_origin_mdq_and_evergreen():
    d = discovery([line("I1", "NOPE", 1, 100, 100)], [{"Name": "S", "SBQQ__OrderProduct__c": "I1"}])
    assert build_plan(d, catalog())[1][0][0] == codes.UNMAPPED_PRODUCT
    shared = discovery([line("I1", "SUB", 2, 100, 200), line("I2", "SUB", 2, 50, 100, contract_id="800OTHER")],
                       [{"Name": "S", "SBQQ__OrderProduct__c": "I1"}])
    assert codes.SHARED_ORDER in [b[0] for b in validate(shared)]
    renewal = discovery([], contract=contract(SBQQ__Quote__r={"SBQQ__Type__c": "Renewal"}))
    assert validate(renewal)[0][0] == codes.RENEWAL_ORIGIN_NOT_SUPPORTED
    # Phase 31: MDQ is migrated now; a segment that isn't a whole year is blocked (D-142)
    mdq = discovery([line("I1", "SUB", 1, 50, 50, end="2026-06-30", SBQQ__SegmentIndex__c=1, SBQQ__SegmentKey__c="K")],
                    [{"Name": "S", "SBQQ__OrderProduct__c": "I1"}])
    assert codes.MDQ_SEGMENT_NOT_SUPPORTED in [b[0] for b in validate(mdq)]
    evergreen = discovery([line("I1", "SUB", 1, 100, 100, end=None)], [{"Name": "S", "SBQQ__OrderProduct__c": "I1"}])
    assert codes.EVERGREEN_NOT_SUPPORTED in [b[0] for b in validate(evergreen)]
    orphan = discovery([line("I1", "SUB", 1, 100, 100)], [{"Name": "SUB-X", "SBQQ__OrderProduct__c": "IX"}])
    assert codes.LINEAGE_CONFLICT in [b[0] for b in validate(orphan)]


def test_not_a_cpq_contract_and_missing_original_order():
    assert validate(discovery([], contract=contract(Legacy_CPQ_Contract__c="800X")))[0][0] == codes.NOT_A_CPQ_CONTRACT
    d = discovery([])
    d.original_orders = []
    assert validate(d)[0][0] == codes.DISCOVERY_INCOMPLETE
    assert validate(Discovery(C))[0][0] == codes.DISCOVERY_INCOMPLETE


@pytest.mark.parametrize("start,end,months", [("2026-01-01", "2026-12-31", 12), ("2026-07-01", "2026-12-31", 6),
                                              ("2026-01-15", "2026-02-14", 1), ("2026-01-01", "2026-12-30", None), ("2026-01-01", None, None)])
def test_whole_months(start, end, months):
    assert _whole_months(start, end) == months


# ---------- endpoint ----------

BODY = {"batchId": "a1MTEST000000000AA", "orgId": "00DdN000012SXAgUAO",
        "jobs": [{"jobId": "a1NTEST000000001AA", "cpqContractId": "800dN00000WjcjRQAR", "attempt": 1}]}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "_store", IdempotencyStore(tmp_path / "requests.db"))
    monkeypatch.setattr(main, "run_contract_batch", lambda request, request_id: None)
    return TestClient(main.app)


def headers(client):
    s = main.get_settings()
    r = client.post("/oauth/token", data={"grant_type": "client_credentials", "client_id": s.service_client_id,
                                          "client_secret": s.service_client_secret})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_endpoint_disabled_allowlist_and_idempotency(client, monkeypatch):
    s = main.get_settings()
    h = headers(client)
    monkeypatch.setattr(s, "contract_migration_enabled", False)
    assert client.post("/v1/contract-migrations", json=BODY, headers=h).status_code == 403
    monkeypatch.setattr(s, "contract_migration_enabled", True)
    monkeypatch.setattr(s, "contract_fixture_ids", {"800dN00000Wp4vBQAR"})
    assert client.post("/v1/contract-migrations", json=BODY, headers=h).status_code == 403
    monkeypatch.setattr(s, "contract_fixture_ids", set())
    first = client.post("/v1/contract-migrations", json=BODY, headers=h)
    assert first.status_code == 202 and first.json()["accepted"] == 1
    again = client.post("/v1/contract-migrations", json=BODY, headers=h)
    assert again.status_code == 409 and again.json()["requestId"] == first.json()["requestId"]
    assert client.post("/v1/contract-migrations", json={**BODY, "orgId": "00DOTHER00000000AA"}, headers=h).status_code == 403
    assert client.post("/v1/contract-migrations", json=BODY).status_code == 401


def test_lit_escapes_without_quotes():
    from app.contracts.soql import lit
    assert lit("800dN00000WjcjRQAR") == "800dN00000WjcjRQAR"
    assert lit("a'b") == "a\\'b"


def test_bill_to_falls_back_to_the_configured_default_or_blocks_d138():
    d = discovery([line("I1", "SUB", 5, 100, 500)], [{"Name": "S", "SBQQ__OrderProduct__c": "I1"}])
    d.primary_contact = None
    plan, blockers = build_plan(d, catalog())
    assert plan is None and blockers[0][0] == codes.MISSING_BILL_TO_CONTACT
    plan, blockers = build_plan(d, catalog(), default_bill_to="003DEFAULT")
    assert blockers == [] and plan.order["BillToContactId"] == "003DEFAULT"
