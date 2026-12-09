import json
from datetime import datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.core.config import Settings
from app.migration import codes, reconcile, reprice
from app.migration.extract import CapabilityCache, ExtractedChunk, extract
from app.migration.quote_plan import PriceBaseline
from app.migration.transform import transform_phase19
from app.migration.validate import validate_phase19
from app.sf import rest
from app.workers import tasks
from quote_fixtures import CPQ_ONE, CPQ_SUB, PSM_TERM, RCA_SUB, catalog, line, quote


class Capabilities:
    def __init__(self, hidden=()):
        self.hidden = set(hidden)

    def readable(self, obj, fields):
        return obj not in self.hidden and all(f"{obj}.{field}" not in self.hidden for field in fields)

    def field(self, obj, field):
        return {"name": field} if self.readable(obj, [field]) else {}


def source(q=None, items=None, caps=None):
    q = q or quote("a0zExample01", "Q-00018")
    q |= {"SBQQ__Uncalculated__c": "false", "SBQQ__LineItemsGrouped__c": "false", "SBQQ__NetAmount__c": "950"}
    items = items or [
        line("one", q["Id"], CPQ_SUB, "P-CPQ-SUB", "Renewable", "5", "90", "450", discount="10"),
        line("two", q["Id"], CPQ_ONE, "P-CPQ-ONE", "One-time", "1", "500", "500"),
    ]
    for row in items:
        row["SBQQ__Optional__c"] = "false"
    c = catalog()
    c.currency_scales["USD"] = 2
    c.selling_terms[PSM_TERM] = ("1", "Annual")
    return q, items, ExtractedChunk(
        {q["Id"]: q}, {q["Id"]: items}, c, [], caps or Capabilities(),
        source_products={p: {"SBQQ__HasConfigurationAttributes__c": False} for p in (CPQ_SUB, CPQ_ONE)})


def test_lifecycle_type_and_ordered_flag_are_provenance_with_existing_prices():
    q, lines, x = source()
    q.update(SBQQ__Type__c="Renewal", SBQQ__Ordered__c="false")
    settings = Settings()
    check = validate_phase19(q, lines, x, settings)
    assert check.ok, check.error_message()
    plan = transform_phase19(q, check, "job")
    assert "QuoteActionId" not in plan.lines["one"]
    assert plan.lines["one"]["UnitPrice"] == "90"
    assert plan.lines["one"]["CPQ_Discount__c"] == "10"
    assert "ListPrice" not in plan.lines["one"]
    assert json.loads(plan.snapshot())["source"] == {"id": q["Id"], "ordered": False, "type": "Renewal"}
    assert reconcile.saved_baseline(plan.snapshot()) == plan.baseline


@pytest.mark.parametrize("quote_type", ["Quote", "Renewal", "Amendment", "Re-Quote"])
def test_ordered_quote_of_any_type_is_refused(quote_type):
    """D-156: an ordered quote is migrated with its contract, never as a quote; nothing else is checked."""
    q, lines, x = source()
    q.update(SBQQ__Type__c=quote_type, SBQQ__Ordered__c="true")
    x.catalog.migrated[q["Id"]] = True          # an RCA quote migrated from it earlier (another job): still ALREADY_ORDERED
    check = validate_phase19(q, lines, x, Settings(), "JOB-NEW")
    assert not check.ok
    assert check.error_code == codes.ALREADY_ORDERED
    assert [e.code for e in check.errors] == [codes.ALREADY_ORDERED]


def test_every_shape_passes_without_a_shape_list():
    """D-150: no PHASE19_VERIFIED_SHAPES gate any more. The shape is still recorded; only the hold rules can refuse."""
    q, lines, x = source()
    q.update(SBQQ__Type__c="Amendment", SBQQ__Ordered__c="false")
    check = validate_phase19(q, lines, x, Settings())
    assert check.ok, check.error_message()
    assert check.shape == "Amendment|false|Draft|standalone"


def test_attribute_crosswalk_setting_is_quote_attribute_mappings():
    settings = Settings(quote_attribute_mappings={CPQ_SUB: {"SBQQ__Discount__c": {"definition_id": "0tjX"}}})
    assert settings.quote_attribute_mappings[CPQ_SUB]["SBQQ__Discount__c"].definition_id == "0tjX"
    assert not any(name.startswith("phase19_") for name in Settings.model_fields)


def test_group_hold_precedes_target_write_when_membership_is_unreadable():
    q, lines, x = source(caps=Capabilities({"SBQQ__QuoteLineGroup__c", "SBQQ__QuoteLine__c.SBQQ__Group__c"}))
    q["SBQQ__LineItemsGrouped__c"] = "true"
    check = validate_phase19(q, lines, x, Settings())
    assert check.error_code == codes.SOURCE_ACCESS_MISSING
    assert "SBQQ__Group__c" in check.error_message()


def test_long_term_uses_base_period_price_and_keeps_whole_term_audit_amount():
    q, lines, x = source()
    q["SBQQ__NetAmount__c"] = "240"
    lines = [dict(lines[0], SBQQ__SubscriptionTerm__c="24", SBQQ__Quantity__c="1", SBQQ__EffectiveQuantity__c="1",
                  SBQQ__NetPrice__c="240", SBQQ__NetTotal__c="240")]
    check = validate_phase19(q, lines, x, Settings())
    assert check.ok, check.error_message()
    plan = transform_phase19(q, check, "job")
    assert plan.lines["one"]["UnitPrice"] == "120"
    assert plan.lines["one"]["CPQ_Final_Price__c"] == "240"
    assert plan.baseline.subtotal == Decimal(240)


def test_quantity_fallback_does_not_hide_a_signed_change():
    q, lines, x = source()
    lines[0]["SBQQ__EffectiveQuantity__c"] = "-3"
    check = validate_phase19(q, lines, x, Settings())
    assert check.error_code == codes.QUOTE_DATA_NOT_RECONCILABLE
    assert check.errors[0].line_id == "one"


def test_ramp_preflight_requires_catalog_eligibility_and_keeps_segment_labels():
    q, _, _ = source()
    rows = [
        line("s1", q["Id"], CPQ_SUB, "P-CPQ-SUB", "Renewable", "2", "100", "200", seg="1"),
        line("s2", q["Id"], CPQ_SUB, "P-CPQ-SUB", "Renewable", "3", "100", "300", seg="2"),
    ]
    for row, start, end, label in zip(
        rows, ("2027-01-01", "2028-01-01"), ("2027-12-31", "2028-12-31"), ("Year 1", "Year 2"), strict=True
    ):
        row.update(SBQQ__SegmentKey__c="series", SBQQ__EffectiveStartDate__c=start,
                   SBQQ__EffectiveEndDate__c=end, SBQQ__SegmentLabel__c=label)
    q, rows, x = source(q, rows)
    q["SBQQ__NetAmount__c"] = "500"
    settings = Settings()
    blocked = validate_phase19(q, rows, x, settings)
    assert blocked.error_code == codes.STRUCTURE_NOT_SUPPORTED
    assert "Product2.CanRamp" in blocked.error_message()
    x.catalog.ramp_eligible[RCA_SUB] = True
    check = validate_phase19(q, rows, x, settings)
    assert check.ok, check.error_message()
    plan = transform_phase19(q, check, "job")
    assert plan.ramps[0].line_ids == ["s1", "s2"]
    assert [plan.lines[lid]["SubscriptionTerm"] for lid in plan.ramps[0].line_ids] == ["24", "24"]
    assert plan.lines["s2"]["SegmentName"] == "Year 2"


def test_extract_omits_inaccessible_fields_and_caches_describes(monkeypatch):
    requests = []
    schemas = {
        "SBQQ__Quote__c": ["SBQQ__LineItemsGrouped__c"],
        "SBQQ__QuoteLine__c": ["SBQQ__SegmentKey__c"],
        "Product2": ["Id"],
    }

    def describe(_client, obj):
        requests.append(obj)
        return {"queryable": True, "fields": [{"name": f} for f in schemas[obj]]} if obj in schemas else None

    class Bulk:
        sf = object()
        soql = []

        def query(self, statement):
            self.soql.append(statement)
            rows = [{"Id": "std"}] if "FROM Pricebook2" in statement else []
            if "FROM SBQQ__Quote__c" in statement:
                rows = [{"Id": "q", "SBQQ__LineItemsGrouped__c": "true"}]
            return rows, str(len(self.soql))

    monkeypatch.setattr(rest, "describe", describe)
    b = Bulk()
    caps = CapabilityCache(b.sf)
    extract(b, ["q"], caps)
    extract(b, ["q"], caps)
    assert requests.count("SBQQ__QuoteLineGroup__c") == 1
    assert all("SBQQ__Group__c" not in sql for sql in b.soql)
    assert all("SBQQ__QuoteLineGroup__c" not in sql for sql in b.soql)
    assert "SBQQ__SegmentKey__c" in b.soql[1]


def test_reconcile_waits_for_fresh_prices_and_reports_drift(monkeypatch):
    baseline = PriceBaseline("USD", 2, Decimal("450"), {"line": Decimal("450")})
    previous = "2026-11-27T10:00:00.000+0000"
    now = [0]

    def query(_sf, statement):
        if "FROM QuoteLineItem" in statement:
            return [{"Legacy_Quote_Line__c": "line", "TotalPrice": "451"}]
        timestamp = (previous if now[0] == 0 else
                     datetime.fromisoformat("2026-11-27T10:00:05+00:00").isoformat())
        return [{"CurrencyIsoCode": "USD", "LastPricedDate": timestamp, "Subtotal": "451"}]

    monkeypatch.setattr(rest, "query", query)
    error = reconcile.verify_price(None, "q", baseline, previous,
                                    clock=lambda: now[0], sleep=lambda seconds: now.__setitem__(0, now[0] + seconds))
    assert now[0] == 10
    assert error.startswith("PRICE_DRIFT: ")
    assert "expected 450.00, observed 451.00" in error


def test_confirmed_reprice_with_price_drift_only_changes_reprice_status(monkeypatch):
    q, lines, x = source()
    check = validate_phase19(q, lines, x, Settings())
    plan = transform_phase19(q, check, "job")
    monkeypatch.setattr(tasks, "select_reprice_jobs", lambda *args: [{
        "Id": "job", "RCA_Quote__c": "q", "Mapping_Snapshot__c": plan.snapshot(),
    }])
    updates = []
    monkeypatch.setattr(tasks.status, "update_jobs", lambda sf, rows: updates.extend(rows))
    monkeypatch.setattr(tasks.status, "set_batch", lambda *a, **k: None)
    monkeypatch.setattr(tasks.reconcile, "price_timestamp", lambda *a: None)
    monkeypatch.setattr(tasks.reconcile, "verify_price", lambda *a: "PRICE_DRIFT: expected 950")

    def reprice_quotes(sf, items, *args, on_result, **kwargs):
        result = reprice.RepriceOutcome(True, tracker_id="16Ptest")
        on_result(items[0].job_id, result)
        return {"job": result}

    monkeypatch.setattr(tasks.reprice, "reprice_quotes", reprice_quotes)
    assert tasks.run_reprice("test", batch_id="batch", sf=SimpleNamespace())["Failed"] == 1
    assert [row["Reprice_Status__c"] for row in updates] == ["Queued", "In Progress", "Failed"]
    assert "Status__c" not in updates[-1] and updates[-1]["Reprice_Error__c"].startswith("PRICE_DRIFT")
