r"""Phase 32a gates C1/C2/Q1: on a Force-priced Draft order (or quote), set each named line's sales price so that RCA's
day-based total matches CPQ's month-based total (D-144), re-price with Force, show the result, optionally activate.

    python scripts/phase32/gate_reprice.py order <orderId> --cpq <lineId>=<cpqTotal> ... [--activate]
    python scripts/phase32/gate_reprice.py quote <quoteId> --cpq <lineId>=<cpqTotal> ...
"""
import argparse
import sys
import time
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "phase24"))
from sfapi import Sf  # noqa: E402

p = argparse.ArgumentParser()
p.add_argument("kind", choices=["order", "quote"])
p.add_argument("header")
p.add_argument("--cpq", action="append", default=[])
p.add_argument("--activate", action="store_true")
a = p.parse_args()
sf = Sf("phase32_gates")
HDR, LINE, FK = ("Order", "OrderItem", "OrderId") if a.kind == "order" else ("Quote", "QuoteLineItem", "QuoteId")
FIELDS = "Id, Quantity, UnitPrice, ListPrice, NetUnitPrice, PricingTermCount, TotalLineAmount, TotalPrice"


def state(label):
    h = sf.query(f"SELECT CalculationStatus, TotalAmount FROM {HDR} WHERE Id = '{a.header}'")[0]
    print(label, HDR, {k: h[k] for k in ("CalculationStatus", "TotalAmount")})
    for i in sf.query(f"SELECT {FIELDS} FROM {LINE} WHERE {FK} = '{a.header}'"):
        print("   ", {k: i.get(k) for k in FIELDS.split(", ")})
    return h


def best_price(cpq: Decimal, qty: Decimal, ptc: Decimal):
    raw = cpq / (qty * ptc)
    cands = {raw.quantize(Decimal("0.01")) + d for d in (Decimal("-0.01"), Decimal("0"), Decimal("0.01"))}
    return min(cands, key=lambda u: (abs(u * qty * ptc - cpq), u))


def place():
    body = {"pricingPref": "Force", "catalogRatesPref": "Skip",
            "configurationPref": {"configurationMethod": "Skip", "configurationOptions": {"validateProductCatalog": False,
                                  "validateAmendRenewCancel": False, "executeConfigurationRules": False, "addDefaultConfiguration": False}},
            "graph": {"graphId": "gate", "records": [{"referenceId": "h", "record": {"attributes": {"type": HDR, "method": "PATCH", "id": a.header}}}]}}
    r = sf.call("POST", "connect/rev/sales-transaction/actions/place", body=body)
    print("PLACE", r.status_code, r.text[:300])
    for _ in range(40):
        s = sf.query(f"SELECT CalculationStatus FROM {HDR} WHERE Id = '{a.header}'")[0]["CalculationStatus"]
        if s in ("CompletedWithTax", "CompletedWithPricing") or "Failed" in (s or ""):
            return s
        time.sleep(2)
    return s


state("BEFORE")
for spec in a.cpq:
    item, cpq = spec.split("=")
    row = sf.query(f"SELECT Quantity, PricingTermCount FROM {LINE} WHERE Id = '{item}'")[0]
    qty, ptc = Decimal(str(row["Quantity"])), Decimal(str(row["PricingTermCount"]))
    unit = best_price(Decimal(cpq), qty, ptc)
    print(f"ADJUST {item}: CPQ {cpq} / ({qty} x {ptc:.6f}) -> {unit}  (RCA total {(unit * qty * ptc):.4f})")
    r = sf.call("PATCH", f"sobjects/{LINE}/{item}", body={"UnitPrice": float(unit)})
    print("   patch ->", r.status_code, r.text[:300])
state("AFTER PATCH")
print("REPRICE ->", place())
state("AFTER REPRICE")
if a.activate:
    r = sf.call("PATCH", f"sobjects/Order/{a.header}", body={"Status": "Activated"})
    print("ACTIVATE ->", r.status_code, r.text[:600])
