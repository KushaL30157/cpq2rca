"""Target catalog resolution (I/O) and the pure ContractPlan for a contract's ORIGINAL order (first release, D-116).

Price basis (Phase 24 recipe, D-128): each RCA line gets UnitPrice = the CPQ booked price per RCA pricing term, so that
UnitPrice x Quantity x PricingTermCount = the CPQ line total exactly. A term that is not a whole number of RCA pricing
terms (partial term, D-109) is blocked rather than repriced.
"""
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from app.contracts import codes
from app.contracts.discover import Discovery
from app.contracts.soql import lit, query_in
from app.contracts.validate import Blocker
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
    lines = d.lines_of(original["Id"])
    cat = Catalog()
    rca = query_in(sf, "SELECT Id, ProductCode, Legacy_CPQ_Product__c FROM Product2 WHERE IsActive = true AND Legacy_CPQ_Product__c IN {ids}",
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
        cat.products[cpq_id] = {"id": t["Id"], "code": t["ProductCode"], "psm": o["ProductSellingModelId"], "psmName": model["Name"],
                                "modelType": model["SellingModelType"], "termUnit": model.get("PricingTermUnit"),
                                "pbe": entries[0]["Id"] if len(entries) == 1 else None}
    for prc in query_in(sf, ("SELECT Id, ParentProductId, ChildProductId, ProductRelationshipTypeId, DoesBundlePriceIncludeChild, "
                             "QuantityScaleMethod FROM ProductRelatedComponent WHERE ParentProductId IN {ids}"), rca_ids):
        cat.components[(prc["ParentProductId"], prc["ChildProductId"])] = prc
    return cat


def build_plan(d: Discovery, cat: Catalog, job_id: str | None = None) -> tuple[ContractPlan | None, list[Blocker]]:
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
    if blockers:
        return None, blockers
    contract = {"AccountId": c["AccountId"], "Name": f"Migrated from CPQ contract #{c['ContractNumber']}", "StartDate": c["StartDate"],
                "ContractTerm": c["ContractTerm"], "Status": "Draft", "Legacy_CPQ_Contract__c": c["Id"],
                "Description": f"Created by the CPQ to RCA contract migration from CPQ contract {c['Id']}"}
    order = {"AccountId": c["AccountId"], "Name": f"Migrated from CPQ order #{o['OrderNumber']}", "EffectiveDate": o["EffectiveDate"],
             "Status": "Draft", "Pricebook2Id": o["Pricebook2Id"], "Legacy_CPQ_Order__c": o["Id"],
             "BillToContactId": o.get("BillToContactId") or d.primary_contact,
             **{k: o.get(k) for k in ADDRESS_FIELDS if o.get(k)}}
    if job_id:
        order["Migration_Job__c"] = job_id
    return ContractPlan(contract, order, lines, relationships), []


def _whole_months(start: str, end: str | None) -> int | None:
    """Whole months in [start, end] (CPQ inclusive end), or None if not whole. 2026-01-01..2026-12-31 -> 12."""
    if not end:
        return None
    s, e = date.fromisoformat(start), date.fromisoformat(end) + timedelta(days=1)
    months = (e.year - s.year) * 12 + (e.month - s.month)
    return months if months > 0 and e.day == s.day else None
