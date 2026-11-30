"""CPQ rows -> RCA Quote / QuoteLineItem CSV rows (spec 6.2, 6.3). Pure functions. Basic version (D-50).
Never sends ProductSellingModelId (comes from the PBE, D-2) or the standard Discount (D-6)."""
import json
from decimal import ROUND_HALF_UP, Decimal

from app.migration.quote_plan import PriceBaseline, QuotePlan
from app.migration.validate import CPQ_BILLING_FREQUENCIES, QuoteCheck, ResolvedLine, _term
from app.migration.values import add_months_minus_day, boolean, day, fmt, number, text

TWO = Decimal("0.01")
SUBSCRIPTION_TYPES = {"TermDefined", "Evergreen"}


def line_values(r: ResolvedLine, quote: dict) -> tuple[dict, Decimal]:
    """Returns (QuoteLineItem row, line adjustment)."""
    ln = r.line
    qty = number(ln.get("SBQQ__Quantity__c"))
    net_price = number(ln.get("SBQQ__NetPrice__c"))
    net_total = number(ln.get("SBQQ__NetTotal__c"))

    if qty and qty > 0:
        unit = net_price or Decimal(0)
        final = ((net_total or Decimal(0)) / qty).quantize(TWO, ROUND_HALF_UP)
        adjustment = (net_total or Decimal(0)) - unit * qty
    else:   # fallback, exactly as the current Apex (spec 6.3)
        eff = number(ln.get("SBQQ__EffectiveQuantity__c"))
        qty = eff if eff and eff > 0 else Decimal(1)
        unit = net_price if net_price is not None else (number(ln.get("SBQQ__RegularPrice__c")) or Decimal(0))
        if qty > 1:
            unit = unit / qty
        final, adjustment = unit, Decimal(0)

    start = day(ln.get("SBQQ__EffectiveStartDate__c")) or day(ln.get("SBQQ__StartDate__c"))
    row = {
        "Quote.Legacy_Quote__c": quote["Id"],
        "Legacy_Quote_Line__c": ln["Id"],
        "Product2Id": r.rca_product_id,
        "PricebookEntryId": r.pbe_id,
        "Quantity": fmt(qty),
        "UnitPrice": fmt(unit),
        "CPQ_Final_Price__c": fmt(final),
        "CPQ_Discount__c": fmt(number(ln.get("SBQQ__Discount__c"))),
        "StartDate": start.isoformat() if start else None,
    }

    sub_type = text(ln.get("SBQQ__Product__r.SBQQ__SubscriptionType__c"))
    is_subscription = (r.selling_model_type in SUBSCRIPTION_TYPES) or (
        r.selling_model_type is None and sub_type is not None and sub_type != "One-time")
    if is_subscription:
        term = number(ln.get("SBQQ__SubscriptionTerm__c")) or number(quote.get("SBQQ__SubscriptionTerm__c"))   # D-54
        term_int = int(term) if term and term > 0 else None
        end = day(ln.get("SBQQ__EffectiveEndDate__c")) or day(ln.get("SBQQ__EndDate__c"))
        if end is None and start and term_int:
            end = add_months_minus_day(start, term_int)                                                    # D-53
        row.update({"BillingFrequency": "Annual", "PeriodBoundary": "Anniversary",
                    "EndDate": end.isoformat() if end else None,
                    "SubscriptionTerm": str(term_int) if term_int else None})
    return row, adjustment


def quote_name(quote: dict) -> str:
    name = quote.get("Name") or ""
    if name.startswith("Q-"):
        name = f"Quote for {quote.get('SBQQ__Account__r.Name') or ''} - {name}"
    return name[:80]


def transform_quote(quote: dict, check: QuoteCheck, job_id: str) -> tuple[dict, list[dict]]:
    """Returns (Quote row, QuoteLineItem rows) for a quote that passed validation."""
    lines, total_adjustment = [], Decimal(0)
    for r in check.lines:
        row, adj = line_values(r, quote)
        lines.append(row)
        total_adjustment += adj

    q = lambda f: text(quote.get(f))   # noqa: E731
    header = {
        "Legacy_Quote__c": quote["Id"],
        "Name": quote_name(quote),
        "OpportunityId": q("SBQQ__Opportunity2__c"),
        "Pricebook2Id": check.pricebook_id,
        "CurrencyIsoCode": q("CurrencyIsoCode"),                       # D-3
        "Status": q("SBQQ__Status__c"),
        "ExpirationDate": q("SBQQ__ExpirationDate__c"),
        "ContactId": q("SBQQ__PrimaryContact__c"),
        "Email": q("SBQQ__PrimaryContact__r.Email"),
        "Phone": q("SBQQ__PrimaryContact__r.Phone"),
        "Fax": q("SBQQ__PrimaryContact__r.Fax"),
        "Payment_Term__c": q("SBQQ__PaymentTerms__c"),
        "IsMigrated__c": "false",
        "Migration_Job__c": job_id,
    }
    for side in ("Billing", "Shipping"):
        for part in ("Name", "Street", "City", "State", "PostalCode", "Country"):
            header[f"{side}{part}"] = q(f"SBQQ__{side}{part}__c")
    adj = total_adjustment.quantize(TWO, ROUND_HALF_UP)
    if adj != 0:
        header["Adjustment__c"] = fmt(adj)
    return header, lines


def snapshot(header: dict, lines: list[dict]) -> str:
    """JSON for Migration_Job__c.Mapping_Snapshot__c."""
    return json.dumps({"quote": header, "lines": lines}, indent=1)


def transform_phase19(quote: dict, check: QuoteCheck, job_id: str) -> QuotePlan:
    if check.baseline is None or not check.ok:
        raise ValueError("Phase 19 transformation requires a validated price baseline")
    header, rows = transform_quote(quote, check, job_id)
    # The legacy adjustment aggregates price-basis differences. Phase 19
    # reconciles at the individual line and preserves the calculator's subtotal.
    header.pop("Adjustment__c", None)
    ramp_lines = {line_id for ramp in check.ramps for line_id in ramp.line_ids}
    line_ramp_terms = {line_id: 12 * len(ramp.line_ids) for ramp in check.ramps if not ramp.group_ids
                       for line_id in ramp.line_ids}
    line_groups = {}
    planned_lines = {}
    for resolved, row in zip(check.lines, rows, strict=True):
        line = resolved.line
        lid = line["Id"]
        group_id = text(line.get("SBQQ__Group__c"))
        if group_id:
            line_groups[lid] = group_id
        group = check.groups.get(group_id, {})
        start = day(line.get("SBQQ__EffectiveStartDate__c") or line.get("SBQQ__StartDate__c")
                    or group.get("SBQQ__StartDate__c") or quote.get("SBQQ__StartDate__c"))
        if start and (resolved.selling_model_type != "OneTime" or row.get("StartDate")):
            row["StartDate"] = start.isoformat()
        if resolved.selling_model_type in SUBSCRIPTION_TYPES:
            frequency = text(line.get("SBQQ__BillingFrequency__c") or quote.get("SBQQ__BillingFrequency__c"))
            if frequency:
                row["BillingFrequency"] = CPQ_BILLING_FREQUENCIES[frequency]
        if partial := check.partial_terms.get(lid):
            row.update(StartDate=partial.start.isoformat(), EndDate=partial.end.isoformat(),
                       SubscriptionTerm=str(partial.months) if partial.months is not None else None,
                       UnitPrice=fmt(partial.unit_price))
        elif resolved.selling_model_type == "TermDefined":
            term = int(_term(quote, line, group))
            end = day(line.get("SBQQ__EffectiveEndDate__c") or line.get("SBQQ__EndDate__c")
                      or group.get("SBQQ__EndDate__c") or quote.get("SBQQ__EndDate__c"))
            end = end or (add_months_minus_day(start, term) if start else None)
            # RCA stores the schedule term on each native line ramp segment.
            row["SubscriptionTerm"] = str(line_ramp_terms.get(lid, term))
            row["EndDate"] = end.isoformat() if end else None
        if resolved.selling_model_type == "Evergreen":
            row["SubscriptionTerm"] = None
            row["EndDate"] = text(line.get("SBQQ__EffectiveEndDate__c") or line.get("SBQQ__EndDate__c"))
        if lid in check.unit_prices:
            row["UnitPrice"] = fmt(check.unit_prices[lid])
        if lid in ramp_lines and text(line.get("SBQQ__SegmentLabel__c")):
            row["SegmentName"] = text(line["SBQQ__SegmentLabel__c"])
        planned_lines[lid] = {key: value for key, value in row.items() if value is not None}
    groups = {}
    for gid, group in check.groups.items():
        groups[gid] = {key: value for key, value in {
            "Name": text(group.get("Name")), "StartDate": text(group.get("SBQQ__StartDate__c")),
            "EndDate": text(group.get("SBQQ__EndDate__c")),
            "Discount": fmt(number(group.get("SBQQ__AdditionalDiscountRate__c"))),
        }.items() if value is not None}
    plan = QuotePlan(
        {key: value for key, value in header.items() if value is not None},
        planned_lines, check.baseline, str(quote.get("SBQQ__Type__c") or ""),
        boolean(quote.get("SBQQ__Ordered__c")), check.shape, groups, line_groups,
        check.relationships, check.attributes, check.ramps,
    )
    if check.bundle_periods:
        _expand_bundle(plan, check)
    return plan


def _expand_bundle(plan: QuotePlan, check: QuoteCheck) -> None:
    source_lines, source_relationships = plan.lines, plan.relationships
    plan.lines, plan.relationships = {}, {}
    totals, lineage = {}, {}
    claimed = set()
    for index, period in enumerate(check.bundle_periods, start=1):
        group = f"segment-{index}"
        plan.groups[group] = {"Name": f"Year {index}", "StartDate": period.start, "EndDate": period.end}
        keys = {lid: f"{lid}:{index}" for lid in sorted(period.amounts)}
        plan.bundle_segments.append(list(keys.values()))
        for lid, key in keys.items():
            row = {**source_lines[lid], "StartDate": period.start, "EndDate": period.end,
                   "BillingFrequency": "Annual", "PeriodBoundary": "Anniversary", "SubscriptionTerm": "12",
                   "UnitPrice": fmt(period.unit_prices[lid]), "CPQ_Final_Price__c": fmt(period.unit_prices[lid])}
            if lid in claimed:
                row.pop("Legacy_Quote_Line__c")
            claimed.add(lid)
            plan.lines[key], plan.line_groups[key] = row, group
            totals[key] = period.amounts[lid]
            lineage[key] = {"source": lid, "start": period.start, "end": period.end}
            if lid in source_relationships:
                link = source_relationships[lid]
                plan.relationships[key] = {**link, "MainQuoteLineId": keys[link["MainQuoteLineId"]],
                                           "RootQuoteLineId": keys[link["RootQuoteLineId"]]}
    original = plan.baseline
    plan.baseline = PriceBaseline(original.currency, original.scale, original.subtotal, totals, lineage)
