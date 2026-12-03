"""Phase 24a/24b spike: rebuild one CPQ contract's ORIGINAL order as a backdated RCA initial sale, then let RCA assetize it.

Stages (run one at a time, each is idempotent through out/<fixture>_state.json):
  plan      READ-ONLY. Source lines (original order of the CPQ contract) -> RCA product / selling model / PBE; print payloads
  create    target Contract (Draft) + usage, Draft Order + usage + OrderAction(Add) + OrderItems (+ bundle relationships)
  readback  compare the Draft order with the plan (prices, dates, quantities, calculation status)
  activate  Order Status -> Activated. The org flow RLM_Submit_Order_on_Activation assetizes it (createOrUpdateAssetFromOrder)
  verify    generated AssetAction / AssetActionSource / AssetStatePeriod / Asset vs the source; CPQ side effects

    python scripts/phase24/spike_initial_sale.py K04 plan
"""
import json
import sys
from decimal import Decimal

from sfapi import OUT, Sf

FIXTURES = {"K04": "MIGTEST P23 K04 MIXED", "K05": "MIGTEST P23 K05 BUNDLE-MIXED", "K07": "MIGTEST P23 K07 AMEND-UP",
            "K10": "MIGTEST P23 K10 CANCEL"}
TAG = "MIGTEST P24"


def ids(rows, key="Id"):
    return "('" + "','".join(sorted({r[key] for r in rows if r.get(key)})) + "')"


def load_source(sf: Sf, label: str) -> dict:
    contract = sf.query("SELECT Id, ContractNumber, AccountId, StartDate, EndDate, ContractTerm, SBQQ__Quote__c "
                        f"FROM Contract WHERE SBQQ__Quote__r.SBQQ__BillingName__c = '{label}'")
    assert len(contract) == 1, f"expected 1 contract for {label}, got {len(contract)}"
    c = contract[0]
    order = sf.query("SELECT Id, OrderNumber, EffectiveDate, Pricebook2Id, CurrencyIsoCode, BillingStreet, BillingCity, "
                     "BillingState, BillingPostalCode, BillingCountry, ShippingStreet, ShippingCity, ShippingState, "
                     "ShippingPostalCode, ShippingCountry, BillToContactId, ShipToContactId, SBQQ__Quote__r.SBQQ__PrimaryContact__c FROM Order "
                     f"WHERE SBQQ__Quote__c = '{c['SBQQ__Quote__c']}'")
    assert len(order) == 1, "expected the single original order (R1)"
    items = sf.query("SELECT Id, Product2Id, Product2.ProductCode, Quantity, UnitPrice, TotalPrice, ServiceDate, EndDate, "
                     "SBQQ__RequiredBy__c, SBQQ__Contract__c, SBQQ__QuoteLine__r.SBQQ__ProductOption__c "
                     f"FROM OrderItem WHERE OrderId = '{order[0]['Id']}' ORDER BY SBQQ__QuoteLine__r.SBQQ__Number__c")
    return {"contract": c, "order": order[0], "items": items}


def map_lines(sf: Sf, src: dict) -> list[dict]:
    book = src["order"]["Pricebook2Id"]
    rca = {p["Legacy_CPQ_Product__c"]: p for p in sf.query(
        "SELECT Id, ProductCode, Legacy_CPQ_Product__c FROM Product2 WHERE Legacy_CPQ_Product__c IN " + ids(src["items"], "Product2Id"))}
    psmo = {o["Product2Id"]: o for o in sf.query(
        "SELECT Product2Id, ProductSellingModelId, ProductSellingModel.Name, ProductSellingModel.SellingModelType, "
        "ProductSellingModel.PricingTermUnit FROM ProductSellingModelOption WHERE IsDefault = true AND Product2Id IN "
        + "('" + "','".join(p["Id"] for p in rca.values()) + "')")}
    lines = []
    for i in src["items"]:
        target = rca.get(i["Product2Id"])
        assert target, f"UNMAPPED_PRODUCT {i['Product2']['ProductCode']}"
        model = psmo[target["Id"]]
        pbe = sf.query(f"SELECT Id, UnitPrice FROM PricebookEntry WHERE Product2Id = '{target['Id']}' AND Pricebook2Id = '{book}' "
                       f"AND CurrencyIsoCode = '{src['order']['CurrencyIsoCode']}' AND ProductSellingModelId = '{model['ProductSellingModelId']}' "
                       "AND IsActive = true")
        assert len(pbe) == 1, f"PBE not unique for {target['ProductCode']}"
        one_time = model["ProductSellingModel"]["SellingModelType"] == "OneTime"
        line = {"source": i["Id"], "sourceParent": i["SBQQ__RequiredBy__c"], "code": target["ProductCode"],
                "productId": target["Id"], "psm": model["ProductSellingModel"]["Name"], "pbe": pbe[0]["Id"],
                "quantity": i["Quantity"], "unitPrice": i["UnitPrice"], "total": i["TotalPrice"],
                "serviceDate": i["ServiceDate"], "endDate": None if one_time else i["EndDate"], "oneTime": one_time}
        if not one_time:
            assert model["ProductSellingModel"]["PricingTermUnit"] == "Annual", "spike covers annual terms only"
            line.update(billingFrequency="Annual", periodBoundary="Anniversary", pricingTermCount=1)
        lines.append(line)
    return lines


def create(sf: Sf, src: dict, lines: list[dict], state: dict) -> None:
    c = src["contract"]
    name = f"{TAG} {state['fixture']} from CPQ #{c['ContractNumber']}"
    if "contractId" not in state:
        state["contractId"] = post(sf, "Contract", {"AccountId": c["AccountId"], "Name": name, "StartDate": c["StartDate"],
                                                    "ContractTerm": c["ContractTerm"], "Status": "Draft",
                                                    "Description": f"{TAG} spike. Source CPQ contract {c['Id']}"})
        save(state)
    if "contractUsageId" not in state:
        state["contractUsageId"] = post(sf, "AppUsageAssignment", {"RecordId": state["contractId"], "AppUsageType": "RevenueLifecycleManagement"})
        save(state)
    if "orderId" not in state:
        state["orderId"] = post(sf, "Order", {"AccountId": c["AccountId"], "ContractId": state["contractId"], "Name": name,
                                              "EffectiveDate": src["order"]["EffectiveDate"], "Status": "Draft",
                                              "Pricebook2Id": src["order"]["Pricebook2Id"],
                                              "Description": f"{TAG} spike. Source CPQ order {src['order']['Id']}",
                                              **order_party(src["order"])})
        save(state)
    if "orderUsageId" not in state:
        state["orderUsageId"] = post(sf, "AppUsageAssignment", {"RecordId": state["orderId"], "AppUsageType": "RevenueLifecycleManagement"})
        save(state)
    if "orderActionId" not in state:
        state["orderActionId"] = post(sf, "OrderAction", {"OrderId": state["orderId"], "Type": "Add"})
        save(state)
    items = state.setdefault("items", {})
    for line in lines:
        if line["source"] in items:
            continue
        body = {"OrderId": state["orderId"], "OrderActionId": state["orderActionId"], "Product2Id": line["productId"],
                "PricebookEntryId": line["pbe"], "Quantity": line["quantity"], "UnitPrice": line["unitPrice"],
                "ServiceDate": line["serviceDate"], "EndDate": line["endDate"]}
        for key, field in (("billingFrequency", "BillingFrequency2"), ("periodBoundary", "PeriodBoundary"),
                           ("pricingTermCount", "PricingTermCount")):
            if key in line:
                body[field] = line[key]
        items[line["source"]] = post(sf, "OrderItem", body)
        save(state)
    rels = state.setdefault("relationships", {})
    for line in lines:
        parent = line["sourceParent"]
        if not parent or line["source"] in rels:
            continue
        child_code, parent_code = line["code"], next(x["code"] for x in lines if x["source"] == parent)
        prc = sf.query("SELECT Id, ProductRelationshipTypeId, DoesBundlePriceIncludeChild, QuantityScaleMethod "
                       "FROM ProductRelatedComponent WHERE ParentProduct.ProductCode = "
                       f"'{parent_code}' AND ChildProduct.ProductCode = '{child_code}'")
        assert len(prc) == 1, f"no catalog component {parent_code} -> {child_code}"
        rels[line["source"]] = post(sf, "OrderItemRelationship", {
            "MainOrderItemId": items[parent], "AssociatedOrderItemId": items[line["source"]],
            "ProductRelationshipTypeId": prc[0]["ProductRelationshipTypeId"], "ProductRelatedComponentId": prc[0]["Id"],
            "AssociatedOrderItemPricing": "IncludedInBundlePrice" if prc[0]["DoesBundlePriceIncludeChild"] else "NotIncludedInBundlePrice",
            "AssociatedQuantScaleMethod": prc[0]["QuantityScaleMethod"], "RootOrderItemId": items[root(lines, line)]})
        save(state)


def root(lines: list[dict], line: dict) -> str:
    by_source = {x["source"]: x for x in lines}
    while line["sourceParent"]:
        line = by_source[line["sourceParent"]]
    return line["source"]


def order_party(o: dict) -> dict:
    """Activation needs billing + shipping address and a bill-to contact: copy them from the CPQ order; bill-to falls
    back to the CPQ quote's primary contact (the CPQ order has none)."""
    fields = {k: o.get(k) for k in ("BillingStreet", "BillingCity", "BillingState", "BillingPostalCode", "BillingCountry",
                                     "ShippingStreet", "ShippingCity", "ShippingState", "ShippingPostalCode", "ShippingCountry",
                                     "ShipToContactId")}
    fields["BillToContactId"] = o.get("BillToContactId") or (o.get("SBQQ__Quote__r") or {}).get("SBQQ__PrimaryContact__c")
    return fields


def post(sf: Sf, obj: str, body: dict) -> str:
    r = sf.call("POST", f"sobjects/{obj}", body={k: v for k, v in body.items() if v is not None})
    if r.status_code != 201:
        raise SystemExit(f"STOP: create {obj} failed {r.status_code}: {r.text[:800]}")
    print(f"created {obj} {r.json()['id']}")
    return r.json()["id"]


def readback(sf: Sf, lines: list[dict], state: dict) -> None:
    o = sf.query(f"SELECT FIELDS(STANDARD) FROM Order WHERE Id = '{state['orderId']}'")[0]
    print({k: o.get(k) for k in ("Status", "EffectiveDate", "ContractId", "TotalAmount", "CalculationStatus", "TransactionType")})
    rows = {r["Id"]: r for r in sf.query(f"SELECT FIELDS(STANDARD) FROM OrderItem WHERE OrderId = '{state['orderId']}'")}
    for line in lines:
        r = rows[state["items"][line["source"]]]
        got = {k: r.get(k) for k in ("Quantity", "UnitPrice", "ListPrice", "NetUnitPrice", "TotalPrice", "TotalLineAmount",
                                     "ServiceDate", "EndDate", "ProductSellingModelId", "PricingTermCount", "StartQuantity", "EndQuantity")}
        ok = Decimal(str(r["UnitPrice"])) == Decimal(str(line["unitPrice"])) and r["Quantity"] == line["quantity"] \
            and r["ServiceDate"] == line["serviceDate"] and r.get("EndDate") == line["endDate"]
        print(("OK  " if ok else "DIFF"), line["code"], "source", {k: line[k] for k in ("quantity", "unitPrice", "total", "serviceDate", "endDate")}, "target", got)


def activate(sf: Sf, state: dict) -> None:
    r = sf.call("PATCH", f"sobjects/Order/{state['orderId']}", body={"Status": "Activated"})
    print("activate order", r.status_code, r.text[:800])


def verify(sf: Sf, lines: list[dict], state: dict) -> None:
    item_ids = "('" + "','".join(state["items"].values()) + "')"
    sources = sf.query(f"SELECT FIELDS(STANDARD) FROM AssetActionSource WHERE ReferenceEntityItemId IN {item_ids}")
    actions = sf.query(f"SELECT FIELDS(STANDARD) FROM AssetAction WHERE Id IN {ids(sources, 'AssetActionId')}") if sources else []
    assets = sf.query(f"SELECT FIELDS(STANDARD) FROM Asset WHERE Id IN {ids(actions, 'AssetId')}") if actions else []
    periods = sf.query(f"SELECT FIELDS(STANDARD) FROM AssetStatePeriod WHERE AssetId IN {ids(assets)} ORDER BY StartDate") if assets else []
    rels = sf.query(f"SELECT FIELDS(STANDARD) FROM AssetRelationship WHERE AssetId IN {ids(assets)} OR RelatedAssetId IN {ids(assets)}") if assets else []
    acr = sf.query(f"SELECT FIELDS(STANDARD) FROM AssetContractRelationship WHERE AssetId IN {ids(assets)}") if assets else []
    order = sf.query(f"SELECT Status, ActivatedDate, SBQQ__Contracted__c, SBQQ__Quote__c, OrchestrationSbmsStatus FROM Order WHERE Id = '{state['orderId']}'")[0]
    contract = sf.query(f"SELECT Status, StartDate, EndDate, SBQQ__Quote__c, SBQQ__Order__c FROM Contract WHERE Id = '{state['contractId']}'")[0]
    cpq_subs = sf.query(f"SELECT COUNT() FROM SBQQ__Subscription__c WHERE SBQQ__Contract__c = '{state['contractId']}'") if False else []
    by_item = {s["ReferenceEntityItemId"]: s for s in sources}
    action_by_id = {a["Id"]: a for a in actions}
    for line in lines:
        s = by_item.get(state["items"][line["source"]])
        a = action_by_id.get(s["AssetActionId"]) if s else None
        print(line["code"], "->", "NO ASSET YET" if not s else
              {"asset": a and a["AssetId"], "type": a and a["Type"], "src.start": s["StartDate"], "src.end": s["EndDate"],
               "src.qty": s["Quantity"], "src.amount": s.get("ProductAmount")})
    for a in assets:
        print("ASSET", {k: a.get(k) for k in ("Id", "Name", "LifecycleStartDate", "LifecycleEndDate", "HasLifecycleManagement",
                                              "CurrentQuantity", "CurrentAmount", "CurrentMrr", "ContractId", "AccountId")})
    for p in periods:
        print("PERIOD", {k: p.get(k) for k in ("AssetId", "StartDate", "EndDate", "Quantity", "Amount", "Mrr")})
    for r in rels:
        print("ASSET-REL", {k: r.get(k) for k in ("AssetId", "RelatedAssetId", "RelationshipTypeId", "ProductRelationshipTypeId")})
    for r in acr:
        print("ASSET-CONTRACT", {k: r.get(k) for k in ("AssetId", "ContractId", "StartDate", "EndDate")})
    print("ORDER", order)
    print("CONTRACT", contract)
    state["verify"] = {"assets": [a["Id"] for a in assets], "sources": len(sources), "periods": len(periods),
                       "assetRelationships": len(rels), "assetContract": len(acr)}
    save(state)


def save(state: dict) -> None:
    (OUT / f"{state['fixture']}_state.json").write_text(json.dumps(state, indent=2), encoding="utf-8")


def main() -> None:
    fixture, stage = sys.argv[1], sys.argv[2]
    path = OUT / f"{fixture}_state.json"
    state = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"fixture": fixture}
    sf = Sf(f"spike_{fixture}")
    src = load_source(sf, FIXTURES[fixture])
    lines = map_lines(sf, src)
    if stage == "plan":
        print("SOURCE contract", src["contract"])
        print("SOURCE order", src["order"])
        for line in lines:
            print("LINE", line)
    elif stage == "create":
        create(sf, src, lines, state)
    elif stage == "readback":
        readback(sf, lines, state)
    elif stage == "party":
        r = sf.call("PATCH", f"sobjects/Order/{state['orderId']}", body={k: v for k, v in order_party(src["order"]).items() if v})
        print("order addresses / bill-to", r.status_code, r.text[:500])
    elif stage == "contract":
        r = sf.call("PATCH", f"sobjects/Contract/{state['contractId']}", body={"Status": "Activated"})
        print("activate contract", r.status_code, r.text[:800])
        print(sf.query(f"SELECT Status, StartDate, EndDate, ActivatedDate, SBQQ__RenewalForecast__c, SBQQ__RenewalQuoted__c, "
                       f"SBQQ__Order__c, SBQQ__Quote__c FROM Contract WHERE Id = '{state['contractId']}'")[0])
    elif stage == "activate":
        activate(sf, state)
    elif stage == "verify":
        verify(sf, lines, state)
    else:
        raise SystemExit(f"unknown stage {stage}")


if __name__ == "__main__":
    main()
