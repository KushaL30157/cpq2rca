"""Target catalog resolution (I/O) and the pure ContractPlan for a contract's ORIGINAL order (first release, D-116).

Price basis (Phase 24 recipe, D-128): each RCA line gets UnitPrice = the CPQ booked price per RCA pricing term, so that
UnitPrice x Quantity x PricingTermCount = the CPQ line total exactly. A term that is not a whole number of RCA pricing
terms (partial term, D-109) is blocked rather than repriced.
"""
import hashlib
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_DOWN, Decimal

from app.contracts import codes
from app.contracts.discover import Discovery
from app.contracts.lineage import AmendmentEvent
from app.contracts.soql import lit, query_in
from app.contracts.validate import Blocker, mdq_series
from app.sf import rest
from app.sf.auth import SalesforceClient

MONTHS_PER_TERM = {"Annual": 12, "Months": 1, "Monthly": 1, "Quarterly": 3, "Semi-Annual": 6}
BILLING_FREQUENCY = {"Annual": "Annual", "Months": "Monthly", "Monthly": "Monthly", "Quarterly": "Quarterly", "Semi-Annual": "Semi-Annual"}
ADDRESS_FIELDS = ("BillingStreet", "BillingCity", "BillingState", "BillingPostalCode", "BillingCountry",
                  "ShippingStreet", "ShippingCity", "ShippingState", "ShippingPostalCode", "ShippingCountry", "ShipToContactId")


@dataclass
class Catalog:
    products: dict[str, dict] = field(default_factory=dict)      # CPQ Product2Id -> {id, code, psm, psmName, modelType, termUnit, pbe}
    components: dict[tuple[str, str], dict] = field(default_factory=dict)   # (RCA parent, RCA child) -> ProductRelatedComponent


@dataclass
class ContractPlan:
    contract: dict
    order: dict
    lines: list[dict]                 # each: {"source": cpq line Id, "record": OrderItem fields, "expectedTotal": Decimal, "code": str}
    relationships: list[dict]         # each: {"parent": cpq line Id, "child": ..., "root": ..., "record": fields}

    def snapshot(self) -> dict:
        return {"version": 1, "contract": self.contract, "order": self.order,
                "lines": [{**ln, "expectedTotal": str(ln["expectedTotal"])} for ln in self.lines],
                "relationships": self.relationships}


def resolve_catalog(sf: SalesforceClient, d: Discovery) -> Catalog:
    original = d.original_order
    lines = d.lines            # original AND amendment lines (Phase 30: amendments can add new products)
    cat = Catalog()
    rca = query_in(sf, "SELECT Id, ProductCode, Legacy_CPQ_Product__c, CanRamp, Type FROM Product2 WHERE IsActive = true "
                       "AND Legacy_CPQ_Product__c IN {ids}",
                   [line["Product2Id"] for line in lines])
    by_cpq: dict[str, list[dict]] = {}
    for p in rca:
        by_cpq.setdefault(p["Legacy_CPQ_Product__c"], []).append(p)
    rca_ids = [p["Id"] for p in rca]
    psmo = {o["Product2Id"]: o for o in query_in(sf, (
        "SELECT Product2Id, ProductSellingModelId, ProductSellingModel.Name, ProductSellingModel.SellingModelType, "
        "ProductSellingModel.PricingTermUnit FROM ProductSellingModelOption WHERE IsDefault = true AND Product2Id IN {ids}"), rca_ids)}
    pbes = query_in(sf, ("SELECT Id, Product2Id, ProductSellingModelId FROM PricebookEntry WHERE IsActive = true "
                         f"AND Pricebook2Id = '{lit(original['Pricebook2Id'])}' AND CurrencyIsoCode = '{lit(original['CurrencyIsoCode'])}' "
                         "AND Product2Id IN {ids}"), rca_ids)
    for cpq_id, targets in by_cpq.items():
        if len(targets) != 1 or targets[0]["Id"] not in psmo:
            continue
        t, o = targets[0], psmo[targets[0]["Id"]]
        model = o["ProductSellingModel"]
        entries = [e for e in pbes if e["Product2Id"] == t["Id"] and e["ProductSellingModelId"] == o["ProductSellingModelId"]]
        cat.products[cpq_id] = {"id": t["Id"], "code": t["ProductCode"], "canRamp": t.get("CanRamp"), "isBundle": t.get("Type") == "Bundle",
                                "psm": o["ProductSellingModelId"], "psmName": model["Name"],
                                "modelType": model["SellingModelType"], "termUnit": model.get("PricingTermUnit"),
                                "pbe": entries[0]["Id"] if len(entries) == 1 else None}
    for prc in query_in(sf, ("SELECT Id, ParentProductId, ChildProductId, ProductRelationshipTypeId, DoesBundlePriceIncludeChild, "
                             "QuantityScaleMethod FROM ProductRelatedComponent WHERE ParentProductId IN {ids}"), rca_ids):
        cat.components[(prc["ParentProductId"], prc["ChildProductId"])] = prc
    return cat


def build_plan(d: Discovery, cat: Catalog, job_id: str | None = None,
               default_bill_to: str | None = None) -> tuple[ContractPlan | None, list[Blocker]]:
    c, o = d.contract, d.original_order
    blockers: list[Blocker] = []
    lines: list[dict] = []
    for src in d.lines_of(o["Id"]):
        code = (src.get("Product2") or {}).get("ProductCode")
        target = cat.products.get(src["Product2Id"])
        if not target or not target["pbe"]:
            blockers.append((codes.UNMAPPED_PRODUCT, f"{code}: no unique active RCA product, default selling model and price book entry"))
            continue
        cpq_unit, total = Decimal(str(src["UnitPrice"])), Decimal(str(src["TotalPrice"]))
        record = {"Product2Id": target["id"], "PricebookEntryId": target["pbe"], "Quantity": src["Quantity"],
                  "ServiceDate": src["ServiceDate"], "Legacy_CPQ_Order_Item__c": src["Id"]}
        if target["modelType"] == "OneTime":
            record["UnitPrice"] = float(cpq_unit)
        else:
            per_term = MONTHS_PER_TERM.get(target["termUnit"] or "")
            months = _whole_months(src["ServiceDate"], src.get("EndDate"))
            if not per_term or months is None or months % per_term:
                blockers.append((codes.PARTIAL_TERM_NOT_SUPPORTED,
                                 f"{code}: {src['ServiceDate']}..{src.get('EndDate')} is not a whole number of {target['psmName']} terms (D-109)"))
                continue
            terms = months // per_term
            unit = cpq_unit / terms
            if unit.quantize(Decimal("0.01")) != unit:
                blockers.append((codes.PRICE_MISMATCH, f"{code}: {cpq_unit} over {terms} terms is not a whole cent per term"))
                continue
            record.update(UnitPrice=float(unit), EndDate=src["EndDate"], PricingTermCount=terms,
                          BillingFrequency2=BILLING_FREQUENCY[target["termUnit"]], PeriodBoundary="Anniversary")
        lines.append({"source": src["Id"], "code": target["code"], "rcaProduct": target["id"], "record": record, "expectedTotal": total,
                      "parent": src.get("SBQQ__RequiredBy__c")})
    if not blockers:
        lines, ramp_blockers = _apply_ramps(d, cat, lines)
        blockers += ramp_blockers
    by_source = {ln["source"]: ln for ln in lines}
    relationships = []
    for ln in lines:
        if not ln["parent"]:
            continue
        parent = by_source.get(ln["parent"])
        prc = parent and cat.components.get((parent["rcaProduct"], ln["rcaProduct"]))
        if not prc:
            blockers.append((codes.UNMAPPED_BUNDLE_COMPONENT, f"No catalog component {parent and parent['code']} -> {ln['code']}"))
            continue
        root = ln
        while root["parent"] and root["parent"] in by_source:
            root = by_source[root["parent"]]
        relationships.append({"parent": parent["source"], "child": ln["source"], "root": root["source"], "record": {
            "ProductRelatedComponentId": prc["Id"], "ProductRelationshipTypeId": prc["ProductRelationshipTypeId"],
            "AssociatedOrderItemPricing": "IncludedInBundlePrice" if prc["DoesBundlePriceIncludeChild"] else "NotIncludedInBundlePrice",
            "AssociatedQuantScaleMethod": prc["QuantityScaleMethod"]}})
    bill_to = o.get("BillToContactId") or d.primary_contact or default_bill_to
    if not bill_to:
        blockers.append((codes.MISSING_BILL_TO_CONTACT, "No bill-to contact on the CPQ order or its quote, and no default configured "
                                                        "(CONTRACT_DEFAULT_BILL_TO_CONTACT_ID); RCA can't activate the order"))
    if blockers:
        return None, blockers
    contract = {"AccountId": c["AccountId"], "Name": f"Migrated from CPQ contract #{c['ContractNumber']}", "StartDate": c["StartDate"],
                "ContractTerm": c["ContractTerm"], "Status": "Draft", "Legacy_CPQ_Contract__c": c["Id"],
                "Description": f"Created by the CPQ to RCA contract migration from CPQ contract {c['Id']}"}
    order = {"AccountId": c["AccountId"], "Name": f"Migrated from CPQ order #{o['OrderNumber']}", "EffectiveDate": o["EffectiveDate"],
             "Status": "Draft", "Pricebook2Id": o["Pricebook2Id"], "Legacy_CPQ_Order__c": o["Id"],
             "BillToContactId": bill_to,
             **{k: o.get(k) for k in ADDRESS_FIELDS if o.get(k)}, **cpq_links(d, o)}
    if job_id:
        order["Migration_Job__c"] = job_id
    return ContractPlan(contract, order, lines, relationships), []


def cpq_links(d: Discovery, o: dict) -> dict:
    """Phase 39 (D-159): the RCA order points back to the CPQ order and CPQ quote it was migrated from, and to the sales
    deal (the CPQ quote's opportunity). Empty values are left out."""
    quote = next((q for q in d.quotes if q["Id"] == o.get("SBQQ__Quote__c")), {})
    links = {"Migrated_From_CPQ_Order__c": o["Id"], "Migrated_From_CPQ_Quote__c": o.get("SBQQ__Quote__c"),
             "OpportunityId": quote.get("SBQQ__Opportunity2__c")}
    return {k: v for k, v in links.items() if v}


def _rdi(*parts: str) -> str:
    return "RDI" + hashlib.sha1(":".join(parts).encode()).hexdigest()[:12]


def _seg(source: str) -> str:
    return "SEG" + hashlib.sha1(source.encode()).hexdigest()[:12]


def _ramp_fields(rdi: str, source: str, year: int, start: str, end: str) -> dict:
    return {"RampIdentifier": rdi, "SegmentIdentifier": _seg(source), "SegmentType": "Yearly", "SegmentName": f"Year {year}",
            "IsPrimarySegment": year == 1, "ServiceDate": start, "EndDate": end, "PricingTermCount": 1}


def _apply_ramps(d: Discovery, cat: Catalog, lines: list[dict]) -> tuple[list[dict], list[Blocker]]:
    """Phase 31 (D-140): every CPQ MDQ series becomes an RCA ramp schedule. Each segment line keeps its CPQ line and
    gets RampIdentifier (per series) / SegmentIdentifier (per line) / Yearly / "Year n". For a ramped bundle the flat
    parent and flat recurring siblings are repeated per year (RCA group ramp, Phase 20) with the whole-term amount split
    in whole cents, remainder in the last year (D-105); year n of each child relates to year n of the parent.
    Copies beyond year 1 have no legacy key; the loader finds them again by "ramp:<RampIdentifier>:<SegmentName>"."""
    series = mdq_series(d)
    if not series:
        return lines, []
    by_source = {ln["source"]: ln for ln in lines}
    blockers: list[Blocker] = []
    out = list(lines)
    expanded_parents: set[str] = set()
    for key, segs in series.items():
        rdi = _rdi(d.contract_id, key)
        for year, src in enumerate(segs, start=1):
            ln = by_source[src["Id"]]
            if not cat.products[src["Product2Id"]].get("canRamp"):
                blockers.append((codes.RAMP_NOT_ENABLED, f"{ln['code']}: the RCA product can't ramp (CanRamp = false)"))
                break
            ln["record"].update(_ramp_fields(rdi, ln["source"], year, src["ServiceDate"], src["EndDate"]))
            ln["key"] = ln["source"]
        parent_id = segs[0].get("SBQQ__RequiredBy__c")
        if parent_id and parent_id in by_source and parent_id not in expanded_parents:
            expanded_parents.add(parent_id)
            years = [(sg["ServiceDate"], sg["EndDate"]) for sg in segs]
            flat = [by_source[parent_id]] + [x for x in lines if x["parent"] == parent_id and x["source"] not in {sg["Id"] for sg in segs}
                                             and "RampIdentifier" not in x["record"]]
            copies_of: dict[str, list[dict]] = {}
            for ln in flat:
                if ln is not by_source[parent_id] and not cat.products.get(_cpq_product(d, ln["source"]), {}).get("canRamp"):
                    blockers.append((codes.RAMP_NOT_ENABLED, f"{ln['code']}: the RCA product can't ramp (CanRamp = false)"))
                    continue
                qty = Decimal(str(ln["record"]["Quantity"]))
                total = ln["expectedTotal"]
                base = (total / len(years)).quantize(Decimal("0.01"), rounding=ROUND_DOWN)
                amounts = [base] * (len(years) - 1) + [total - base * (len(years) - 1)]
                rdi_flat = _rdi(d.contract_id, ln["source"])
                copies = []
                for year, ((start, end), amount) in enumerate(zip(years, amounts), start=1):
                    unit = amount / qty
                    if unit.quantize(Decimal("0.01")) != unit:
                        blockers.append((codes.MDQ_SEGMENT_NOT_SUPPORTED, f"{ln['code']}: {amount} per year is not a whole cent per unit"))
                        break
                    source = ln["source"] if year == 1 else f"{ln['source']}#{year}"
                    record = {**ln["record"], **_ramp_fields(rdi_flat, source, year, start, end), "UnitPrice": float(unit)}
                    if year > 1:
                        record.pop("Legacy_CPQ_Order_Item__c", None)
                    copies.append({**ln, "source": source, "record": record, "expectedTotal": amount,
                                   "key": source if year == 1 else f"ramp:{rdi_flat}:Year {year}"})
                copies_of[ln["source"]] = copies
            if blockers:
                break
            parent_copies = copies_of.get(parent_id, [])
            for ln_source, copies in copies_of.items():
                out = [x for x in out if x["source"] != ln_source] + copies
                if ln_source != parent_id:
                    for year, c in enumerate(copies):
                        c["parent"] = parent_copies[year]["source"]
                else:
                    for c in copies:
                        c["parent"] = None
            for year, sg in enumerate(segs):
                seg_line = next(x for x in out if x["source"] == sg["Id"])
                seg_line["parent"] = parent_copies[year]["source"] if parent_copies else seg_line["parent"]
    return out, blockers


def _cpq_product(d: Discovery, line_id: str) -> str | None:
    return next((x["Product2Id"] for x in d.lines if x["Id"] == line_id), None)


def _whole_months(start: str, end: str | None) -> int | None:
    """Whole months in [start, end] (CPQ inclusive end), or None if not whole. 2026-01-01..2026-12-31 -> 12."""
    if not end:
        return None
    s, e = date.fromisoformat(start), date.fromisoformat(end) + timedelta(days=1)
    months = (e.year - s.year) * 12 + (e.month - s.month)
    return months if months > 0 and e.day == s.day else None


# ---------- Phase 30: amendment orders ----------

@dataclass
class AmendmentPlan:
    """One RCA change order for one CPQ amendment order. Lines: {"source", "kind" (amend|cancel|add|nochange), "root",
    "code", "record", "expectedTotal" (CPQ booked, Decimal; None for nochange), "parent"}."""
    cpq_order: dict
    order: dict
    lines: list[dict]
    relationships: list[dict]

    def snapshot(self) -> dict:
        return {"cpqOrder": self.cpq_order.get("OrderNumber"), "order": self.order,
                "lines": [{**ln, "expectedTotal": None if ln["expectedTotal"] is None else str(ln["expectedTotal"])} for ln in self.lines],
                "relationships": self.relationships}


def per_term_price(unit: float, start: str, end: str | None, term_unit: str | None) -> Decimal | None:
    """CPQ prorates by month: the price for the line's months -> the price per RCA pricing term (K07: 50 for 6 months -> 100
    per year). None when the line is not a whole number of months."""
    per_term = MONTHS_PER_TERM.get(term_unit or "")
    months = _whole_months(start, end)
    if not per_term or not months:
        return None
    return (Decimal(str(unit)) * per_term / months).quantize(Decimal("0.01"))


def day_based_per_term_price(total: float, qty: float, start: str, end: str, term_unit: str | None) -> Decimal | None:
    """Phase 33: a starting per-term price for a net-new line that isn't whole months. Its exact amount comes from
    CPQ_Net_Total__c, so this only has to be close: CPQ total / qty / (days / days per term)."""
    per_term = MONTHS_PER_TERM.get(term_unit or "")
    days = (date.fromisoformat(end) - date.fromisoformat(start)).days + 1 if end else 0
    if not per_term or not qty or days <= 0:
        return None
    return (Decimal(str(total)) / Decimal(str(qty)) * Decimal(365 * per_term) / 12 / days).quantize(Decimal("0.01"))


PER_UNIT_SCALE = Decimal("1E-10")     # CPQ_Net_Total_Per_Unit__c is Number(18, 10)


def pin_fields(cpq_total, quantity) -> dict:
    """Phase 33 pin of one replayed CPQ line. CPQ_Net_Total__c = the CPQ line total (for the record). CPQ_Net_Total_Per_Unit__c =
    that total / the line quantity (the change): pricing procedure V3 sets each priced part to it x the part's quantity, so a
    line RCA splits into details (a decrease or cancel of an asset that changed more than once, D-148) still sums to CPQ."""
    total = Decimal(str(cpq_total))
    out = {"CPQ_Net_Total__c": float(total.quantize(Decimal("0.01")))}
    if quantity:
        out["CPQ_Net_Total_Per_Unit__c"] = float((total / Decimal(str(quantity))).quantize(PER_UNIT_SCALE))
    return out


def build_amendment_plans(d: Discovery, events: list[AmendmentEvent], cat: Catalog, initial: ContractPlan,
                          job_id: str | None = None, pin_cpq_total: bool = False) -> tuple[list[AmendmentPlan], list[Blocker]]:
    """Pure. Replays the events in order; per entitlement root it keeps the RCA price per term and the latest end date.
    pin_cpq_total (Phase 33, CONTRACT_PIN_CPQ_TOTAL): every amend / cancel / add line carries CPQ_Net_Total__c = the CPQ
    booked line total, and the org pricing procedure (V2) sets the line's net total to it. CPQ prorates by months, RCA by
    days, so without it the replayed amounts differ (D-135). Bundle 'No Change' parents never carry it."""
    unit_of = {ln["source"]: ln["record"]["UnitPrice"] for ln in initial.lines}
    end_of = {ln["source"]: ln["record"].get("EndDate") for ln in initial.lines}
    product_of = {line["Id"]: line["Product2Id"] for line in d.lines}
    qty_of = {ln["source"]: ln["record"]["Quantity"] for ln in initial.lines}
    party = {k: v for k, v in initial.order.items() if k in ADDRESS_FIELDS or k == "BillToContactId"}
    plans, blockers = [], []
    for event in events:
        lines, rels, parents_added = [], [], {}
        for ch in event.changes:
            target = cat.products.get(ch.product)
            if not target or not target["pbe"]:
                blockers.append((codes.UNMAPPED_PRODUCT, f"{ch.code}: no unique active RCA product, default selling model and price book entry"))
                continue
            recurring = target["modelType"] != "OneTime"
            record = {"Product2Id": target["id"], "PricebookEntryId": target["pbe"], "ServiceDate": ch.service,
                      "Legacy_CPQ_Order_Item__c": ch.source}
            if ch.kind == "add":
                if recurring:
                    unit = per_term_price(ch.cpq_unit, ch.service, ch.end, target["termUnit"])
                    if unit is None and pin_cpq_total:
                        unit = day_based_per_term_price(ch.cpq_total, ch.delta, ch.service, ch.end, target["termUnit"])
                    if unit is None:
                        blockers.append((codes.PARTIAL_TERM_NOT_SUPPORTED, f"{ch.code}: {ch.service}..{ch.end} is not whole months"))
                        continue
                    unit_of[ch.root], end_of[ch.root] = float(unit), ch.end
                else:
                    unit_of[ch.root], end_of[ch.root] = ch.cpq_unit, None
                record.update(Quantity=ch.delta)
            else:
                record.update(Quantity=ch.delta, StartQuantity=ch.start_qty)
            record["UnitPrice"] = unit_of[ch.root]
            if recurring:
                record.update(EndDate=end_of.get(ch.root) or ch.end, BillingFrequency2=BILLING_FREQUENCY[target["termUnit"]],
                              PeriodBoundary="Anniversary")
            if pin_cpq_total:
                record.update(pin_fields(ch.cpq_total, ch.delta))
            qty_of[ch.root] = qty_of.get(ch.root, 0) + ch.delta
            lines.append({"source": ch.source, "kind": ch.kind, "root": ch.root, "code": target["code"], "record": record,
                          "expectedTotal": Decimal(str(ch.cpq_total)), "parent": ch.parent})
            if ch.parent and ch.parent not in parents_added:
                parent_target = cat.products.get(product_of.get(ch.parent))
                if not parent_target or not parent_target["pbe"]:
                    blockers.append((codes.UNMAPPED_PRODUCT, f"bundle parent of {ch.code} is not mapped"))
                    continue
                p_record = {"Product2Id": parent_target["id"], "PricebookEntryId": parent_target["pbe"], "Quantity": 0,
                            "StartQuantity": qty_of.get(ch.parent, 0), "UnitPrice": unit_of.get(ch.parent, 0), "ServiceDate": ch.service}
                if parent_target["modelType"] != "OneTime":
                    p_record.update(EndDate=end_of.get(ch.parent), BillingFrequency2=BILLING_FREQUENCY[parent_target["termUnit"]],
                                    PeriodBoundary="Anniversary")
                parents_added[ch.parent] = {"source": f"nochange:{ch.parent}", "kind": "nochange", "root": ch.parent,
                                            "code": parent_target["code"], "record": p_record, "expectedTotal": None, "parent": None}
            if ch.parent:
                prc = cat.components.get((cat.products[product_of[ch.parent]]["id"], target["id"])) if product_of.get(ch.parent) in cat.products else None
                if not prc:
                    blockers.append((codes.UNMAPPED_BUNDLE_COMPONENT, f"No catalog component for {ch.code} under its bundle parent"))
                    continue
                rels.append({"parent": f"nochange:{ch.parent}", "child": ch.source, "root": f"nochange:{ch.parent}", "record": {
                    "ProductRelatedComponentId": prc["Id"], "ProductRelationshipTypeId": prc["ProductRelationshipTypeId"],
                    "AssociatedOrderItemPricing": "IncludedInBundlePrice" if prc["DoesBundlePriceIncludeChild"] else "NotIncludedInBundlePrice",
                    "AssociatedQuantScaleMethod": prc["QuantityScaleMethod"]}})
        o = event.order
        order = {"AccountId": d.contract["AccountId"], "Name": f"Migrated from CPQ amendment order #{o['OrderNumber']}",
                 "EffectiveDate": o["EffectiveDate"], "Status": "Draft", "Pricebook2Id": o["Pricebook2Id"],
                 "Legacy_CPQ_Order__c": o["Id"], **party, **cpq_links(d, o)}
        if job_id:
            order["Migration_Job__c"] = job_id
        plans.append(AmendmentPlan(o, order, list(parents_added.values()) + lines, rels))
    return plans, blockers
