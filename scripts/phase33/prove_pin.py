r"""Phase 33 proof (step 3): on a Draft RCA change order, set OrderItem.CPQ_Net_Total__c, Force-price, and show that the
line total equals it. Optionally activate and show the asset amount.

    python scripts/phase33/prove_pin.py <orderId> --line <orderItemId>=<cpqTotal> ... [--activate]

Example (Draft Amend order #00000192, +1 MIG19C-RCA-SUB from 2026-10-01 to 2026-12-31, CPQ 100 x 3/12 = 25.00):
    python scripts/phase33/prove_pin.py 801dN000017EJ6HQAW --line <its line>=25.00 --activate
"""
import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "phase24"))
from sfapi import Sf  # noqa: E402

p = argparse.ArgumentParser()
p.add_argument("order")
p.add_argument("--line", action="append", default=[])
p.add_argument("--activate", action="store_true")
a = p.parse_args()
sf = Sf("phase33_prove")
FIELDS = "Id, OrderAction.Type, Quantity, UnitPrice, NetUnitPrice, PricingTermCount, TotalLineAmount, TotalPrice, CPQ_Net_Total__c"


def show(label):
    h = sf.query(f"SELECT OrderNumber, Status, CalculationStatus, TotalAmount FROM Order WHERE Id = '{a.order}'")[0]
    print(label, {k: h[k] for k in ("OrderNumber", "Status", "CalculationStatus", "TotalAmount")})
    for i in sf.query(f"SELECT {FIELDS} FROM OrderItem WHERE OrderId = '{a.order}'"):
        i["OrderAction"] = (i.get("OrderAction") or {}).get("Type")
        print("   ", {k: v for k, v in i.items() if k != "attributes"})


def price():
    body = {"pricingPref": "Force", "catalogRatesPref": "Skip",
            "configurationPref": {"configurationMethod": "Skip", "configurationOptions": {
                "validateProductCatalog": False, "validateAmendRenewCancel": False,
                "executeConfigurationRules": False, "addDefaultConfiguration": False}},
            "graph": {"graphId": "phase33", "records": [{"referenceId": "o", "record": {
                "attributes": {"type": "Order", "method": "PATCH", "id": a.order}}}]}}
    r = sf.call("POST", "connect/rev/sales-transaction/actions/place", body=body)
    print("PLACE", r.status_code, r.text[:300])
    for _ in range(60):
        s = sf.query(f"SELECT CalculationStatus FROM Order WHERE Id = '{a.order}'")[0]["CalculationStatus"]
        if s in ("CompletedWithTax", "CompletedWithPricing") or "Fail" in (s or ""):
            return s
        time.sleep(2)
    return s


show("BEFORE")
for spec in a.line:
    item, total = spec.split("=")
    r = sf.call("PATCH", f"sobjects/OrderItem/{item}", body={"CPQ_Net_Total__c": float(total)})
    print("SET", item, total, "->", r.status_code, r.text[:200])
print("PRICED ->", price())
show("AFTER PRICING")
if a.activate:
    r = sf.call("PATCH", f"sobjects/Order/{a.order}", body={"Status": "Activated"})
    print("ACTIVATE ->", r.status_code, r.text[:400])
    time.sleep(15)
    for spec in a.line:
        item = spec.split("=")[0]
        rows = sf.query("SELECT AssetAction.AssetId, AssetAction.Type, AssetAction.ProductAmountChange, ProductAmount, Quantity "
                        f"FROM AssetActionSource WHERE ReferenceEntityItemId = '{item}'")
        print("ASSET", item, [{k: v for k, v in x.items() if k != "attributes"} for x in rows])
