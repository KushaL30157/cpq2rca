r"""Phase 42 spike: can an RCA change order amend a RAMPED asset (Phase 31 shape) mid-segment, the way a CPQ MDQ
amendment does? Writes only on account "MIGTEST Phase 23" (test account), through the service's own loader steps.

    python scripts/phase42/spike_ramp_amend.py initial            # ramp order 10 (2026) / 15 (2027), activate, print asset
    python scripts/phase42/spike_ramp_amend.py amend <variant>    # change order on that asset: Year 1 +2 from 2026-07-01
    python scripts/phase42/spike_ramp_amend.py show               # asset, state periods, orders and amounts

TC-11 shape: +2 from 2026-07-01 to the end (CPQ: Year 1 +2 for 6 months = 100.00, Year 2 +2 = 200.00, total 300.00).
    plain   ONE Amend line 2026-07-01..2027-12-31, no ramp fields
    ramp    one Amend line per remaining segment with that segment's RampIdentifier / SegmentIdentifier / SegmentName
State between steps: scripts/phase42/out/spike.json.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "migration-service"
sys.path.insert(0, str(ROOT))
import os
os.chdir(ROOT)

from app.contracts import load as L                     # noqa: E402
from app.sf import rest                                  # noqa: E402
from app.sf.auth import SalesforceClient                 # noqa: E402

ACCOUNT = "MIGTEST Phase 23"
OUT = Path(__file__).resolve().parent / "out"
STATE = OUT / "spike.json"
RDI, SEG1, SEG2 = "RDIP42SPIKE01", "SEGP42Y1", "SEGP42Y2"


def state() -> dict:
    return json.loads(STATE.read_text()) if STATE.exists() else {}


def save(s: dict) -> None:
    OUT.mkdir(exist_ok=True)
    STATE.write_text(json.dumps(s, indent=2))


def catalog(sf) -> dict:
    p = rest.query(sf, "SELECT Id FROM Product2 WHERE ProductCode = 'MIG20-RCA-MDQ'")[0]["Id"]
    pbe = rest.query(sf, f"SELECT Id, Pricebook2Id FROM PricebookEntry WHERE Product2Id = '{p}' AND CurrencyIsoCode = 'USD' "
                         "AND IsActive = true AND Pricebook2.IsStandard = true")[0]
    acc = rest.query(sf, f"SELECT Id, (SELECT Id FROM Contacts LIMIT 1) FROM Account WHERE Name = '{ACCOUNT}'")[0]
    contact = (acc.get("Contacts") or {}).get("records", [{}])[0].get("Id")
    return {"product": p, "pbe": pbe["Id"], "book": pbe["Pricebook2Id"], "account": acc["Id"], "contact": contact}


ADDRESS = {"BillingStreet": "1 Spike Way", "BillingCity": "Pune", "BillingState": "Maharashtra", "BillingPostalCode": "411001",
           "BillingCountry": "India", "ShippingStreet": "1 Spike Way", "ShippingCity": "Pune", "ShippingState": "Maharashtra",
           "ShippingPostalCode": "411001", "ShippingCountry": "India"}


def line(c, qty, start, end, seg, name, primary) -> dict:
    return {"Product2Id": c["product"], "PricebookEntryId": c["pbe"], "Quantity": qty, "UnitPrice": 100.0,
            "ServiceDate": start, "EndDate": end, "PricingTermCount": 1, "BillingFrequency2": "Annual",
            "PeriodBoundary": "Anniversary", "RampIdentifier": RDI, "SegmentIdentifier": seg, "SegmentType": "Yearly",
            "SegmentName": name, "IsPrimarySegment": primary}


def initial(sf) -> None:
    s = state()
    if s.get("order"):        # resume: an earlier attempt left the order in Draft
        L._patch(sf, "Order", s["order"], ADDRESS, "SF_WRITE_REJECTED")
        L._price(sf, s["order"], L.Timing())
        L._patch(sf, "Order", s["order"], {"Status": "Activated"}, "ACTIVATION_FAILED")
        print("initial order activated:", s["order"])
        show(sf)
        return
    c = catalog(sf)
    contract = L._create(sf, "Contract", {"AccountId": c["account"], "StartDate": "2026-01-01", "ContractTerm": 24,
                                          "Status": "Draft", "Name": "P42 spike ramp + amendment"})
    L._ensure_usage(sf, contract)
    L._patch(sf, "Contract", contract, {"Status": "Activated"}, "ACTIVATION_FAILED")
    order = L._create(sf, "Order", {"AccountId": c["account"], "ContractId": contract, "EffectiveDate": "2026-01-01",
                                    "Status": "Draft", "Pricebook2Id": c["book"], "BillToContactId": c["contact"],
                                    "Name": "P42 spike initial ramp", **ADDRESS})
    L._ensure_usage(sf, order)
    action = L._create(sf, "OrderAction", {"OrderId": order, "Type": "Add"})
    items = L._create_many(sf, "OrderItem", [
        {**line(c, 10, "2026-01-01", "2026-12-31", SEG1, "Year 1", True), "OrderId": order, "OrderActionId": action},
        {**line(c, 15, "2027-01-01", "2027-12-31", SEG2, "Year 2", False), "OrderId": order, "OrderActionId": action}])
    save({"contract": contract, "order": order, "items": items, "catalog": c})
    L._price(sf, order, L.Timing())
    L._patch(sf, "Order", order, {"Status": "Activated"}, "ACTIVATION_FAILED")
    print("initial order activated:", order)
    show(sf)


def amend(sf, variant: str) -> None:
    s = state()
    c = s["catalog"]
    asset = assets(sf, s)[0]["Id"]
    order = L._create(sf, "Order", {"AccountId": c["account"], "ContractId": s["contract"], "EffectiveDate": "2026-07-01",
                                    "Status": "Draft", "Pricebook2Id": c["book"], "BillToContactId": c["contact"],
                                    "Name": f"P42 spike amend {variant}", **ADDRESS})
    L._ensure_usage(sf, order)
    action = L._create(sf, "OrderAction", {"OrderId": order, "Type": "Amend", "SourceAssetId": asset})
    base = {"Product2Id": c["product"], "PricebookEntryId": c["pbe"], "Quantity": 2, "UnitPrice": 100.0,
            "BillingFrequency2": "Annual", "PeriodBoundary": "Anniversary", "OrderId": order, "OrderActionId": action}
    if variant == "plain":
        recs = [{**base, "StartQuantity": 10, "ServiceDate": "2026-07-01", "EndDate": "2027-12-31",
                 "CPQ_Net_Total__c": 300.0, "CPQ_Net_Total_Per_Unit__c": 150.0}]
    else:
        recs = [{**base, "StartQuantity": 10, "ServiceDate": "2026-07-01", "EndDate": "2026-12-31", "CPQ_Net_Total__c": 100.0,
                 "CPQ_Net_Total_Per_Unit__c": 50.0, "RampIdentifier": RDI, "SegmentIdentifier": SEG1, "SegmentType": "Yearly",
                 "SegmentName": "Year 1", "IsPrimarySegment": True},
                {**base, "StartQuantity": 15, "ServiceDate": "2027-01-01", "EndDate": "2027-12-31", "CPQ_Net_Total__c": 200.0,
                 "CPQ_Net_Total_Per_Unit__c": 100.0, "RampIdentifier": RDI, "SegmentIdentifier": SEG2, "SegmentType": "Yearly",
                 "SegmentName": "Year 2", "IsPrimarySegment": False}]
    try:
        s.setdefault("amend", {})[variant] = {"order": order}
        save(s)
        items = L._create_many(sf, "OrderItem", recs)
        s["amend"][variant]["items"] = items
        save(s)
        L._price(sf, order, L.Timing())
        for row in rest.query(sf, "SELECT TotalLineAmount, Quantity, ServiceDate, EndDate, SegmentName FROM OrderItem WHERE Id IN ('"
                                  + "','".join(items) + "')"):
            print("priced change line:", {k: row[k] for k in ("Quantity", "ServiceDate", "EndDate", "SegmentName", "TotalLineAmount")})
        L._patch(sf, "Order", order, {"Status": "Activated"}, "ACTIVATION_FAILED")
        print("change order activated:", order)
    except L.LoadError as e:
        print(f"FAILED at {variant}: {e.code}: {e}")
        s.setdefault("amend", {})[variant] = {"order": order, "error": str(e)}
        save(s)
    show(sf)


def assets(sf, s) -> list[dict]:
    src = rest.query(sf, "SELECT AssetAction.AssetId FROM AssetActionSource WHERE ReferenceEntityItemId IN ('"
                         + "','".join(s["items"]) + "')")
    ids = sorted({r["AssetAction"]["AssetId"] for r in src})
    if not ids:
        return []
    return rest.query(sf, "SELECT Id, CurrentQuantity, LifecycleStartDate, LifecycleEndDate, (SELECT StartDate, EndDate, Quantity, "
                          "Amount, Mrr FROM AssetStatePeriods ORDER BY StartDate), (SELECT Type, ActionDate, QuantityChange, Amount "
                          "FROM AssetActions ORDER BY ActionDate) FROM Asset WHERE Id IN ('" + "','".join(ids) + "')")


def show(sf) -> None:
    s = state()
    for a in assets(sf, s):
        print(f"asset {a['Id']} qty={a['CurrentQuantity']} {a['LifecycleStartDate'][:10]}..{(a['LifecycleEndDate'] or '')[:10]}")
        for p in (a.get("AssetStatePeriods") or {}).get("records", []):
            print(f"   period {p['StartDate'][:10]}..{p['EndDate'][:10]} qty={p['Quantity']} amount={p['Amount']} mrr={p['Mrr']}")
        for x in (a.get("AssetActions") or {}).get("records", []):
            print(f"   action {x['Type']} {x['ActionDate'][:10]} dQty={x['QuantityChange']} amount={x['Amount']}")
    orders = [s["order"]] + [v["order"] for v in s.get("amend", {}).values()]
    for o in rest.query(sf, "SELECT Id, Name, Status, TotalAmount, (SELECT Quantity, TotalLineAmount, ServiceDate, EndDate, "
                            "SegmentName FROM OrderItems) FROM Order WHERE Id IN ('" + "','".join(orders) + "')"):
        print(f"order {o['Name']} {o['Status']} total={o['TotalAmount']}")
        for i in (o.get("OrderItems") or {}).get("records", []):
            print(f"   line qty={i['Quantity']} {i['ServiceDate']}..{i['EndDate']} {i.get('SegmentName')} amount={i['TotalLineAmount']}")


def main() -> None:
    sf = SalesforceClient()
    if not sf.auth.token().org_id.startswith("00DdN000012SXAg"):
        raise SystemExit("Wrong org")
    cmd = sys.argv[1] if len(sys.argv) > 1 else "show"
    if cmd == "initial":
        initial(sf)
    elif cmd == "amend":
        amend(sf, sys.argv[2])
    else:
        show(sf)


if __name__ == "__main__":
    main()
