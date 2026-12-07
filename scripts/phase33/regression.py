r"""Phase 33 regression guard: prove the CPQ-net-total pricing step changes nothing for lines without the field.

    python scripts/phase33/regression.py pick                 # choose the sample once -> out/sample.json
    python scripts/phase33/regression.py reprice              # Force-price every sample quote / Draft order (as the reprice does)
    python scripts/phase33/regression.py capture <label>      # read totals -> out/<label>.json (read-only)
    python scripts/phase33/regression.py compare <a> <b>      # every header and line amount must be equal

Run pick, reprice, capture before; deploy; then reprice, capture after, compare before after.
The sample: recently priced migrated (MIGTEST) RCA quotes of every shape, and the Draft RCA orders that contract migration
left (an Amend line without the field must still price exactly as today). Native RCA quotes belong to other users and are
never re-priced by this script.
"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "phase24"))
from sfapi import Sf  # noqa: E402

OUT = Path(__file__).resolve().parent / "out"
SAMPLE = OUT / "sample.json"
PRICED = ("CompletedWithTax", "CompletedWithPricing")
QFIELDS = "Id, Name, Subtotal, TotalPrice, CalculationStatus"
QLFIELDS = "Id, QuoteId, Quantity, UnitPrice, NetUnitPrice, PricingTermCount, TotalLineAmount, TotalPrice"
OFIELDS = "Id, OrderNumber, TotalAmount, CalculationStatus"
OLFIELDS = "Id, OrderId, Quantity, UnitPrice, NetUnitPrice, PricingTermCount, TotalLineAmount, TotalPrice"


def ids_in(ids):
    return "(" + ",".join(f"'{i}'" for i in ids) + ")"


def pick(sf: Sf):
    migrated = sf.query("SELECT Id FROM Quote WHERE Legacy_Quote__c != null AND CalculationStatus IN ('CompletedWithTax') "
                        "ORDER BY LastModifiedDate DESC LIMIT 25")
    ramped = sf.query("SELECT QuoteId FROM QuoteLineItem WHERE Quote.Legacy_Quote__c != null AND RampIdentifier != null "
                      "AND Quote.CalculationStatus = 'CompletedWithTax' ORDER BY Quote.LastModifiedDate DESC LIMIT 20")
    orders = sf.query("SELECT Id FROM Order WHERE Status = 'Draft' AND (Legacy_CPQ_Order__c != null "
                      "OR Name LIKE 'MIGTEST%')")
    quotes = sorted({r["Id"] for r in migrated} | {r["QuoteId"] for r in ramped})
    data = {"quotes": quotes, "orders": [r["Id"] for r in orders]}
    OUT.mkdir(exist_ok=True)
    SAMPLE.write_text(json.dumps(data, indent=1))
    print(f"sample: {len(quotes)} migrated quotes, {len(data['orders'])} Draft orders -> {SAMPLE}")


def place(sf: Sf, obj: str, rid: str) -> str:
    body = {"pricingPref": "Force", "catalogRatesPref": "Skip",
            "configurationPref": {"configurationMethod": "Skip", "configurationOptions": {
                "validateProductCatalog": False, "validateAmendRenewCancel": False,
                "executeConfigurationRules": False, "addDefaultConfiguration": False}},
            "graph": {"graphId": "phase33", "records": [{"referenceId": "h", "record": {
                "attributes": {"type": obj, "method": "PATCH", "id": rid}}}]}}
    r = sf.call("POST", "connect/rev/sales-transaction/actions/place", body=body)
    ok = r.status_code < 300 and r.json().get("isSuccess")
    if not ok:
        return f"FAILED {r.status_code} {r.text[:200]}"
    for _ in range(60):
        s = sf.query(f"SELECT CalculationStatus FROM {obj} WHERE Id = '{rid}'")[0]["CalculationStatus"]
        if s in PRICED or "Fail" in (s or ""):
            return s
        time.sleep(2)
    return s


def reprice(sf: Sf):
    data = json.loads(SAMPLE.read_text())
    for obj, key in (("Quote", "quotes"), ("Order", "orders")):
        for rid in data[key]:
            print(obj, rid, place(sf, obj, rid))


def capture(sf: Sf, label: str):
    data = json.loads(SAMPLE.read_text())
    snap = {"quotes": {}, "quoteLines": {}, "orders": {}, "orderLines": {}}
    if data["quotes"]:
        snap["quotes"] = {r["Id"]: r for r in sf.query(f"SELECT {QFIELDS} FROM Quote WHERE Id IN {ids_in(data['quotes'])}")}
        snap["quoteLines"] = {r["Id"]: r for r in sf.query(f"SELECT {QLFIELDS} FROM QuoteLineItem WHERE QuoteId IN {ids_in(data['quotes'])}")}
    if data["orders"]:
        snap["orders"] = {r["Id"]: r for r in sf.query(f"SELECT {OFIELDS} FROM Order WHERE Id IN {ids_in(data['orders'])}")}
        snap["orderLines"] = {r["Id"]: r for r in sf.query(f"SELECT {OLFIELDS} FROM OrderItem WHERE OrderId IN {ids_in(data['orders'])}")}
    for group in snap.values():
        for r in group.values():
            r.pop("attributes", None)
    path = OUT / f"{label}.json"
    path.write_text(json.dumps(snap, indent=1, sort_keys=True))
    print(f"{label}: {len(snap['quotes'])} quotes / {len(snap['quoteLines'])} lines, "
          f"{len(snap['orders'])} orders / {len(snap['orderLines'])} lines -> {path}")


def compare(a: str, b: str) -> int:
    before, after = (json.loads((OUT / f"{x}.json").read_text()) for x in (a, b))
    diffs = 0
    for group in before:
        for rid, row in before[group].items():
            other = after[group].get(rid)
            if other is None:
                print(f"MISSING {group} {rid}")
                diffs += 1
                continue
            for k, v in row.items():
                w = other.get(k)
                if isinstance(v, (int, float)) and isinstance(w, (int, float)):
                    same = abs(v - w) < 0.005
                else:
                    same = v == w
                if not same:
                    print(f"DIFF {group} {rid} {k}: {v} -> {w}")
                    diffs += 1
    print(f"compare {a} -> {b}: {diffs} difference(s) over "
          f"{sum(len(g) for g in before.values())} records")
    return diffs


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "compare":
        sys.exit(1 if compare(sys.argv[2], sys.argv[3]) else 0)
    sf = Sf("phase33_regression")
    {"pick": lambda: pick(sf), "reprice": lambda: reprice(sf), "capture": lambda: capture(sf, sys.argv[2])}[cmd]()
