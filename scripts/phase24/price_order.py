"""Phase 24 spike: run RCA pricing ONCE on a Draft historical order with pricingPref=Force (your decision), the same Place
Sales Transaction call the quote reprice uses (D-77), but with an Order header-only graph. Then compare every line with
the CPQ source amounts. Any difference -> STOP (no activation).

    python scripts/phase24/price_order.py K04
"""
import json
import sys
import time
from decimal import Decimal

from sfapi import OUT, Sf

fixture = sys.argv[1]
sf = Sf(f"spike_{fixture}")
state = json.loads((OUT / f"{fixture}_state.json").read_text(encoding="utf-8"))
body = {
    "pricingPref": "Force",
    "catalogRatesPref": "Skip",
    "configurationPref": {"configurationMethod": "Skip", "configurationOptions": {
        "validateProductCatalog": False, "validateAmendRenewCancel": False, "executeConfigurationRules": False,
        "addDefaultConfiguration": False}},
    "graph": {"graphId": "historicalPrice", "records": [
        {"referenceId": "refOrder", "record": {"attributes": {"type": "Order", "method": "PATCH", "id": state["orderId"]}}}]},
}
r = sf.call("POST", "connect/rev/sales-transaction/actions/place", body=body)
print("place", r.status_code, r.text[:1500])
if r.status_code >= 300:
    raise SystemExit("STOP: pricing call rejected")
for _ in range(30):
    o = sf.query(f"SELECT CalculationStatus, TotalAmount FROM Order WHERE Id = '{state['orderId']}'")[0]
    if o["CalculationStatus"] not in (None, "Saving", "PriceCalculationInProgress", "QueuedForPricing", "QueuedForPricingAndSaving"):
        break
    time.sleep(2)
print("ORDER", o)
src = {x["Id"]: x for x in sf.query("SELECT Id, Product2.ProductCode, Quantity, UnitPrice, TotalPrice FROM OrderItem WHERE Id IN ('"
                                    + "','".join(state["items"].keys()) + "')")}
diffs = 0
for source_id, target_id in state["items"].items():
    t = sf.query(f"SELECT Quantity, UnitPrice, ListPrice, NetUnitPrice, TotalPrice, TotalLineAmount, ServiceDate, EndDate "
                 f"FROM OrderItem WHERE Id = '{target_id}'")[0]
    s = src[source_id]
    same = all(Decimal(str(t[k])) == Decimal(str(s[sk])) for k, sk in
               (("UnitPrice", "UnitPrice"), ("NetUnitPrice", "UnitPrice"), ("TotalLineAmount", "TotalPrice"), ("Quantity", "Quantity"))
               if t[k] is not None) and t["NetUnitPrice"] is not None and t["TotalLineAmount"] is not None
    diffs += 0 if same else 1
    print("SAME" if same else "DIFF", s["Product2"]["ProductCode"], "cpq", {"qty": s["Quantity"], "unit": s["UnitPrice"], "total": s["TotalPrice"]}, "rca", t)
state["pricing"] = {"status": o["CalculationStatus"], "diffs": diffs}
(OUT / f"{fixture}_state.json").write_text(json.dumps(state, indent=2), encoding="utf-8")
print("RESULT", "all lines equal CPQ" if diffs == 0 else f"STOP: {diffs} line(s) differ from CPQ")
