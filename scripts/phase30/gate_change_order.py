r"""Phase 30a gates G3-G6: build a Draft RCA change order on an existing migrated RCA contract, price it (Force), and
print the result. Activate with gate_activate.py. Lines (repeatable --line), fields separated by '|':
  amend|<assetId>|<delta>|<startQty>|<unitPrice>|<service>|<end>          OrderAction Amend on the asset
  cancel|<assetId>|<currentQty>|<unitPrice>|<service>|<end>               OrderAction Cancel on the asset
  nochange|<assetId>|<qty>|<unitPrice>|<service>|<end>                    OrderAction No Change (bundle parent)
  add|<productCode>|<qty>|<unitPrice>|<service>|<end or ->                OrderAction Add (new product)
  rel|<parentLineNo>|<childLineNo>                                        OrderItemRelationship between lines (1-based)

    python scripts/phase30/gate_change_order.py <rcaContractId> <effectiveDate> --line ... [--tag G3]
"""
import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "phase24"))
from sfapi import Sf  # noqa: E402

p = argparse.ArgumentParser()
p.add_argument("contract")
p.add_argument("effective")
p.add_argument("--line", action="append", default=[])
p.add_argument("--tag", default="G")
a = p.parse_args()
sf = Sf("phase30_gates")


def post(obj, body):
    r = sf.call("POST", f"sobjects/{obj}", body={k: v for k, v in body.items() if v is not None})
    if r.status_code != 201:
        raise SystemExit(f"STOP {obj}: {r.status_code} {r.text[:800]}")
    return r.json()["id"]


c = sf.query(f"SELECT Id, AccountId FROM Contract WHERE Id = '{a.contract}'")[0]
base = sf.query(f"SELECT Id, Pricebook2Id, BillToContactId, BillingStreet, BillingCity, BillingState, BillingPostalCode, BillingCountry, "
                f"ShippingStreet, ShippingCity, ShippingState, ShippingPostalCode, ShippingCountry FROM Order WHERE ContractId = '{a.contract}' "
                "ORDER BY EffectiveDate LIMIT 1")[0]
order = post("Order", {"AccountId": c["AccountId"], "ContractId": c["Id"], "Name": f"MIGTEST P30 {a.tag} change order",
                       "EffectiveDate": a.effective, "Status": "Draft", "Pricebook2Id": base["Pricebook2Id"],
                       **{k: base.get(k) for k in base if k not in ("attributes", "Id", "Pricebook2Id")}})
post("AppUsageAssignment", {"RecordId": order, "AppUsageType": "RevenueLifecycleManagement"})
print("ORDER", order)
add_action = None
items = []
for spec in a.line:
    f = spec.split("|")
    kind = f[0]
    if kind == "rel":
        rel_parent, rel_child = items[int(f[1]) - 1], items[int(f[2]) - 1]
        prc = sf.query(f"SELECT Id, ProductRelationshipTypeId, DoesBundlePriceIncludeChild, QuantityScaleMethod FROM ProductRelatedComponent "
                       f"WHERE ParentProductId = '{rel_parent[1]}' AND ChildProductId = '{rel_child[1]}'")[0]
        rid = post("OrderItemRelationship", {"MainOrderItemId": rel_parent[0], "AssociatedOrderItemId": rel_child[0], "RootOrderItemId": rel_parent[0],
                                             "ProductRelatedComponentId": prc["Id"], "ProductRelationshipTypeId": prc["ProductRelationshipTypeId"],
                                             "AssociatedOrderItemPricing": "IncludedInBundlePrice" if prc["DoesBundlePriceIncludeChild"] else "NotIncludedInBundlePrice",
                                             "AssociatedQuantScaleMethod": prc["QuantityScaleMethod"]})
        print("REL", rid)
        continue
    if kind == "add":
        code, qty, unit, service, end = f[1], float(f[2]), float(f[3]), f[4], (None if f[5] == "-" else f[5])
        prod = sf.query(f"SELECT Id FROM Product2 WHERE ProductCode = '{code}' AND IsActive = true LIMIT 1")[0]["Id"]
        psm = sf.query(f"SELECT ProductSellingModelId FROM ProductSellingModelOption WHERE Product2Id = '{prod}' AND IsDefault = true")[0]["ProductSellingModelId"]
        add_action = add_action or post("OrderAction", {"OrderId": order, "Type": "Add"})
        action, start = add_action, None
    else:
        asset = f[1]
        prod = sf.query(f"SELECT Product2Id FROM Asset WHERE Id = '{asset}'")[0]["Product2Id"]
        psm = sf.query(f"SELECT ProductSellingModelId FROM ProductSellingModelOption WHERE Product2Id = '{prod}' AND IsDefault = true")[0]["ProductSellingModelId"]
        typ = {"amend": "Amend", "cancel": "Cancel", "nochange": "No Change"}[kind]
        action = post("OrderAction", {"OrderId": order, "Type": typ, "SourceAssetId": asset})
        if kind == "amend":
            qty, start, unit, service, end = float(f[2]), float(f[3]), float(f[4]), f[5], f[6]
        elif kind == "cancel":
            start, unit, service, end = float(f[2]), float(f[3]), f[4], f[5]
            qty = -start
        else:
            qty, start, unit, service, end = 0.0, float(f[2]), float(f[3]), f[4], f[5]
    pbe = sf.query(f"SELECT Id FROM PricebookEntry WHERE Product2Id = '{prod}' AND Pricebook2Id = '{base['Pricebook2Id']}' "
                   f"AND ProductSellingModelId = '{psm}' AND CurrencyIsoCode = 'USD' AND IsActive = true")[0]["Id"]
    body = {"OrderId": order, "OrderActionId": action, "Product2Id": prod, "PricebookEntryId": pbe, "Quantity": qty, "UnitPrice": unit,
            "ServiceDate": service, "EndDate": end, "StartQuantity": start}
    if end:
        body.update(BillingFrequency2="Annual", PeriodBoundary="Anniversary")
    item = post("OrderItem", body)
    items.append((item, prod))
    print("LINE", kind, item)
body = {"pricingPref": "Force", "catalogRatesPref": "Skip",
        "configurationPref": {"configurationMethod": "Skip", "configurationOptions": {"validateProductCatalog": False,
                              "validateAmendRenewCancel": False, "executeConfigurationRules": False, "addDefaultConfiguration": False}},
        "graph": {"graphId": "gate", "records": [{"referenceId": "o", "record": {"attributes": {"type": "Order", "method": "PATCH", "id": order}}}]}}
r = sf.call("POST", "connect/rev/sales-transaction/actions/place", body=body)
print("PRICE", r.status_code, r.text[:400])
for _ in range(30):
    o = sf.query(f"SELECT CalculationStatus, TotalAmount FROM Order WHERE Id = '{order}'")[0]
    if o["CalculationStatus"] in ("CompletedWithTax", "CompletedWithPricing") or "Failed" in (o["CalculationStatus"] or ""):
        break
    time.sleep(2)
print("ORDER STATE", o)
for i in sf.query(f"SELECT Id, OrderAction.Type, Quantity, StartQuantity, EndQuantity, UnitPrice, PricingTermCount, TotalLineAmount, ServiceDate, EndDate FROM OrderItem WHERE OrderId = '{order}'"):
    print("  ", i["OrderAction"]["Type"], {k: i.get(k) for k in ("Id", "Quantity", "StartQuantity", "EndQuantity", "UnitPrice", "PricingTermCount", "TotalLineAmount", "ServiceDate", "EndDate")})
