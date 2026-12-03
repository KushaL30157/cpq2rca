r"""Phase 30a gates G1/G2 (and reused for G3-G6): optionally write the CPQ amount on a priced Draft change-order line,
activate the order, wait for the asset action, and print the asset's actions and state periods.

    python scripts/phase30/gate_activate.py <orderId> <assetId> [--cpq <orderItemId>=<amount> ...] [--no-activate]
"""
import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "phase24"))
from sfapi import Sf  # noqa: E402

p = argparse.ArgumentParser()
p.add_argument("order")
p.add_argument("assets", nargs="+")
p.add_argument("--cpq", action="append", default=[], help="orderItemId=amount: write the CPQ amount after pricing (G2)")
p.add_argument("--no-activate", action="store_true")
a = p.parse_args()
sf = Sf("phase30_gates")


def order_state():
    return sf.query(f"SELECT Status, CalculationStatus, TotalAmount FROM Order WHERE Id = '{a.order}'")[0]


print("BEFORE", order_state())
for spec in a.cpq:
    item, amount = spec.split("=")
    r = sf.call("PATCH", f"sobjects/OrderItem/{item}", body={"TotalLineAmount": float(amount)})
    print("write CPQ amount", item, amount, "->", r.status_code, r.text[:300])
    print("  line now", sf.query(f"SELECT Quantity, UnitPrice, NetUnitPrice, PricingTermCount, TotalLineAmount, TotalPrice FROM OrderItem WHERE Id = '{item}'")[0])
    print("  order now", order_state())
if not a.no_activate:
    r = sf.call("PATCH", f"sobjects/Order/{a.order}", body={"Status": "Activated"})
    print("activate ->", r.status_code, r.text[:800])
    if r.status_code < 300:
        items = [i["Id"] for i in sf.query(f"SELECT Id FROM OrderItem WHERE OrderId = '{a.order}'")]
        for _ in range(40):
            src = sf.query("SELECT ReferenceEntityItemId FROM AssetActionSource WHERE ReferenceEntityItemId IN ('" + "','".join(items) + "')")
            if len({s["ReferenceEntityItemId"] for s in src}) == len(items):
                break
            time.sleep(3)
print("AFTER", order_state())
for asset in a.assets:
    print("ASSET", sf.query(f"SELECT Name, CurrentQuantity, CurrentMrr, LifecycleStartDate, LifecycleEndDate FROM Asset WHERE Id = '{asset}'")[0])
    for x in sf.query(f"SELECT Id, Type, QuantityChange, MrrChange, ProductAmountChange, ActionDate FROM AssetAction WHERE AssetId = '{asset}' ORDER BY ActionDate"):
        s = sf.query(f"SELECT ReferenceEntityItemId, StartDate, EndDate, Quantity, ProductAmount FROM AssetActionSource WHERE AssetActionId = '{x['Id']}'")
        print("  ACTION", x["Type"], "qty", x["QuantityChange"], "amount", x["ProductAmountChange"], "| source",
              s and {k: s[0].get(k) for k in ("ReferenceEntityItemId", "StartDate", "EndDate", "Quantity", "ProductAmount")})
    for per in sf.query(f"SELECT StartDate, EndDate, Quantity, Mrr FROM AssetStatePeriod WHERE AssetId = '{asset}' ORDER BY StartDate"):
        print("  PERIOD", per["StartDate"][:10], "..", (per["EndDate"] or "")[:10], "qty", per["Quantity"], "mrr", per["Mrr"])
