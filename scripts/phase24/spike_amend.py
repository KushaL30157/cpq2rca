"""Phase 24c spike: replay a CPQ amendment on a migrated RCA asset with a BACKDATED effective date through the RCA
Initiate Amendment / Cancellation API (connect/revenue-management/assets/actions/amend|cancel), output as an Order.
Then report what RCA created (order, actions, dates, amounts). This decides Phase 30 GO / NO-GO (D-111).

    python scripts/phase24/spike_amend.py K07 amend 2026-07-01 5
    python scripts/phase24/spike_amend.py K10 cancel 2026-09-01
    python scripts/phase24/spike_amend.py K07 inspect
"""
import json
import sys
import time

from sfapi import OUT, Sf

fixture, action = sys.argv[1], sys.argv[2]
sf = Sf(f"spike_{fixture}_arc")
state = json.loads((OUT / f"{fixture}_state.json").read_text(encoding="utf-8"))
assets = [a for a in state["verify"]["assets"]]


def recent_orders() -> list[dict]:
    account = sf.query(f"SELECT AccountId FROM Contract WHERE Id = '{state['contractId']}'")[0]["AccountId"]
    return sf.query("SELECT Id, OrderNumber, Status, Type, EffectiveDate, OriginalActionType, RelatedOrderId, ContractId, "
                    "CalculationStatus, TotalAmount, CreatedDate FROM Order WHERE AccountId = "
                    f"'{account}' AND CreatedDate = TODAY AND Id != '{state['orderId']}' "
                    "AND Id NOT IN (SELECT OrderId FROM OrderItem WHERE SBQQ__QuoteLine__c != null) ORDER BY CreatedDate DESC LIMIT 5")


if action in ("amend", "cancel"):
    date = sys.argv[3]
    if action == "amend":
        body = {"assetIds": assets, "amendmentStartDate": f"{date}T00:00:00.000Z",
                "quantityChange": float(sys.argv[4]), "amendOutputType": "Order"}
    else:
        body = {"assetIds": assets, "cancellationDate": f"{date}T00:00:00.000Z",
                "cancellationOutputType": "order"}
    r = sf.call("POST", f"connect/revenue-management/assets/actions/{action}", body=body)
    print(action, r.status_code, r.text[:1500])
    state.setdefault("arc", []).append({"action": action, "date": date, "status": r.status_code, "response": r.text[:1500]})
    (OUT / f"{fixture}_state.json").write_text(json.dumps(state, indent=2), encoding="utf-8")
    time.sleep(5)
for o in recent_orders():
    print("ORDER", o)
    for i in sf.query("SELECT Id, Product2.ProductCode, Quantity, UnitPrice, NetUnitPrice, TotalLineAmount, ServiceDate, EndDate, "
                      f"OrderActionId, OrderAction.Type, OrderAction.SourceAssetId FROM OrderItem WHERE OrderId = '{o['Id']}'"):
        print("   LINE", {k: i.get(k) for k in ("Quantity", "UnitPrice", "NetUnitPrice", "TotalLineAmount", "ServiceDate", "EndDate")},
              "action", (i.get("OrderAction") or {}).get("Type"), "sourceAsset", (i.get("OrderAction") or {}).get("SourceAssetId"))
