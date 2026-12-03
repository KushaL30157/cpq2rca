"""READ-ONLY: which fields a normal RCA order line / order carries that the spike's historical K04 lines don't."""
import json
from sfapi import OUT, Sf

sf = Sf("compare")
state = json.loads((OUT / "K04_state.json").read_text(encoding="utf-8"))
ref = json.loads((OUT / "step0_inventory.json").read_text(encoding="utf-8"))["examples"]
ours = sf.query(f"SELECT FIELDS(STANDARD) FROM OrderItem WHERE Id = '{list(state['items'].values())[0]}'")[0]
theirs = ref["orderItems"][0]
skip = {"attributes", "Id", "OrderId", "CreatedDate", "CreatedById", "LastModifiedDate", "LastModifiedById", "SystemModstamp", "OrderItemNumber"}
print("ORDER ITEM: set on the RCA reference line, empty on ours")
for k, v in theirs.items():
    if k not in skip and v not in (None, False, 0, 0.0) and ours.get(k) in (None, False):
        print(f"  {k} = {v}")
o_ours = sf.query(f"SELECT FIELDS(STANDARD) FROM Order WHERE Id = '{state['orderId']}'")[0]
print("ORDER: set on the RCA reference order, empty on ours")
for k, v in ref["order"].items():
    if k not in skip and v not in (None, False) and o_ours.get(k) in (None, False):
        print(f"  {k} = {v}")
d = {f["name"]: f for f in sf.describe("Order")["fields"]}
cs = d["CalculationStatus"]
print("Order.CalculationStatus updateable:", cs["updateable"], "createable:", cs["createable"], "values:", [p["value"] for p in cs["picklistValues"]])
di = {f["name"]: f for f in sf.describe("OrderItem")["fields"]}
for n in ("NetUnitPrice", "TotalLineAmount", "StartQuantity", "PricingTermCount", "TotalAdjustmentAmount", "TotalPriceAfterDiscount"):
    if n in di:
        print(f"OrderItem.{n}: createable={di[n]['createable']} updateable={di[n]['updateable']}")
