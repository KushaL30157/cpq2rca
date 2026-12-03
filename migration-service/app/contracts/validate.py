"""Pure validation of a Discovery against the first-release scope (D-116) and the discovery rules (Phase 22).
Returns blockers [(code, message)]; any blocker stops the job before a single target write (D-115)."""
from app.contracts import codes
from app.contracts.discover import Discovery

Blocker = tuple[str, str]


def validate(d: Discovery) -> list[Blocker]:
    c = d.contract
    if c is None:
        return [(codes.DISCOVERY_INCOMPLETE, f"Contract {d.contract_id} not found or not readable")]
    if c.get("Legacy_CPQ_Contract__c"):
        return [(codes.NOT_A_CPQ_CONTRACT, "This is an RCA contract created by the migration")]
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
    committed = [o for o in d.amendment_orders if o["Status"] == "Activated"]
    if committed:
        blockers.append((codes.HAS_AMENDMENTS, "Committed amendment order(s) " + ", ".join(f"#{o['OrderNumber']}" for o in committed)
                         + "; amendment replay comes in Phase 30 (D-111)"))
    order_ids = {original["Id"]} | {o["Id"] for o in d.amendment_orders}
    for line in d.lines:
        owner = line.get("SBQQ__Contract__c")
        if line["OrderId"] == original["Id"] and owner and owner != d.contract_id:
            blockers.append((codes.SHARED_ORDER, f"Order #{original['OrderNumber']} also has a line of contract {owner}"))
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
        if (line.get("SBQQ__QuoteLine__r") or {}).get("SBQQ__SegmentIndex__c") is not None:
            blockers.append((codes.MDQ_NOT_SUPPORTED, f"Line {line['Id']} ({code}) is an MDQ segment"))
        if line.get("SBQQ__Subscription__c") and not line.get("EndDate"):
            blockers.append((codes.EVERGREEN_NOT_SUPPORTED, f"Line {line['Id']} ({code}) is a subscription without an end date"))
        if not line.get("Quantity") or line["Quantity"] <= 0:
            blockers.append((codes.UNRESOLVED_LINE, f"Line {line['Id']} ({code}) has quantity {line.get('Quantity')}"))
    if any(s.get("SBQQ__SegmentIndex__c") is not None for s in d.subscriptions):
        blockers.append((codes.MDQ_NOT_SUPPORTED, "Contract has segmented (MDQ) subscriptions"))
    return _dedupe(blockers)


def _dedupe(blockers: list[Blocker]) -> list[Blocker]:
    seen, out = set(), []
    for b in blockers:
        if b not in seen:
            seen.add(b)
            out.append(b)
    return out
