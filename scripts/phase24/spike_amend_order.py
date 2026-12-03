"""Phase 24c spike (your decision: direct amendment order): replay a CPQ amendment as a backdated RCA order with an
OrderAction 'Amend' on the migrated asset, shaped like the org's existing RCA amendment order #00000119
(line Quantity = delta, StartQuantity / EndQuantity, annual UnitPrice, RCA prorates by days).
Stages: plan | create | price | activate | verify. State in out/<fixture>_state.json under "amend".

    python scripts/phase24/spike_amend_order.py K07 plan
"""
import json
import sys
import time

from sfapi import OUT, Sf
from spike_initial_sale import FIXTURES, load_source, order_party

fixture, stage = sys.argv[1], sys.argv[2]
sf = Sf(f"spike_{fixture}_amend")
path = OUT / f"{fixture}_state.json"
state = json.loads(path.read_text(encoding="utf-8"))
amend = state.setdefault("amend", {})


def save():
    path.write_text(json.dumps(state, indent=2), encoding="utf-8")


def source_amendment() -> dict:
    """The CPQ amendment order of this fixture and its single line (K07: +5 from 2026-07-01)."""
    src = load_source(sf, FIXTURES[fixture])
    orders = sf.query("SELECT Id, OrderNumber, EffectiveDate, Type FROM Order WHERE SBQQ__Quote__r.SBQQ__MasterContract__c = "
                      f"'{src['contract']['Id']}' AND SBQQ__Quote__r.SBQQ__Type__c = 'Amendment'")
    assert len(orders) == 1, "expected one CPQ amendment order"
    lines = sf.query("SELECT Id, Product2.ProductCode, Quantity, UnitPrice, TotalPrice, ServiceDate, EndDate, SBQQ__ContractAction__c, "
                     f"SBQQ__RevisedOrderProduct__c FROM OrderItem WHERE OrderId = '{orders[0]['Id']}'")
    assert len(lines) == 1, "spike covers a one-line amendment"
    return {"src": src, "order": orders[0], "line": lines[0]}


def target_line(a: dict) -> dict:
    original_target = state["items"][a["line"]["SBQQ__RevisedOrderProduct__c"]]      # REVISES -> our migrated line
    asset = state["verify"]["assets"][0]
    oi = sf.query(f"SELECT Product2Id, PricebookEntryId, UnitPrice, Quantity FROM OrderItem WHERE Id = '{original_target}'")[0]
    start_qty = sf.query(f"SELECT Quantity FROM AssetStatePeriod WHERE AssetId = '{asset}' ORDER BY StartDate DESC LIMIT 1")[0]["Quantity"]
    delta = a["line"]["Quantity"]
    return {"asset": asset, "originalItem": original_target, "product": oi["Product2Id"], "pbe": oi["PricebookEntryId"],
            "unitPrice": oi["UnitPrice"], "quantity": delta, "startQuantity": start_qty, "endQuantity": start_qty + delta,
            "serviceDate": a["line"]["ServiceDate"], "endDate": a["line"]["EndDate"],
            "cpqTotal": a["line"]["TotalPrice"], "cpqUnit": a["line"]["UnitPrice"]}


def post(obj: str, body: dict) -> str:
    r = sf.call("POST", f"sobjects/{obj}", body={k: v for k, v in body.items() if v is not None})
    if r.status_code != 201:
        raise SystemExit(f"STOP: create {obj} failed {r.status_code}: {r.text[:800]}")
    print("created", obj, r.json()["id"])
    return r.json()["id"]


a = source_amendment()
t = target_line(a)
if stage == "plan":
    print("CPQ amendment", a["order"], a["line"])
    print("TARGET", t)
elif stage == "create":
    if "orderId" not in amend:
        amend["orderId"] = post("Order", {"AccountId": a["src"]["contract"]["AccountId"], "ContractId": state["contractId"],
                                          "Name": f"MIGTEST P24 {fixture} amendment from CPQ #{a['order']['OrderNumber']}",
                                          "EffectiveDate": a["order"]["EffectiveDate"], "Status": "Draft",
                                          "Pricebook2Id": a["src"]["order"]["Pricebook2Id"], **order_party(a["src"]["order"])})
        save()
    if "usageId" not in amend:
        amend["usageId"] = post("AppUsageAssignment", {"RecordId": amend["orderId"], "AppUsageType": "RevenueLifecycleManagement"})
        save()
    if "actionId" not in amend:
        amend["actionId"] = post("OrderAction", {"OrderId": amend["orderId"], "Type": "Amend", "SourceAssetId": t["asset"]})
        save()
    if "itemId" not in amend:
        amend["itemId"] = post("OrderItem", {"OrderId": amend["orderId"], "OrderActionId": amend["actionId"], "Product2Id": t["product"],
                                             "PricebookEntryId": t["pbe"], "Quantity": t["quantity"], "UnitPrice": t["unitPrice"],
                                             "StartQuantity": t["startQuantity"],
                                             "ServiceDate": t["serviceDate"], "EndDate": t["endDate"], "BillingFrequency2": "Annual",
                                             "PeriodBoundary": "Anniversary"})
        save()
elif stage == "price":
    body = {"pricingPref": "Force", "catalogRatesPref": "Skip",
            "configurationPref": {"configurationMethod": "Skip", "configurationOptions": {
                "validateProductCatalog": False, "validateAmendRenewCancel": False, "executeConfigurationRules": False,
                "addDefaultConfiguration": False}},
            "graph": {"graphId": "historicalAmend", "records": [
                {"referenceId": "refOrder", "record": {"attributes": {"type": "Order", "method": "PATCH", "id": amend["orderId"]}}}]}}
    r = sf.call("POST", "connect/rev/sales-transaction/actions/place", body=body)
    print("place", r.status_code, r.text[:800])
    for _ in range(30):
        o = sf.query(f"SELECT CalculationStatus, TotalAmount FROM Order WHERE Id = '{amend['orderId']}'")[0]
        if o["CalculationStatus"] in ("CompletedWithTax", "CompletedWithPricing", "CompletedWithoutPricing", "PriceCalculationFailed",
                                      "TaxCalculationFailed", "SaveFailedOrIncomplete"):
            break
        time.sleep(2)
    i = sf.query("SELECT Quantity, StartQuantity, EndQuantity, UnitPrice, NetUnitPrice, PricingTermCount, TotalLineAmount, ServiceDate, "
                 f"EndDate FROM OrderItem WHERE Id = '{amend['itemId']}'")[0]
    print("ORDER", o)
    print("LINE", i)
    print("CPQ booked", {"unit": t["cpqUnit"], "total": t["cpqTotal"]}, "RCA total", i["TotalLineAmount"],
          "difference", None if i["TotalLineAmount"] is None else round(i["TotalLineAmount"] - t["cpqTotal"], 2))
    amend["pricing"] = {"status": o["CalculationStatus"], "rcaTotal": i["TotalLineAmount"], "cpqTotal": t["cpqTotal"],
                        "pricingTermCount": i["PricingTermCount"]}
    save()
elif stage == "activate":
    r = sf.call("PATCH", f"sobjects/Order/{amend['orderId']}", body={"Status": "Activated"})
    print("activate", r.status_code, r.text[:800])
elif stage == "verify":
    asset = t["asset"]
    for x in sf.query(f"SELECT Id, Type, ActionDate, QuantityChange, MrrChange, ProductAmountChange FROM AssetAction WHERE AssetId = '{asset}' ORDER BY ActionDate"):
        src = sf.query(f"SELECT ReferenceEntityItemId, StartDate, EndDate, Quantity, ProductAmount FROM AssetActionSource WHERE AssetActionId = '{x['Id']}'")
        print("ACTION", {k: x.get(k) for k in ("Type", "QuantityChange", "MrrChange", "ProductAmountChange")}, "SOURCE", src and {k: src[0].get(k) for k in ("ReferenceEntityItemId", "StartDate", "EndDate", "Quantity", "ProductAmount")})
    for p in sf.query(f"SELECT StartDate, EndDate, Quantity, Mrr, Amount FROM AssetStatePeriod WHERE AssetId = '{asset}' ORDER BY StartDate"):
        print("PERIOD", {k: p.get(k) for k in ("StartDate", "EndDate", "Quantity", "Mrr", "Amount")})
    print("ASSET", sf.query(f"SELECT CurrentQuantity, CurrentMrr, LifecycleStartDate, LifecycleEndDate FROM Asset WHERE Id = '{asset}'")[0])
    print("ORDER", sf.query(f"SELECT Status, OriginalActionType, CalculationStatus, TotalAmount FROM Order WHERE Id = '{amend['orderId']}'")[0])

