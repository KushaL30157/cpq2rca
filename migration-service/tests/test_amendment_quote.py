"""Phase 34: CPQ Draft amendment quote -> native RCA amendment quote, every line pinned to the CPQ net total. Offline."""
import json
from types import SimpleNamespace

from app.migration import amendment_quote as aq
from app.migration import codes, reconcile
from app.workers import tasks
from tests.quote_fixtures import CPQ_ONE, CPQ_SUB, PBE_ONE, PBE_SUB, RCA_ONE, STD_PB, catalog, quote

QID, MASTER, RCA_CONTRACT = "a0zAMEND00000001AA", "800CPQ0000000001AA", "800RCA0000000001AA"
SUB, ROOT, RCA_ITEM, ASSET = "a1BSUB000000001AAA", "802CPQROOT00001AAA", "802RCAITEM00001AAA", "02iASSET000001AAAA"


def rest_quote(net="250", **kw):
    return {"Id": QID, "Name": "Q-00731", "SBQQ__Type__c": "Amendment", "SBQQ__Ordered__c": False, "SBQQ__Uncalculated__c": False,
            "SBQQ__NetAmount__c": float(net), "SBQQ__MasterContract__c": MASTER, "SBQQ__StartDate__c": "2026-07-01",
            "SBQQ__EndDate__c": "2026-12-31", "CurrencyIsoCode": "USD", **kw}


def rest_line(lid, product, name, qty, prior, total, sub=None, start="2026-07-01", pricing="Fixed Price", net_price=None, **kw):
    return {"Id": lid, "SBQQ__Quote__c": QID, "SBQQ__Product__c": product, "SBQQ__Product__r": {"Name": name},
            "SBQQ__Quantity__c": qty, "SBQQ__PriorQuantity__c": prior, "SBQQ__EffectiveQuantity__c": qty - (prior or 0),
            "SBQQ__NetPrice__c": net_price, "SBQQ__NetTotal__c": total, "SBQQ__ProrateMultiplier__c": 0.5,
            "SBQQ__EffectiveStartDate__c": start, "SBQQ__EffectiveEndDate__c": "2026-12-31", "SBQQ__UpgradedSubscription__c": sub,
            "SBQQ__UpgradedAsset__c": None, "SBQQ__RequiredBy__c": None, "SBQQ__Bundle__c": False, "SBQQ__SegmentIndex__c": None,
            "SBQQ__SegmentKey__c": None, "SBQQ__SubscriptionPricing__c": pricing, **kw}


def lineage(qty=10.0, contract=RCA_CONTRACT):
    return aq.Lineage(rca_contract=contract, sub_root={SUB: ROOT},
                      rca_line={ROOT: {"Id": RCA_ITEM, "Product2Id": "01tRCASUB00000001A", "PricebookEntryId": PBE_SUB,
                                       "UnitPrice": 100.0, "BillingFrequency2": "Annual", "PeriodBoundary": "Anniversary",
                                       "Order": {"Pricebook2Id": STD_PB}}},
                      asset={ROOT: {"Id": ASSET, "CurrentQuantity": qty, "LifecycleEndDate": "2026-12-31T23:59:59.000+0000"}})


def extracted():
    return {**quote(QID, "Q-00731"), "SBQQ__Type__c": "Amendment"}


def build(q, lines, lin=None):
    return aq.build(q, lines, extracted(), lin or lineage(), catalog(), "a1NJOB000000001AAA")


def test_quantity_increase_becomes_pinned_amend_on_the_rca_asset():
    plan, errors = build(rest_quote(), [rest_line("L1", CPQ_SUB, "P-CPQ-SUB", 15, 10, 250.0, sub=SUB)])
    assert not errors
    assert plan.header["ContractId"] == RCA_CONTRACT and plan.header["IsMigrated__c"] is False
    assert plan.header["Legacy_Quote__c"] == QID and "Adjustment__c" not in plan.header
    (ln,) = plan.lines
    assert (ln["action"], ln["asset"]) == ("Amend", ASSET)
    r = ln["record"]
    assert r["Quantity"] == 5 and r["StartQuantity"] == 10 and r["CPQ_Net_Total__c"] == 250.0
    assert r["PricebookEntryId"] == PBE_SUB and r["UnitPrice"] == 100.0 and r["CPQ_Final_Price__c"] == 50.0
    assert (r["StartDate"], r["EndDate"], r["Legacy_Quote_Line__c"]) == ("2026-07-01", "2026-12-31", "L1")
    # the reprice verifies the saved baseline: every line and the subtotal must equal CPQ
    baseline = reconcile.saved_baseline(plan.snapshot())
    assert baseline.subtotal == 250 and baseline.line_totals == {"L1": 250}
    assert json.loads(plan.snapshot())["amendment"]["contract"] == RCA_CONTRACT


def test_decrease_new_products_and_unchanged_lines():
    lines = [rest_line("L1", CPQ_SUB, "P-CPQ-SUB", 7, 10, -99.99, sub=SUB, start="2026-09-01"),
             rest_line("L2", CPQ_SUB, "P-CPQ-SUB", 2, None, 66.66, start="2026-09-01", net_price=33.33),
             rest_line("L3", CPQ_ONE, "P-CPQ-ONE", 1, None, 500.0, start="2026-09-01", pricing=None, net_price=500),
             rest_line("L4", CPQ_ONE, "P-CPQ-ONE", 3, 3, 0.0, pricing=None)]                # unchanged: left out
    plan, errors = build(rest_quote(net="466.67"), lines)
    assert not errors, errors
    by = {ln["source"]: ln for ln in plan.lines}
    assert set(by) == {"L1", "L2", "L3"}
    assert by["L1"]["action"] == "Amend" and by["L1"]["record"]["Quantity"] == -3 and by["L1"]["record"]["CPQ_Net_Total__c"] == -99.99
    assert by["L2"]["action"] == "Add" and by["L2"]["asset"] is None and by["L2"]["record"]["PricebookEntryId"] == PBE_SUB
    assert by["L2"]["record"]["UnitPrice"] == 66.66 and by["L2"]["record"]["BillingFrequency"] == "Annual"   # 33.33 / 0.5
    assert by["L3"]["record"]["Product2Id"] == RCA_ONE and by["L3"]["record"]["PricebookEntryId"] == PBE_ONE
    assert "EndDate" not in by["L3"]["record"] and by["L3"]["record"]["CPQ_Net_Total__c"] == 500.0
    assert plan.baseline.subtotal.quantize(aq.CENT) == aq.Decimal("466.67")


def test_new_quantity_zero_is_a_cancel():
    plan, errors = build(rest_quote(net="-166.65"), [rest_line("L1", CPQ_SUB, "P-CPQ-SUB", 0, 10, -166.65, sub=SUB)])
    assert not errors and plan.lines[0]["action"] == "Cancel" and plan.lines[0]["record"]["Quantity"] == -10


def test_holds():
    def code(q=None, lines=None, lin=None):
        plan, errors = build(q or rest_quote(), lines or [rest_line("L1", CPQ_SUB, "P-CPQ-SUB", 15, 10, 250.0, sub=SUB)], lin)
        assert plan is None
        return errors[0].code
    assert code(lin=lineage(contract=None)) == codes.CONTRACT_NOT_MIGRATED
    assert code(lin=aq.Lineage(rca_contract=RCA_CONTRACT)) == codes.ASSET_NOT_FOUND
    assert code(lin=lineage(qty=12.0)) == codes.QUOTE_DATA_NOT_RECONCILABLE            # asset no longer at the prior quantity
    assert code(q=rest_quote(SBQQ__Ordered__c=True)) == codes.ALREADY_ORDERED
    assert code(q=rest_quote(net="251")) == codes.QUOTE_DATA_NOT_RECONCILABLE              # lines don't add up to the quote
    assert code(lines=[rest_line("L1", CPQ_SUB, "P-CPQ-SUB", 15, 10, 250.0, sub=SUB, SBQQ__RequiredBy__c="X")]) == codes.STRUCTURE_NOT_SUPPORTED
    assert code(lines=[rest_line("L1", CPQ_SUB, "P-CPQ-SUB", 15, 10, 250.0, sub=SUB, SBQQ__SegmentKey__c="K")]) == codes.STRUCTURE_NOT_SUPPORTED
    assert code(lines=[rest_line("L1", CPQ_SUB, "P-CPQ-SUB", 10, 10, 0.0, sub=SUB)]) == codes.NO_LINES


def _chunk(monkeypatch, enabled):
    """Runs migrate_chunk offline with one plain quote and one amendment quote; returns (amendment calls, final updates).
    The quote validator is stubbed (it records which quotes reach it and fails them with NO_LINES): the routing is tested."""
    plain = quote("a0zPLAIN0000001AAA", "Q-00726")
    amend = extracted()
    data = SimpleNamespace(quotes={plain["Id"]: plain, QID: amend}, lines={plain["Id"]: [], QID: []}, catalog=catalog(),
                           query_jobs=[])
    monkeypatch.setattr(tasks, "get_settings", lambda: SimpleNamespace(quote_amendment_enabled=enabled))
    monkeypatch.setattr(tasks, "extract", lambda *a: data)
    validated = []

    def validate(q, lines, extracted, settings, job_id):
        validated.append(q["Id"])
        return aq.QuoteCheck(errors=[aq.QuoteError(codes.NO_LINES, "Quote has no lines")])
    monkeypatch.setattr(tasks, "validate_phase19", validate)
    updates, calls = [], []
    monkeypatch.setattr(tasks.status, "update_jobs", lambda sf, u: updates.extend(u))
    for name in ("set_batch", "set_stage"):
        monkeypatch.setattr(tasks.status, name, lambda *a, **k: None)
    monkeypatch.setattr(tasks.status, "finish_batch", lambda *a: "Completed")
    monkeypatch.setattr(tasks.amendment_quote, "migrate", lambda sf, jobs, quotes, cat, finalize, mappings=None: (
        calls.append(dict(jobs)), finalize([{"Id": j, "Status__c": "Succeeded"} for j in jobs.values()])))
    jobs = [{"cpqQuoteId": plain["Id"], "jobId": "JOB-PLAIN"}, {"cpqQuoteId": QID, "jobId": "JOB-AMEND"}]
    tasks.migrate_chunk("BATCH", "c-1", jobs, bulk=SimpleNamespace(sf=None), capabilities=SimpleNamespace())
    return calls, {u["Id"]: u for u in updates}, validated


def test_switch_off_sends_amendment_quotes_to_the_quote_validator(monkeypatch):
    calls, updates, validated = _chunk(monkeypatch, enabled=False)
    assert calls == []
    assert sorted(validated) == sorted(["a0zPLAIN0000001AAA", QID])      # D-100: every type goes through validate_phase19 (which refuses an ordered one, D-156)
    assert updates["JOB-AMEND"]["Error_Code__c"] == codes.NO_LINES


def test_switch_on_routes_only_amendment_quotes(monkeypatch):
    calls, updates, validated = _chunk(monkeypatch, enabled=True)
    assert calls == [{QID: "JOB-AMEND"}]
    assert validated == ["a0zPLAIN0000001AAA"]
    assert updates["JOB-AMEND"]["Status__c"] == "Succeeded"
    assert updates["JOB-PLAIN"]["Error_Code__c"] == codes.NO_LINES
