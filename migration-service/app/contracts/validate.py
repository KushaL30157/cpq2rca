"""Pure validation of a Discovery against the first-release scope (D-116) and the discovery rules (Phase 22).
Returns blockers [(code, message)]; any blocker stops the job before a single target write (D-115)."""
from datetime import date, timedelta

from app.contracts import codes
from app.contracts.discover import Discovery

Blocker = tuple[str, str]


def validate(d: Discovery) -> list[Blocker]:
    c = d.contract
    if c is None:
        return [(codes.DISCOVERY_INCOMPLETE, f"Contract {d.contract_id} not found or not readable")]
    if c.get("Legacy_CPQ_Contract__c"):
        return [(codes.NOT_A_CPQ_CONTRACT, "This is an RCA contract created by the migration")]
    if c.get("RCA_Managed__c"):
        return [(codes.ALREADY_MIGRATED, "The contract was migrated in place: it is managed in RCA (D-158)")]
    if not c.get("SBQQ__Quote__c"):
        return [(codes.NOT_A_CPQ_CONTRACT, "Contract has no CPQ quote (SBQQ__Quote__c)")]
    if (c.get("SBQQ__Quote__r") or {}).get("SBQQ__Type__c") == "Renewal":
        return [(codes.RENEWAL_ORIGIN_NOT_SUPPORTED, "The contract was created by a CPQ renewal (B29)")]
    if len(d.original_orders) != 1:
        return [(codes.DISCOVERY_INCOMPLETE, f"Expected 1 original order for the original quote, found {len(d.original_orders)}")]
    original = d.original_order
    if original["Status"] != "Activated":
        return [(codes.DISCOVERY_INCOMPLETE, f"Original order #{original['OrderNumber']} is not Activated")]

    blockers: list[Blocker] = []
    # Phase 30: committed amendments are replayed (D-110/D-136); app/contracts/lineage.py validates them.
    order_ids = {original["Id"]} | {o["Id"] for o in d.amendment_orders}
    numbers = {original["Id"]: original["OrderNumber"], **{o["Id"]: o["OrderNumber"] for o in d.amendment_orders}}
    for line in d.lines:
        owner = line.get("SBQQ__Contract__c")
        if line["OrderId"] in order_ids and owner and owner != d.contract_id:
            blockers.append((codes.SHARED_ORDER, f"Order #{numbers[line['OrderId']]} also has a line of contract {owner}"))
            break
    stray = [line["Id"] for line in d.lines if line["OrderId"] not in order_ids]
    if stray:
        blockers.append((codes.DISCOVERY_INCOMPLETE, f"Contract lines on orders not reached from its quotes: {', '.join(stray[:5])}"))
    line_ids = {line["Id"] for line in d.lines}
    orphans = [s["Name"] for s in d.subscriptions if s.get("SBQQ__OrderProduct__c") not in line_ids]
    if orphans:
        blockers.append((codes.LINEAGE_CONFLICT, f"Subscriptions without a discovered order line: {', '.join(orphans[:5])}"))
    for line in d.lines_of(original["Id"]):
        code = (line.get("Product2") or {}).get("ProductCode")
        if line.get("SBQQ__Subscription__c") and not line.get("EndDate"):
            blockers.append((codes.EVERGREEN_NOT_SUPPORTED, f"Line {line['Id']} ({code}) is a subscription without an end date"))
        if not line.get("Quantity") or line["Quantity"] <= 0:
            blockers.append((codes.UNRESOLVED_LINE, f"Line {line['Id']} ({code}) has quantity {line.get('Quantity')}"))
    blockers += _mdq_rules(d)
    return _dedupe(blockers)


def mdq_series(d: Discovery) -> dict[str, list[dict]]:
    """Phase 31: the original order's MDQ segment lines grouped by SBQQ__SegmentKey__c, each ordered by segment index."""
    series: dict[str, list[dict]] = {}
    for line in d.lines_of(d.original_order["Id"]):
        if line.get("SBQQ__SegmentIndex__c") is not None or line.get("SBQQ__SegmentKey__c"):
            series.setdefault(line.get("SBQQ__SegmentKey__c") or line["Id"], []).append(line)
    for lines in series.values():
        lines.sort(key=lambda x: (x.get("SBQQ__SegmentIndex__c") or 0, x["ServiceDate"]))
    return series


RAMP_AMEND_ACTIONS = {"Quantity Increase", "Quantity Decrease"}


def _mdq_rules(d: Discovery) -> list[Blocker]:
    """D-141 / D-142: whole contiguous years, numbered 1..n, one product per series, flat direct bundle parent only.
    Phase 42 (D-184): committed amendments may change the quantity of existing segments (each CPQ amendment line revises
    one segment line); a new MDQ series added by an amendment stays blocked."""
    out: list[Blocker] = []
    for o in d.amendment_orders:
        if o["Status"] != "Activated":
            continue
        for ln in d.lines_of(o["Id"]):
            if ln.get("SBQQ__SegmentIndex__c") is None and not ln.get("SBQQ__SegmentKey__c"):
                continue
            action = ln.get("SBQQ__ContractAction__c")
            if not ln.get("SBQQ__RevisedOrderProduct__c") or action not in RAMP_AMEND_ACTIONS:
                out.append((codes.MDQ_AMENDMENT_NOT_SUPPORTED,
                            f"Amendment order #{o['OrderNumber']}: MDQ line {ln['Id']} ({action or 'New'}) is not a quantity "
                            "change of an existing ramp segment (D-184)"))
    series = mdq_series(d)
    if not series:
        return out
    by_id = {line["Id"]: line for line in d.lines}
    for key, lines in series.items():
        code = (lines[0].get("Product2") or {}).get("ProductCode")
        if len({ln["Product2Id"] for ln in lines}) > 1:
            out.append((codes.MDQ_SEGMENT_NOT_SUPPORTED, f"Series {key}: different products in one MDQ series"))
        if [ln.get("SBQQ__SegmentIndex__c") for ln in lines] != list(range(1, len(lines) + 1)):
            out.append((codes.MDQ_SEGMENT_NOT_SUPPORTED, f"Series {key} ({code}): segments not numbered 1..{len(lines)}"))
        for prev, ln in zip([None] + lines[:-1], lines):
            if not ln.get("EndDate") or _months(ln["ServiceDate"], ln["EndDate"]) != 12:
                out.append((codes.MDQ_SEGMENT_NOT_SUPPORTED,
                            f"Series {key} ({code}): segment {ln.get('SBQQ__SegmentIndex__c')} {ln['ServiceDate']}..{ln.get('EndDate')} is not a whole year (D-142)"))
            if prev and prev.get("EndDate") and (date.fromisoformat(prev["EndDate"]) + timedelta(days=1)).isoformat() != ln["ServiceDate"]:
                out.append((codes.MDQ_SEGMENT_NOT_SUPPORTED, f"Series {key} ({code}): segments are not contiguous"))
        parent = by_id.get(lines[0].get("SBQQ__RequiredBy__c"))
        if parent:
            # D-143: RCA refuses any ramp line inside a bundle on an order (G3, and spike P42: "The selected bundle line item
            # isn't valid for a ramp deal"). Phase 42 (D-185, your decision): the bundle is FLATTENED (plan.py): parent,
            # MDQ ramp and siblings become standalone lines. Amendments on a flattened bundle are not covered yet.
            if any(o["Status"] == "Activated" for o in d.amendment_orders):
                out.append((codes.RAMPED_BUNDLE_NOT_SUPPORTED,
                            f"Series {key} ({code}) is part of a bundle and the contract has amendments (D-185)"))
            if parent.get("SBQQ__RequiredBy__c") or parent.get("SBQQ__SegmentKey__c"):
                out.append((codes.MDQ_SEGMENT_NOT_SUPPORTED, f"Series {key} ({code}): nested or segmented bundle parent"))
            elif parent["ServiceDate"] != lines[0]["ServiceDate"] or parent.get("EndDate") != lines[-1].get("EndDate"):
                out.append((codes.MDQ_SEGMENT_NOT_SUPPORTED, f"Series {key} ({code}): bundle parent term differs from the MDQ series"))
            for sib in d.lines_of(d.original_order["Id"]):
                if sib.get("SBQQ__RequiredBy__c") == parent["Id"] and not sib.get("SBQQ__SegmentKey__c") and not sib.get("SBQQ__Subscription__c"):
                    out.append((codes.MDQ_SEGMENT_NOT_SUPPORTED, f"Ramped bundle with a one-time component ({(sib.get('Product2') or {}).get('ProductCode')})"))
    return out


def _months(start: str, end: str) -> int | None:
    s, e = date.fromisoformat(start), date.fromisoformat(end) + timedelta(days=1)
    months = (e.year - s.year) * 12 + (e.month - s.month)
    return months if e.day == s.day else None


def _dedupe(blockers: list[Blocker]) -> list[Blocker]:
    seen, out = set(), []
    for b in blockers:
        if b not in seen:
            seen.add(b)
            out.append(b)
    return out
