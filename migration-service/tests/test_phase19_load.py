from copy import deepcopy
from decimal import Decimal

import pytest

from app.migration import codes, load_plan
from app.migration.quote_plan import PriceBaseline, QuotePlan, Ramp
from app.sf.bulk import IngestResult


def plan():
    return QuotePlan(
        {"Legacy_Quote__c": "source", "Name": "Fixture", "Status": "Draft",
         "Migration_Job__c": "job", "IsMigrated__c": "false"},
        {"line": {"Legacy_Quote_Line__c": "line", "Quote.Legacy_Quote__c": "source", "Quantity": "2"}},
        PriceBaseline("USD", 2, Decimal(200), {"line": Decimal(200)}),
        "Quote", False, "Quote|false|Draft|standalone",
    )


class Bulk:
    def __init__(self):
        self.sf = self
        self.quote = None
        self.pending = {}
        self.calls = []
        self.track = {"Id": "job"}
        self.missing_line = False
        self.fail_delete = False

    def ingest(self, obj, operation, rows, external_id=None, on_started=None):
        self.calls.append((obj, operation))
        jid = f"bulk{len(self.calls)}"
        on_started(jid)
        self.pending[jid] = "JobComplete"
        row = rows[0]
        if (obj, operation) == ("Quote", "upsert"):
            self.quote = {"Id": "target", **row}
        if (obj, operation) == ("Quote", "delete"):
            if self.fail_delete:
                return IngestResult(jid, "JobComplete", failed=[row])
            self.quote = None
        if (obj, operation) == ("Quote", "update"):
            self.quote.update(row)
        if obj == "QuoteLineItem" and self.missing_line:
            return IngestResult(jid, "JobComplete")
        return IngestResult(jid, "JobComplete", successful=[{**row, "sf__Id": "target"}])

    def ingest_state(self, jid):
        return self.pending[jid]


def setup(monkeypatch, bulk):
    monkeypatch.setattr(load_plan.status, "update_jobs", lambda sf, updates: bulk.track.update(updates[0]))
    monkeypatch.setattr(load_plan, "_find_quote", lambda sf, source: bulk.quote)
    monkeypatch.setattr(load_plan, "verify_plan", lambda *args: None)
    monkeypatch.setattr(load_plan, "_restore_header", lambda *args: None)


def test_missing_bulk_line_result_compensates_and_can_retry(monkeypatch):
    bulk = Bulk()
    bulk.missing_line = True
    setup(monkeypatch, bulk)
    first = load_plan.load_plan(bulk, plan(), deepcopy(bulk.track), ["query"])
    assert first.error_code == codes.SF_LOAD_ERROR
    assert "missing result" in first.errors[0]
    assert bulk.quote is None and first.rca_quote_id is None
    bulk.missing_line = False
    retry = load_plan.load_plan(bulk, plan(), deepcopy(bulk.track), ["query"])
    assert retry.ok
    assert bulk.quote["IsMigrated__c"] == "true"


def test_completed_quote_recovers_callback_without_writing_again(monkeypatch):
    bulk = Bulk()
    setup(monkeypatch, bulk)
    assert load_plan.load_plan(bulk, plan(), deepcopy(bulk.track), []).ok
    calls = len(bulk.calls)
    assert load_plan.load_plan(bulk, plan(), deepcopy(bulk.track), []).ok
    assert len(bulk.calls) == calls


def test_cleanup_failure_keeps_target_id_and_incomplete_marker(monkeypatch):
    bulk = Bulk()
    bulk.fail_delete = bulk.missing_line = True
    setup(monkeypatch, bulk)
    outcome = load_plan.load_plan(bulk, plan(), deepcopy(bulk.track), [])
    assert outcome.error_code == codes.COMPENSATION_FAILED
    assert outcome.rca_quote_id == "target"
    assert bulk.quote["IsMigrated__c"] == "false"


def test_interrupted_child_create_is_not_automatically_replayed(monkeypatch):
    bulk = Bulk()
    setup(monkeypatch, bulk)
    planned = plan()
    planned.groups = {"group": {"Name": "Fixture group"}}
    planned.line_groups = {"line": "group"}

    def timeout(*args):
        raise RuntimeError("Network write result unknown")

    monkeypatch.setattr(load_plan.rest, "create_records", timeout)
    first = load_plan.load_plan(bulk, planned, deepcopy(bulk.track), [])
    assert first.error_code == codes.LOAD_STATE_UNKNOWN
    calls = len(bulk.calls)
    retry = load_plan.load_plan(bulk, planned, deepcopy(bulk.track), [])
    assert retry.error_code == codes.LOAD_STATE_UNKNOWN
    assert len(bulk.calls) == calls and bulk.quote["Id"] == "target"


@pytest.mark.parametrize("uplift, after, mark_error", [(0, None, None), (None, None, None),
                                                        (0, 0, "retained"), (5, 5, "nonzero")])
def test_ramp_anchor_clears_only_a_stored_zero(monkeypatch, uplift, after, mark_error):
    journal = load_plan.WriteJournal(Bulk(), "job", [], None)
    values = iter([uplift, after])
    patches = []
    monkeypatch.setattr(load_plan, "_scoped", lambda *args: [{"UnitPriceUplift": next(values)}])
    monkeypatch.setattr(load_plan, "_patch", lambda journal, obj, rows: patches.extend(rows))

    if mark_error:
        with pytest.raises(load_plan.WriteRejected, match=mark_error):
            load_plan._prepare_line_ramp_anchor(journal, "anchor")
    else:
        load_plan._prepare_line_ramp_anchor(journal, "anchor")

    assert patches == ([{"Id": "anchor", "UnitPriceUplift": None}] if uplift == 0 else [])


def test_line_ramp_applies_quantities_to_saved_segments(monkeypatch):
    planned = plan()
    planned.lines["line"].update({"Product2Id": "product", "SubscriptionTerm": "24",
                                  "StartDate": "2027-01-01", "EndDate": "2027-12-31"})
    planned.lines["next"] = {**planned.lines["line"], "Legacy_Quote_Line__c": "next", "Quantity": "3",
                             "StartDate": "2028-01-01", "EndDate": "2028-12-31"}
    anchor = {"Id": "anchor", "Product2Id": "product", "StartDate": "2027-01-01", "EndDate": "2027-12-31",
              "RampIdentifier": "ramp", "SegmentIdentifier": "segment-1"}
    second = {**anchor, "Id": "second", "StartDate": "2028-01-01", "EndDate": "2028-12-31",
              "SegmentIdentifier": "segment-2"}
    bulk = Bulk()
    journal = load_plan.WriteJournal(bulk, "job", [], None)
    writes = []
    monkeypatch.setattr(journal, "record", lambda *args: None)
    monkeypatch.setattr(load_plan, "_scoped", lambda *args: [{"UnitPriceUplift": None}])
    monkeypatch.setattr(load_plan, "_read_lines", lambda *args: [second, anchor])
    monkeypatch.setattr(load_plan.rca, "create_line_ramp", lambda *args: "context")
    monkeypatch.setattr(load_plan.rca, "save_ramp_context", lambda *args: load_plan.rca.PlaceResult(True, http_status=200))
    monkeypatch.setattr(load_plan, "_patch", lambda journal, obj, rows: writes.extend(rows))

    line_ids = {"line": "anchor"}
    load_plan._load_ramp(journal, "target", Ramp(["line", "next"]), planned, line_ids, {})

    assert [(row["Id"], row["Legacy_Quote_Line__c"], row["Quantity"]) for row in writes] == [
        ("anchor", "line", "2"), ("second", "next", "3"),
    ]
    assert line_ids == {"line": "anchor", "next": "second"}
