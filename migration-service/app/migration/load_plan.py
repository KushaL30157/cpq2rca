"""Quote-scoped loading, readback, and recovery for the opt-in Phase 19 path."""
from dataclasses import dataclass, field
import json
import logging
import time

from app.migration import codes, status
from app.migration.extract import CapabilityCache, soql_in
from app.migration.quote_plan import QuotePlan, Ramp
from app.migration.reprice import fetch_trackers
from app.migration.values import boolean, day, number
from app.sf import rca, rest
from app.sf.bulk import BulkClient


@dataclass
class LoadOutcome:
    ok: bool = False
    rca_quote_id: str | None = None
    line_count: int = 0
    error_code: str | None = None
    errors: list[str] = field(default_factory=list)

log = logging.getLogger("migration.phase19.load")


class WriteRejected(ValueError):
    """Salesforce returned a terminal failure for the write."""


class WriteJournal:
    def __init__(self, sf, job_id: str, query_jobs: list[str], saved: str | None):
        self.sf, self.job_id = sf, job_id
        try:
            parsed = json.loads(saved or "null")
        except ValueError:
            parsed = None
        self.recorded = isinstance(parsed, dict) and parsed.get("version") == 2
        self.data = parsed if self.recorded else {"version": 2, "writes": [], "pending": None}
        self.data["queries"] = query_jobs

    def record(self, pending: dict | None) -> None:
        updated = {**self.data, "pending": pending}
        if pending and pending.get("id") and pending not in updated["writes"]:
            updated["writes"] = [*updated["writes"], pending]
        payload = json.dumps(updated, separators=(",", ":"))
        if len(payload) > status.MAX_TEXT:
            raise RuntimeError("Write history exceeds job tracking capacity")
        status.update_jobs(self.sf, [{"Id": self.job_id, "Bulk_Job_Ids__c": payload}])
        self.data = updated

    def bulk(self, bulk: BulkClient, obj: str, operation: str, rows: list[dict], key: str,
             external_id: str | None = None) -> dict[str, str]:
        result = bulk.ingest(obj, operation, rows, external_id,
                             on_started=lambda jid: self.record({"kind": "bulk", "id": jid}))
        self.record(None)
        successes, errors = {}, []
        by_key = result.by_key(key)
        for row in rows:
            expected = row[key]
            reported = by_key.get(expected, {})
            if reported.get("_status") != "successful" or not reported.get("sf__Id"):
                errors.append(f"{expected}: {reported.get('_status', 'missing result')}")
            else:
                successes[expected] = reported["sf__Id"]
        if errors:
            raise WriteRejected(f"{obj} {operation}: {', '.join(errors)}")
        return successes

    def settling(self, bulk: BulkClient) -> bool:
        pending = self.data.get("pending")
        if not pending:
            return False
        if pending["kind"] == "bulk":
            terminal = bulk.ingest_state(pending["id"]) in {"JobComplete", "Aborted", "Failed"}
        elif pending["kind"] == "tracker":
            row = fetch_trackers(self.sf, [pending["id"]]).get(pending["id"], {})
            terminal = row.get("Status") in {"Completed", "CompletedWithFailures", "Failure"}
        else:
            terminal = False
        if terminal:
            self.record(None)
        return not terminal

    def sync(self, label, call):
        self.record({"kind": "unconfirmed", "label": label})
        try:
            result = call()
        except (WriteRejected, rest.WriteRejected):
            self.record(None)
            raise
        self.record(None)
        return result

    def native(self, label, call) -> None:
        self.record({"kind": "unconfirmed", "label": label})
        result = call()
        if not result.http_status or result.http_status >= 500:
            raise RuntimeError(f"{label} did not return an authoritative write result")
        if not result.ok:
            self.record(None)
            raise WriteRejected(f"{label} failed with HTTP {result.http_status}: {result.error_text()}")
        if result.tracker_id:
            self.record({"kind": "tracker", "id": result.tracker_id})
            deadline = time.monotonic() + 600
            while time.monotonic() < deadline:
                row = fetch_trackers(self.sf, [result.tracker_id]).get(result.tracker_id, {})
                tracker_status = row.get("Status")
                if tracker_status in {"Completed", "CompletedWithFailures", "Failure"}:
                    self.record(None)
                    if tracker_status != "Completed":
                        raise WriteRejected(f"{label} tracker returned {tracker_status}")
                    return
                time.sleep(5)
            raise RuntimeError(f"{label} is awaiting tracker {result.tracker_id}")
        self.record(None)


def _scoped(sf, obj: str, fields, where: str) -> list[dict]:
    return rest.query(sf, f"SELECT {', '.join(sorted(set(fields) | {'Id'}))} FROM {obj} WHERE {where}")


def _equals(field: str, wanted, got) -> bool:
    if isinstance(wanted, bool) or field in {"IsMigrated__c", "IsRamped"}:
        return boolean(wanted) == boolean(got)
    if field in {"Quantity", "UnitPrice", "CPQ_Final_Price__c", "CPQ_Discount__c", "SubscriptionTerm", "Discount"}:
        return number(wanted) == number(got)
    if field in {"StartDate", "EndDate", "ExpirationDate"}:
        return day(wanted) == day(got)
    if field == "Id" or field.endswith("Id") or field in {"Legacy_Quote__c", "Legacy_Quote_Line__c", "Migration_Job__c"}:
        return str(wanted or "")[:15] == str(got or "")[:15]
    return wanted == got


def _differences(expected: dict, observed: dict, ignored=()) -> list[str]:
    return [key for key, value in expected.items() if key not in ignored and not _equals(key, value, observed.get(key))]


def _catalog_safe_fields(caps: CapabilityCache, obj: str, fields: set[str], operation: str) -> list[str]:
    return sorted(key for key in fields if not caps.writable(obj, [key], operation))


def target_access_errors(plan: QuotePlan, caps: CapabilityCache) -> list[str]:
    """Reject missing permissions before any quote record is created."""
    line_fields = set().union(*(row.keys() for row in plan.lines.values())) - {"Quote.Legacy_Quote__c"}
    if plan.line_groups:
        line_fields.add("QuoteLineGroupId")
    overwritten = {key for key in plan.header if key.startswith(("Billing", "Shipping")) or key == "Status"}
    specs = [("Quote", set(plan.header), "createable"), ("Quote", {"IsMigrated__c"} | overwritten, "updateable"),
             ("QuoteLineItem", line_fields, "createable")]
    if plan.groups:
        specs.append(("QuoteLineGroup", {"QuoteId"} | set().union(*(r.keys() for r in plan.groups.values())), "createable"))
    if plan.relationships:
        specs.append(("QuoteLineRelationship", {"AssociatedQuoteLineId"} |
                      set().union(*(r.keys() for r in plan.relationships.values())), "createable"))
    if plan.attributes:
        specs.append(("QuoteLineItemAttribute", {"QuoteLineItemId"} |
                      set().union(*(r.keys() for values in plan.attributes.values() for r in values)), "createable"))
    if plan.ramps:
        # Only fields that we patch on generated lines need update permission.
        generated = line_fields - {"Product2Id", "PricebookEntryId", "QuoteLineGroupId"}
        specs.append(("QuoteLineItem", generated - {"StartDate", "EndDate", "SubscriptionTerm"}, "updateable"))
    if any(not ramp.group_ids for ramp in plan.ramps):
        specs.append(("QuoteLineItem", {"UnitPriceUplift"}, "updateable"))
    if any(ramp.group_ids for ramp in plan.ramps):
        specs.append(("QuoteLineGroup", {"Type", "ParentQuoteLineGroupId"}, "createable"))
    if plan.bundle_segments:
        specs.extend([
            ("QuoteLineItem", {"QuoteId"}, "createable"),
            ("QuoteLineItem", line_fields - {"Product2Id", "PricebookEntryId", "QuoteLineGroupId"}, "updateable"),
            ("QuoteLineGroup", {"Type", "ParentQuoteLineGroupId"}, "createable"),
            ("QuoteLineGroup", {"Name", "IsRamped", "SegmentType", "SortOrder", "StartDate", "EndDate"}, "updateable"),
        ])
    errors = [f"{obj}.{key} ({operation})" for obj, fields, operation in specs
              for key in _catalog_safe_fields(caps, obj, fields, operation)]
    if not caps.readable("QuoteLineItem", ["QuoteLineGroupId"]):
        errors.append("QuoteLineItem.QuoteLineGroupId readback")
    if plan.bundle_segments:
        if not caps.readable("QuoteLineGroup", ["RLM_RampMode__c", "RLM_UpliftPercent__c"]):
            errors.append("QuoteLineGroup.RLM_RampMode__c and RLM_UpliftPercent__c read access required by org triggers")
        if not caps.readable("QuoteLineItem", ["RampIdentifier", "SegmentIdentifier"]):
            errors.append("QuoteLineItem native ramp and segment identifiers readback")
    for obj, fields, _ in specs:
        if not caps.readable(obj, sorted(fields)):
            errors.append(f"{obj} readback of planned fields")
    if not (caps.object("Quote") or {}).get("deletable"):
        errors.append("Quote delete for compensation")
    return list(dict.fromkeys(errors))


def _create(journal, obj: str, rows: list[dict]) -> list[str]:
    ids = []
    for i in range(0, len(rows), rest.BATCH):
        ids.extend(journal.sync(obj, lambda: rest.create_records(journal.sf, obj, rows[i:i + rest.BATCH])))
    return ids


def _patch(journal, obj: str, rows: list[dict]) -> None:
    def write():
        result = rest.patch_records(journal.sf, obj, rows)
        if len(result) != len(rows):
            raise RuntimeError(f"{obj} returned incomplete patch results")
        if any(not record.get("success") for record in result):
            raise WriteRejected(f"{obj} rejected a planned update")
    if rows:
        journal.sync(obj, write)


def _read_lines(sf, quote_id: str, fields) -> list[dict]:
    return _scoped(sf, "QuoteLineItem", fields, f"QuoteId IN {soql_in([quote_id])}")


def _native_segments(sf, quote_id: str, anchor_id: str, wanted: list[dict]) -> list[dict]:
    rows = _read_lines(sf, quote_id, ["RampIdentifier", "SegmentIdentifier", "Product2Id", "StartDate", "EndDate"])
    anchor = next((row for row in rows if row["Id"] == anchor_id), None)
    if not anchor or not anchor.get("RampIdentifier"):
        raise WriteRejected("RCA did not return a ramp identifier for the anchor")
    members = [row for row in rows if row.get("RampIdentifier") == anchor["RampIdentifier"]]
    actual = {(row["StartDate"], row["EndDate"], row["Product2Id"]): row for row in members}
    matched = [actual.get((row["StartDate"], row["EndDate"], row["Product2Id"])) for row in wanted]
    if len(members) != len(wanted) or any(row is None or not row.get("SegmentIdentifier") for row in matched):
        raise WriteRejected("Generated ramp segments do not match the source series")
    return matched


def _patch_generated(journal, record_id: str, wanted: dict, *, group: bool = False) -> None:
    omitted = {"Quote.Legacy_Quote__c", "Product2Id", "PricebookEntryId", "SubscriptionTerm"}
    if not group:
        omitted.update({"StartDate", "EndDate"})
    _patch(journal, "QuoteLineItem", [{"Id": record_id, **{k: v for k, v in wanted.items() if k not in omitted}}])


def _prepare_line_ramp_anchor(journal, anchor_id: str) -> None:
    where = f"Id IN {soql_in([anchor_id])}"
    rows = _scoped(journal.sf, "QuoteLineItem", ["UnitPriceUplift"], where)
    if len(rows) != 1 or "UnitPriceUplift" not in rows[0]:
        raise WriteRejected("RCA did not return the ramp anchor's price uplift")
    uplift = rows[0]["UnitPriceUplift"]
    if uplift is None:
        return
    if number(uplift) != 0:
        raise WriteRejected(f"Ramp anchor has a nonzero price uplift ({uplift}); explicit price mapping is required")
    # Ramp Deal Create rejects a populated uplift, including the stored numeric zero.
    _patch(journal, "QuoteLineItem", [{"Id": anchor_id, "UnitPriceUplift": None}])
    rows = _scoped(journal.sf, "QuoteLineItem", ["UnitPriceUplift"], where)
    if len(rows) != 1 or rows[0].get("UnitPriceUplift", "missing") is not None:
        raise WriteRejected("RCA retained a price uplift after clearing the ramp anchor's zero")


def _load_ramp(journal, quote_id: str, ramp: Ramp, plan: QuotePlan, line_ids: dict, group_ids: dict) -> None:
    sf = journal.sf
    first = plan.lines[ramp.line_ids[0]]
    anchor_id = line_ids[ramp.line_ids[0]]
    wanted = [plan.lines[lid] for lid in ramp.line_ids]
    if not ramp.group_ids:
        _prepare_line_ramp_anchor(journal, anchor_id)
        context = rca.create_line_ramp(sf, quote_id, anchor_id, int(first["SubscriptionTerm"]))
        journal.native("save line ramp", lambda: rca.save_ramp_context(sf, quote_id, context))
        members = _native_segments(sf, quote_id, anchor_id, wanted)
        # The saved segments accept quantity and price inputs on their native line records.
        for lid, member in zip(ramp.line_ids, members, strict=True):
            _patch_generated(journal, member["Id"], plan.lines[lid])
            line_ids[lid] = member["Id"]
        return
    previous = group_ids[ramp.group_ids[0]]
    journal.native("start group ramp", lambda: rca.start_group_ramp(sf, quote_id, previous, first["StartDate"], first["EndDate"]))
    for lid, gid in zip(ramp.line_ids[1:], ramp.group_ids[1:], strict=True):
        where = f"QuoteId IN {soql_in([quote_id])}"
        before = {r["Id"] for r in _scoped(sf, "QuoteLineGroup", [], where)}
        journal.native("clone ramp segment", lambda: rca.clone_group_segment(sf, quote_id, previous))
        after = {r["Id"] for r in _scoped(sf, "QuoteLineGroup", [], where)}
        new_ids = after - before
        if len(new_ids) != 1:
            raise WriteRejected("RCA did not generate exactly one next group segment")
        previous = new_ids.pop()
        group_ids[gid] = previous
        _patch(journal, "QuoteLineGroup", [{"Id": previous, **plan.groups[gid]}])
        lines = _read_lines(sf, quote_id, ["QuoteLineGroupId", "Product2Id"])
        members = [row for row in lines if row.get("QuoteLineGroupId") == previous]
        if len(members) != 1 or members[0]["Product2Id"] != plan.lines[lid]["Product2Id"]:
            raise WriteRejected("Generated group member does not match the source segment")
        _patch_generated(journal, members[0]["Id"], plan.lines[lid], group=True)
        line_ids[lid] = members[0]["Id"]


def verify_plan(sf, quote_id: str, plan: QuotePlan) -> None:
    where = f"QuoteId IN {soql_in([quote_id])}"
    fields = set().union(*(row.keys() for row in plan.lines.values())) - {"Quote.Legacy_Quote__c"}
    fields.add("Legacy_Quote_Line__c")
    fields.add("QuoteLineGroupId")
    if plan.ramps:
        fields.update(("RampIdentifier", "SegmentIdentifier"))
    observed = _read_lines(sf, quote_id, fields)
    by_legacy = {line.get("Legacy_Quote_Line__c"): line for line in observed}
    if len(observed) != len(plan.lines) or set(by_legacy) != set(plan.lines):
        raise WriteRejected("Saved line identities differ from the plan")
    group_ids = {}
    for lid, expected in plan.lines.items():
        row = by_legacy[lid]
        # Phase 36 (D-154): custom-mapped fields are written but never compared
        if differences := _differences(expected, row, {"Quote.Legacy_Quote__c"} | plan.custom_fields("QuoteLineItem")):
            raise WriteRejected(f"Line {lid} readback differs in {', '.join(differences)}")
        if lid in plan.line_groups:
            gid = plan.line_groups[lid]
            target = row.get("QuoteLineGroupId")
            if not target or group_ids.setdefault(gid, target) != target:
                raise WriteRejected(f"Line {lid} group membership differs from the plan")
        elif row.get("QuoteLineGroupId"):
            raise WriteRejected(f"Line {lid} has an unexpected group")
    if plan.groups:
        fields = set().union(*(row.keys() for row in plan.groups.values()))
        group_ramps = [ramp for ramp in plan.ramps if ramp.group_ids]
        if group_ramps:
            fields.update(("Type", "ParentQuoteLineGroupId"))
        groups = {row["Id"]: row for row in _scoped(sf, "QuoteLineGroup", fields, where)}
        if set(group_ids) != set(plan.groups) or len(set(group_ids.values())) != len(plan.groups) or not set(group_ids.values()) <= set(groups):
            raise WriteRejected("Saved group identities differ from the plan")
        parents = set()
        for ramp in group_ramps:
            members = {groups[group_ids[gid]].get("ParentQuoteLineGroupId") for gid in ramp.group_ids}
            if len(members) != 1:
                raise WriteRejected("Ramp segments do not share their own schedule parent")
            parent = members.pop()
            if (not parent or parent in parents
                    or groups.get(parent, {}).get("Type") != "RampScheduleGroup"
                    or groups[parent].get("ParentQuoteLineGroupId")):
                raise WriteRejected("RCA did not preserve independent ramp schedule parents")
            parents.add(parent)
        if set(groups) != set(group_ids.values()) | parents:
            raise WriteRejected("RCA saved unexpected groups or ramp schedules")
        for gid, expected in plan.groups.items():
            if differences := _differences(expected, groups[group_ids[gid]]):
                raise WriteRejected(f"Group {gid} readback differs in {', '.join(differences)}")
    ramp_ids = set()
    for ramp in plan.ramps:
        members = [by_legacy[lid] for lid in ramp.line_ids]
        identities = {row.get("RampIdentifier") for row in members}
        segments = {row.get("SegmentIdentifier") for row in members}
        if len(identities) != 1 or None in identities or identities & ramp_ids or len(segments) != len(members) or None in segments:
            raise WriteRejected("Saved ramp identities or segment membership differ from the plan")
        ramp_ids.update(identities)

    ids = {lid: row["Id"] for lid, row in by_legacy.items()}
    if plan.relationships:
        expected = {_relationship(child, data, ids)["AssociatedQuoteLineId"]: _relationship(child, data, ids)
                    for child, data in plan.relationships.items()}
        parents = [row["MainQuoteLineId"] for row in expected.values()]
        saved = _scoped(sf, "QuoteLineRelationship", next(iter(expected.values())),
                        f"MainQuoteLineId IN {soql_in(parents)}")
        if len(saved) != len(expected) or any(
            row["AssociatedQuoteLineId"] not in expected
            or _differences(expected[row["AssociatedQuoteLineId"]], row) for row in saved
        ):
            raise WriteRejected("Saved bundle relationships differ from the plan")
    if plan.attributes:
        expected = _attribute_rows(plan, ids)
        saved = _scoped(sf, "QuoteLineItemAttribute", set().union(*(row.keys() for row in expected)),
                        f"QuoteLineItemId IN {soql_in(ids.values())}")
        by_key = {(r["QuoteLineItemId"], r["AttributeDefinitionId"]): r for r in saved}
        if len(saved) != len(expected) or any(
            _differences(row, by_key.get((row["QuoteLineItemId"], row["AttributeDefinitionId"]), {})) for row in expected
        ):
            raise WriteRejected("Saved line attributes differ from the plan")


def _relationship(child: str, row: dict, ids: dict) -> dict:
    return {**row, "AssociatedQuoteLineId": ids[child], "MainQuoteLineId": ids[row["MainQuoteLineId"]],
            "RootQuoteLineId": ids[row["RootQuoteLineId"]]}


def _attribute_rows(plan: QuotePlan, ids: dict) -> list[dict]:
    return [{"QuoteLineItemId": ids[lid], **row} for lid, values in plan.attributes.items() for row in values]


def _match_ramped_bundle(sf, quote_id: str, plan: QuotePlan, segment_count: int, *, verify_values: bool = False) -> dict[str, str]:
    where = f"QuoteId IN {soql_in([quote_id])}"
    groups = _scoped(sf, "QuoteLineGroup", ["Type", "ParentQuoteLineGroupId", "StartDate", "EndDate",
                                          "IsRamped", "SegmentType"], where)
    schedules = [row for row in groups if row.get("Type") == "RampScheduleGroup" and not row.get("ParentQuoteLineGroupId")]
    if len(schedules) != 1 or len(groups) != segment_count + 1:
        raise WriteRejected("RCA did not save exactly one bundle schedule and the expected segments")
    group_dates = {(row["StartDate"], row["EndDate"]): row["Id"] for row in groups
                   if row.get("ParentQuoteLineGroupId") == schedules[0]["Id"] and row.get("IsRamped")
                   and row.get("Type") == "CPQQuoteGroup" and row.get("SegmentType") == "Yearly"}
    if len(group_dates) != segment_count:
        raise WriteRejected("Bundle segment membership or dates are ambiguous")
    fields = set().union(*(row.keys() for row in plan.lines.values())) - {"Quote.Legacy_Quote__c"}
    fields.update(("Legacy_Quote_Line__c", "QuoteLineGroupId", "RampIdentifier", "SegmentIdentifier"))
    lines = _read_lines(sf, quote_id, fields)
    count = sum(len(keys) for keys in plan.bundle_segments[:segment_count])
    if len(lines) != count:
        raise WriteRejected("RCA saved a missing or duplicate ramped bundle line")
    actual = {(row["QuoteLineGroupId"], row["Product2Id"]): row for row in lines}
    ids, seen_segments, ramp_ids = {}, set(), {}
    for keys in plan.bundle_segments[:segment_count]:
        for key in keys:
            expected = plan.lines[key]
            bounds = (expected["StartDate"], expected["EndDate"])
            row = actual.get((group_dates.get(bounds), expected["Product2Id"]))
            if not row or (row["StartDate"], row["EndDate"]) != bounds:
                raise WriteRejected(f"RCA bundle line {key} is missing or in the wrong segment")
            product = expected["Product2Id"]
            ramp, segment = row.get("RampIdentifier"), row.get("SegmentIdentifier")
            if not ramp or not segment or segment in seen_segments or ramp_ids.setdefault(product, ramp) != ramp:
                raise WriteRejected(f"Native ramp identity differs across the schedule for {key}")
            seen_segments.add(segment)
            if verify_values:
                wanted = {**expected, "Legacy_Quote_Line__c": expected.get("Legacy_Quote_Line__c")}
                if diff := _differences(wanted, row, {"Quote.Legacy_Quote__c"} | plan.custom_fields("QuoteLineItem")):
                    raise WriteRejected(f"Bundle line {key} readback differs in {', '.join(diff)}")
            ids[key] = row["Id"]
    if len(set(ramp_ids.values())) != len(ramp_ids) or len(set(ids.values())) != count:
        raise WriteRejected("RCA saved duplicate bundle ramp or line identities")
    expected_links = {}
    for key in ids.keys() & plan.relationships.keys():
        link = _relationship(key, plan.relationships[key], ids)
        expected_links[link["AssociatedQuoteLineId"]] = link
    in_scope = soql_in(ids.values())
    links = _scoped(sf, "QuoteLineRelationship", next(iter(expected_links.values())),
                    f"MainQuoteLineId IN {in_scope} OR AssociatedQuoteLineId IN {in_scope}")
    if len(links) != len(expected_links) or {row["AssociatedQuoteLineId"] for row in links} != set(expected_links) or any(
            _differences(expected_links[row["AssociatedQuoteLineId"]], row) for row in links):
        raise WriteRejected("Ramped bundle relationships differ from the segment-local option paths")
    return ids


def _load_ramped_bundle(journal, quote_id: str, plan: QuotePlan) -> dict[str, str]:
    schedule, = _create(journal, "QuoteLineGroup", [{"QuoteId": quote_id, "Name": "Bundle ramp schedule",
                                                    "Type": "RampScheduleGroup"}])
    first = plan.bundle_segments[0]
    bounds = plan.groups[plan.line_groups[first[0]]]
    group, = _create(journal, "QuoteLineGroup", [{"QuoteId": quote_id, "Name": bounds["Name"], "ParentQuoteLineGroupId": schedule}])
    ids = dict(zip(first, _create(journal, "QuoteLineItem", [
        {"QuoteId": quote_id, "QuoteLineGroupId": group,
         **{field: value for field, value in plan.lines[key].items()
            if field not in {"Quote.Legacy_Quote__c", "Legacy_Quote_Line__c"}}}
        for key in first]), strict=True))
    _create(journal, "QuoteLineRelationship", [_relationship(key, plan.relationships[key], ids)
                                               for key in first if key in plan.relationships])
    journal.native("start bundle ramp", lambda: rca.start_group_ramp(journal.sf, quote_id, group,
                                                                     bounds["StartDate"], bounds["EndDate"]))
    ids = _match_ramped_bundle(journal.sf, quote_id, plan, 1)
    for index, keys in enumerate(plan.bundle_segments[1:], start=2):
        journal.native("clone bundle ramp segment", lambda: rca.clone_group_segment(journal.sf, quote_id, group))
        ids = _match_ramped_bundle(journal.sf, quote_id, plan, index)
        row, = _scoped(journal.sf, "QuoteLineItem", ["QuoteLineGroupId"], f"Id IN {soql_in([ids[keys[0]]])}")
        group = row["QuoteLineGroupId"]
        _patch(journal, "QuoteLineGroup", [{"Id": group, "Name": plan.groups[plan.line_groups[keys[0]]]["Name"]}])
    fields_to_skip = {"Quote.Legacy_Quote__c", "Product2Id", "PricebookEntryId"}
    _patch(journal, "QuoteLineItem", [{"Id": target, **{field: value for field, value in plan.lines[key].items()
                                                      if field not in fields_to_skip}}
                                     for key, target in ids.items()])
    return _match_ramped_bundle(journal.sf, quote_id, plan, len(plan.bundle_segments), verify_values=True)


def _find_quote(sf, source_id: str) -> dict | None:
    rows = _scoped(sf, "Quote", ["IsMigrated__c", "Migration_Job__c"],
                   f"Legacy_Quote__c IN {soql_in([source_id])}")
    return rows[0] if rows else None


def _restore_header(journal, quote_id: str, header: dict, ignored=()) -> None:
    rows = _scoped(journal.sf, "Quote", header, f"Id IN {soql_in([quote_id])}")
    if not rows:
        raise WriteRejected("Saved quote is not readable")
    differences = _differences(header, rows[0], ignored)
    if differences:
        _patch(journal, "Quote", [{"Id": quote_id, **{key: header[key] for key in differences}}])
        rows = _scoped(journal.sf, "Quote", header, f"Id IN {soql_in([quote_id])}")
        if not rows or _differences(header, rows[0], ignored):
            raise WriteRejected(f"Quote fields differ after readback: {', '.join(differences)}")


def _delete(bulk, journal, source_id: str, quote_id: str) -> None:
    journal.bulk(bulk, "Quote", "delete", [{"Id": quote_id}], "Id")
    if _find_quote(bulk.sf, source_id):
        raise WriteRejected("RCA quote still exists after compensation")


def load_plan(bulk: BulkClient, plan: QuotePlan, job: dict, query_jobs: list[str]) -> LoadOutcome:
    sf, source_id = bulk.sf, plan.header["Legacy_Quote__c"]
    outcome = LoadOutcome()
    journal = WriteJournal(sf, job["Id"], query_jobs, job.get("Bulk_Job_Ids__c"))
    saved_snapshot = job.get("Mapping_Snapshot__c")
    snapshot = plan.snapshot()
    if plan.bundle_segments and len(plan.snapshot(dict.fromkeys(plan.lines, "0" * 18))) > status.MAX_SNAPSHOT:
        return LoadOutcome(False, error_code=codes.QUOTE_DATA_NOT_RECONCILABLE,
                           errors=["Bundle ramp lineage exceeds migration tracking capacity"])
    owned = False
    completed = False
    try:
        current = _find_quote(sf, source_id)
        if current:
            outcome.rca_quote_id = current["Id"]
            owned = current.get("Migration_Job__c") == job["Id"]
            if not owned:
                outcome.error_code = codes.ALREADY_MIGRATED
                outcome.errors.append("Existing quote is owned by a different migration job")
                outcome.rca_quote_id = None
                return outcome
            completed = boolean(current.get("IsMigrated__c"))
        had_pending_write = bool(journal.data.get("pending"))
        if journal.settling(bulk):
            outcome.error_code = codes.LOAD_STATE_UNKNOWN
            outcome.errors.append("Previous write has not been confirmed. No automatic retry was issued.")
            return outcome
        confirmed = _find_quote(sf, source_id) if had_pending_write else current
        if confirmed != current:
            outcome.rca_quote_id = confirmed["Id"] if confirmed and confirmed.get("Migration_Job__c") == job["Id"] else None
            outcome.error_code = codes.LOAD_STATE_UNKNOWN
            outcome.errors.append("Target changed while settling a previous operation. Recheck before continuing.")
            return outcome
        if current and completed:
            if plan.bundle_segments:
                matched = _match_ramped_bundle(sf, current["Id"], plan, len(plan.bundle_segments), verify_values=True)
                snapshot = plan.snapshot(matched)
            if saved_snapshot != snapshot:
                outcome.error_code = codes.ALREADY_MIGRATED
                outcome.errors.append("Completed quote has a different baseline")
                return outcome
            if not plan.bundle_segments:
                verify_plan(sf, current["Id"], plan)
            return LoadOutcome(True, current["Id"], len(plan.lines))
        if current:
            if not journal.recorded or not saved_snapshot:
                outcome.error_code = codes.LOAD_STATE_UNKNOWN
                outcome.errors.append("Incomplete quote has no Phase 19 recovery history")
                return outcome
            _delete(bulk, journal, source_id, current["Id"])
            outcome.rca_quote_id = None
        elif saved_snapshot and not journal.recorded and saved_snapshot.lstrip().startswith('{"price"'):
            outcome.error_code = codes.LOAD_STATE_UNKNOWN
            outcome.errors.append("Previous Phase 19 attempt has no usable write journal")
            return outcome
        status.update_jobs(sf, [{"Id": job["Id"], "Mapping_Snapshot__c": snapshot}])
        journal.record(None)
        # Build in Draft, then restore the approved source status after the line graph is complete.
        first_header = {**plan.header, "Status": "Draft"}
        qid = journal.bulk(bulk, "Quote", "upsert", [first_header], "Legacy_Quote__c", "Legacy_Quote__c")[source_id]
        outcome.rca_quote_id = qid
        owned = True
        if plan.bundle_segments:
            matched = _load_ramped_bundle(journal, qid, plan)
            _restore_header(journal, qid, plan.header, plan.custom_fields("Quote"))
            status.update_jobs(sf, [{"Id": job["Id"], "Mapping_Snapshot__c": plan.snapshot(matched)}])
            journal.bulk(bulk, "Quote", "update", [{"Id": qid, "IsMigrated__c": "true"}], "Id")
            return LoadOutcome(True, qid, len(plan.lines))
        cloned_groups = {gid for ramp in plan.ramps for gid in ramp.group_ids[1:]}
        selected_groups = [gid for gid in plan.groups if gid not in cloned_groups]
        group_ramps = [ramp for ramp in plan.ramps if ramp.group_ids]
        parent_ids = _create(journal, "QuoteLineGroup", [
            {"QuoteId": qid, "Name": f"Ramp schedule {i}", "Type": "RampScheduleGroup"}
            for i in range(1, len(group_ramps) + 1)
        ])
        parent_by_group = {ramp.group_ids[0]: parent for ramp, parent in zip(group_ramps, parent_ids, strict=True)}
        group_ids = dict(zip(selected_groups, _create(journal, "QuoteLineGroup",
                          [{"QuoteId": qid, **plan.groups[gid],
                            **({"ParentQuoteLineGroupId": parent_by_group[gid]} if gid in parent_by_group else {})}
                           for gid in selected_groups]), strict=True))
        generated_lines = {lid for ramp in plan.ramps for lid in ramp.line_ids[1:]}
        anchors = {ramp.line_ids[0]: ramp for ramp in plan.ramps if not ramp.group_ids}
        line_rows = []
        for lid, desired in plan.lines.items():
            if lid in generated_lines:
                continue
            row = dict(desired)
            if lid in plan.line_groups:
                row["QuoteLineGroupId"] = group_ids[plan.line_groups[lid]]
            if lid in anchors:
                ramp = anchors[lid]
                row["EndDate"] = plan.lines[ramp.line_ids[-1]]["EndDate"]
            line_rows.append(row)
        line_ids = journal.bulk(bulk, "QuoteLineItem", "upsert", line_rows, "Legacy_Quote_Line__c", "Legacy_Quote_Line__c")
        for ramp in plan.ramps:
            _load_ramp(journal, qid, ramp, plan, line_ids, group_ids)
        _create(journal, "QuoteLineRelationship", [_relationship(lid, row, line_ids) for lid, row in plan.relationships.items()])
        _create(journal, "QuoteLineItemAttribute", _attribute_rows(plan, line_ids))
        verify_plan(sf, qid, plan)
        _restore_header(journal, qid, plan.header, plan.custom_fields("Quote"))
        journal.bulk(bulk, "Quote", "update", [{"Id": qid, "IsMigrated__c": "true"}], "Id")
        outcome.ok, outcome.line_count = True, len(plan.lines)
    except Exception as exc:
        log.warning("Phase 19 quote %s failed at %s", source_id, type(exc).__name__)
        outcome.error_code = codes.SF_LOAD_ERROR
        outcome.errors.append(str(exc) if isinstance(exc, (WriteRejected, ValueError)) else type(exc).__name__)
        try:
            current = _find_quote(sf, source_id)
            if current and current.get("Migration_Job__c") == job["Id"]:
                owned, outcome.rca_quote_id = True, current["Id"]
                completed = boolean(current.get("IsMigrated__c"))
            if journal.settling(bulk):
                outcome.error_code = codes.LOAD_STATE_UNKNOWN
                outcome.errors.append("Write result is unconfirmed. Quote requires verification before retry.")
            elif owned and current and not completed:
                _delete(bulk, journal, source_id, current["Id"])
                outcome.errors.append("Partial quote deleted")
                outcome.rca_quote_id = None
        except Exception as cleanup_error:
            outcome.error_code = codes.COMPENSATION_FAILED
            outcome.errors.append(f"Cleanup could not be verified ({type(cleanup_error).__name__})")
    return outcome
