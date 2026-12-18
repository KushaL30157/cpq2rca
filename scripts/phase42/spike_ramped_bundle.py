r"""Phase 42 spike (TC-10 / B33): can a DIRECT RCA order carry a ramped bundle when ONLY the MDQ child has ramp fields?
Phase 31 gate G3 put ramp fields on the bundle parent (repeated per year) and RCA refused it ("You can't ramp products that
aren't rampable"). Here the parent and the flat sibling are ordinary 24-month lines; the MDQ child is a ramp (2 / 3).
Writes only on account "MIGTEST Phase 23" (test account).

    python scripts/phase42/spike_ramped_bundle.py run     # create, price, activate (resumes a Draft order)   -> NO-GO
    python scripts/phase42/spike_ramped_bundle.py show    # order lines, assets and their periods
    python scripts/phase42/spike_ramped_bundle.py stepped # variant B: no ramp fields; the bundle with the MDQ child at its
                                                          # Year 1 quantity for the whole term, then a change order +1 from
                                                          # 2026-01-01 on the child asset (No Change parent, Phase 30 K13)
    python scripts/phase42/spike_ramped_bundle.py whole   # variant D (the shape of order 00000389, made from RCA quote
                                                          # 00001951): the WHOLE bundle ramps, one bundle per year; every
                                                          # line has ramp fields (one series per product), Proportional links
    python scripts/phase42/spike_ramped_bundle.py flat    # variant C (your choice): no bundle relationships; parent and
                                                          # sibling are plain 24-month lines, the MDQ child a real ramp
TC-10 amounts: parent 100.00 (50 x 2 years), MDQ 200.00 + 300.00, sibling 120.00 (60 x 2) = 720.00.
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

OUT = Path(__file__).resolve().parent / "out"
STATE = OUT / "spike_bundle.json"
ADDRESS = {"BillingStreet": "1 Spike Way", "BillingCity": "Pune", "BillingState": "Maharashtra", "BillingPostalCode": "411001",
           "BillingCountry": "India", "ShippingStreet": "1 Spike Way", "ShippingCity": "Pune", "ShippingState": "Maharashtra",
           "ShippingPostalCode": "411001", "ShippingCountry": "India"}
TERM = {"BillingFrequency2": "Annual", "PeriodBoundary": "Anniversary"}


def run(sf) -> None:
    s = json.loads(STATE.read_text()) if STATE.exists() else {}
    if not s:
        acc = rest.query(sf, "SELECT Id, (SELECT Id FROM Contacts LIMIT 1) FROM Account WHERE Name = 'MIGTEST Phase 23'")[0]
        pbe = {r["Product2"]["ProductCode"]: r for r in rest.query(sf, (
            "SELECT Id, Product2Id, Product2.ProductCode, Pricebook2Id FROM PricebookEntry WHERE Product2.ProductCode LIKE "
            "'MIG20-RCA-%' AND CurrencyIsoCode = 'USD' AND IsActive = true AND Pricebook2.IsStandard = true"))}
        prc = {r["ChildProduct"]["ProductCode"]: r for r in rest.query(sf, (
            "SELECT Id, ChildProduct.ProductCode, ProductRelationshipTypeId FROM ProductRelatedComponent "
            "WHERE ParentProduct.ProductCode = 'MIG20-RCA-PARENT'"))}
        contract = L._create(sf, "Contract", {"AccountId": acc["Id"], "StartDate": "2025-01-01", "ContractTerm": 24,
                                              "Status": "Draft", "Name": "P42 spike ramped bundle"})
        L._ensure_usage(sf, contract)
        L._patch(sf, "Contract", contract, {"Status": "Activated"}, "ACTIVATION_FAILED")
        order = L._create(sf, "Order", {"AccountId": acc["Id"], "ContractId": contract, "EffectiveDate": "2025-01-01",
                                        "Status": "Draft", "Pricebook2Id": pbe["MIG20-RCA-PARENT"]["Pricebook2Id"],
                                        "BillToContactId": acc["Contacts"]["records"][0]["Id"], "Name": "P42 spike ramped bundle",
                                        **ADDRESS})
        L._ensure_usage(sf, order)
        action = L._create(sf, "OrderAction", {"OrderId": order, "Type": "Add"})

        def item(code, qty, unit, start, end, terms, **kw):
            return {"OrderId": order, "OrderActionId": action, "Product2Id": pbe[code]["Product2Id"],
                    "PricebookEntryId": pbe[code]["Id"], "Quantity": qty, "UnitPrice": unit, "ServiceDate": start,
                    "EndDate": end, "PricingTermCount": terms, **TERM, **kw}
        ramp = {"RampIdentifier": "RDIP42BUNDLE1", "SegmentType": "Yearly"}
        ids = L._create_many(sf, "OrderItem", [
            item("MIG20-RCA-PARENT", 1, 50.0, "2025-01-01", "2026-12-31", 2),
            item("MIG20-RCA-MDQ", 2, 100.0, "2025-01-01", "2025-12-31", 1, **ramp, SegmentIdentifier="SEGP42B1",
                 SegmentName="Year 1", IsPrimarySegment=True),
            item("MIG20-RCA-MDQ", 3, 100.0, "2026-01-01", "2026-12-31", 1, **ramp, SegmentIdentifier="SEGP42B2",
                 SegmentName="Year 2", IsPrimarySegment=False),
            item("MIG20-RCA-SIBLING", 1, 60.0, "2025-01-01", "2026-12-31", 2)])
        parent, y1, y2, sib = ids
        rels = []
        for child, code in ((y1, "MIG20-RCA-MDQ"), (y2, "MIG20-RCA-MDQ"), (sib, "MIG20-RCA-SIBLING")):
            rels.append({"MainOrderItemId": parent, "AssociatedOrderItemId": child, "RootOrderItemId": parent,
                         "ProductRelatedComponentId": prc[code]["Id"], "ProductRelationshipTypeId": prc[code]["ProductRelationshipTypeId"],
                         "AssociatedOrderItemPricing": "NotIncludedInBundlePrice", "AssociatedQuantScaleMethod": "Constant"})
        L._create_many(sf, "OrderItemRelationship", rels)
        s = {"contract": contract, "order": order, "items": ids}
        OUT.mkdir(exist_ok=True)
        STATE.write_text(json.dumps(s, indent=2))
    try:
        L._price(sf, s["order"], L.Timing())
        print("priced")
        L._patch(sf, "Order", s["order"], {"Status": "Activated"}, "ACTIVATION_FAILED")
        print("ACTIVATED", s["order"])
    except L.LoadError as e:
        print(f"FAILED {e.code}: {e}")
    show(sf)


def show(sf) -> None:
    s = json.loads(STATE.read_text())
    o = rest.query(sf, f"SELECT Name, Status, TotalAmount FROM Order WHERE Id = '{s['order']}'")[0]
    print(f"order {o['Name']} {o['Status']} total={o['TotalAmount']}")
    for i in rest.query(sf, "SELECT Product2.ProductCode, Quantity, ServiceDate, EndDate, SegmentName, TotalLineAmount FROM OrderItem "
                            f"WHERE OrderId = '{s['order']}' ORDER BY Product2.ProductCode, ServiceDate"):
        print(f"   {i['Product2']['ProductCode']} qty={i['Quantity']} {i['ServiceDate']}..{i['EndDate']} {i.get('SegmentName')} amount={i['TotalLineAmount']}")
    src = rest.query(sf, "SELECT ReferenceEntityItemId, AssetAction.AssetId FROM AssetActionSource WHERE ReferenceEntityItemId IN ('"
                         + "','".join(s["items"]) + "')")
    ids = sorted({r["AssetAction"]["AssetId"] for r in src})
    if ids:
        for a in rest.query(sf, "SELECT Id, Product2.ProductCode, CurrentQuantity, (SELECT StartDate, EndDate, Quantity FROM "
                                "AssetStatePeriods ORDER BY StartDate) FROM Asset WHERE Id IN ('" + "','".join(ids) + "')"):
            print(f"asset {a['Id']} {a['Product2']['ProductCode']} qty={a['CurrentQuantity']}")
            for p in (a.get("AssetStatePeriods") or {}).get("records", []):
                print(f"   {p['StartDate'][:10]}..{p['EndDate'][:10]} qty={p['Quantity']}")
        print("asset relationships:", rest.query(sf, "SELECT Asset.Product2.ProductCode, RelatedAsset.Product2.ProductCode FROM "
                                                     "AssetRelationship WHERE AssetId IN ('" + "','".join(ids) + "')"))


WHOLE = OUT / "spike_bundle_whole.json"


def whole(sf) -> None:
    global STATE
    STATE = WHOLE
    s = json.loads(WHOLE.read_text()) if WHOLE.exists() else {}
    if not s:
        acc = rest.query(sf, "SELECT Id, (SELECT Id FROM Contacts LIMIT 1) FROM Account WHERE Name = 'MIGTEST Phase 23'")[0]
        pbe = {r["Product2"]["ProductCode"]: r for r in rest.query(sf, (
            "SELECT Id, Product2Id, Product2.ProductCode, Pricebook2Id FROM PricebookEntry WHERE Product2.ProductCode LIKE "
            "'MIG20-RCA-%' AND CurrencyIsoCode = 'USD' AND IsActive = true AND Pricebook2.IsStandard = true"))}
        prc = {r["ChildProduct"]["ProductCode"]: r for r in rest.query(sf, (
            "SELECT Id, ChildProduct.ProductCode, ProductRelationshipTypeId FROM ProductRelatedComponent "
            "WHERE ParentProduct.ProductCode = 'MIG20-RCA-PARENT'"))}
        contract = L._create(sf, "Contract", {"AccountId": acc["Id"], "StartDate": "2025-01-01", "ContractTerm": 24,
                                              "Status": "Draft", "Name": "P42 spike whole-bundle ramp"})
        L._ensure_usage(sf, contract)
        L._patch(sf, "Contract", contract, {"Status": "Activated"}, "ACTIVATION_FAILED")
        order = L._create(sf, "Order", {"AccountId": acc["Id"], "ContractId": contract, "EffectiveDate": "2025-01-01",
                                        "Status": "Draft", "Pricebook2Id": pbe["MIG20-RCA-PARENT"]["Pricebook2Id"],
                                        "BillToContactId": acc["Contacts"]["records"][0]["Id"], "Name": "P42 spike whole-bundle ramp",
                                        **ADDRESS})
        L._ensure_usage(sf, order)
        action = L._create(sf, "OrderAction", {"OrderId": order, "Type": "Add"})
        rows, years = [], (("2025-01-01", "2025-12-31", "Year 1"), ("2026-01-01", "2026-12-31", "Year 2"))
        for y, (start, end, name) in enumerate(years):
            for code, qty, unit in (("MIG20-RCA-PARENT", 1, 50.0), ("MIG20-RCA-MDQ", 2 + y, 100.0), ("MIG20-RCA-SIBLING", 1, 60.0)):
                rows.append({"OrderId": order, "OrderActionId": action, "Product2Id": pbe[code]["Product2Id"],
                             "PricebookEntryId": pbe[code]["Id"], "Quantity": qty, "UnitPrice": unit, "ServiceDate": start,
                             "EndDate": end, "PricingTermCount": 1, **TERM, "RampIdentifier": "RDIP42W" + code[10:13],
                             "SegmentType": "Yearly", "SegmentIdentifier": f"SEGP42W{code[10:13]}{y + 1}", "SegmentName": name,
                             "IsPrimarySegment": y == 0})
        ids = L._create_many(sf, "OrderItem", rows)
        rels = []
        for y in range(2):
            parent = ids[3 * y]
            for child, code in ((ids[3 * y + 1], "MIG20-RCA-MDQ"), (ids[3 * y + 2], "MIG20-RCA-SIBLING")):
                rels.append({"MainOrderItemId": parent, "AssociatedOrderItemId": child, "RootOrderItemId": parent,
                             "ProductRelatedComponentId": prc[code]["Id"],
                             "ProductRelationshipTypeId": prc[code]["ProductRelationshipTypeId"],
                             "AssociatedOrderItemPricing": "NotIncludedInBundlePrice", "AssociatedQuantScaleMethod": "Proportional"})
        L._create_many(sf, "OrderItemRelationship", rels)
        s = {"contract": contract, "order": order, "items": ids}
        OUT.mkdir(exist_ok=True)
        WHOLE.write_text(json.dumps(s, indent=2))
    try:
        L._price(sf, s["order"], L.Timing())
        print("priced")
        L._patch(sf, "Order", s["order"], {"Status": "Activated"}, "ACTIVATION_FAILED")
        print("ACTIVATED", s["order"])
    except L.LoadError as e:
        print(f"FAILED {e.code}: {e}")
    show(sf)


STEPPED = OUT / "spike_bundle_stepped.json"
FLAT = OUT / "spike_bundle_flat.json"


def flat(sf) -> None:
    global STATE
    STATE = FLAT
    s = json.loads(FLAT.read_text()) if FLAT.exists() else {}
    if not s:
        acc = rest.query(sf, "SELECT Id, (SELECT Id FROM Contacts LIMIT 1) FROM Account WHERE Name = 'MIGTEST Phase 23'")[0]
        pbe = {r["Product2"]["ProductCode"]: r for r in rest.query(sf, (
            "SELECT Id, Product2Id, Product2.ProductCode, Pricebook2Id FROM PricebookEntry WHERE Product2.ProductCode LIKE "
            "'MIG20-RCA-%' AND CurrencyIsoCode = 'USD' AND IsActive = true AND Pricebook2.IsStandard = true"))}
        contract = L._create(sf, "Contract", {"AccountId": acc["Id"], "StartDate": "2025-01-01", "ContractTerm": 24,
                                              "Status": "Draft", "Name": "P42 spike flattened bundle"})
        L._ensure_usage(sf, contract)
        L._patch(sf, "Contract", contract, {"Status": "Activated"}, "ACTIVATION_FAILED")
        order = L._create(sf, "Order", {"AccountId": acc["Id"], "ContractId": contract, "EffectiveDate": "2025-01-01",
                                        "Status": "Draft", "Pricebook2Id": pbe["MIG20-RCA-PARENT"]["Pricebook2Id"],
                                        "BillToContactId": acc["Contacts"]["records"][0]["Id"], "Name": "P42 spike flattened bundle",
                                        **ADDRESS})
        L._ensure_usage(sf, order)
        action = L._create(sf, "OrderAction", {"OrderId": order, "Type": "Add"})

        def item(code, qty, unit, start, end, terms, **kw):
            return {"OrderId": order, "OrderActionId": action, "Product2Id": pbe[code]["Product2Id"],
                    "PricebookEntryId": pbe[code]["Id"], "Quantity": qty, "UnitPrice": unit, "ServiceDate": start,
                    "EndDate": end, "PricingTermCount": terms, **TERM, **kw}
        ramp = {"RampIdentifier": "RDIP42FLAT1", "SegmentType": "Yearly"}
        ids = L._create_many(sf, "OrderItem", [
            item("MIG20-RCA-PARENT", 1, 50.0, "2025-01-01", "2026-12-31", 2),
            item("MIG20-RCA-MDQ", 2, 100.0, "2025-01-01", "2025-12-31", 1, **ramp, SegmentIdentifier="SEGP42F1",
                 SegmentName="Year 1", IsPrimarySegment=True),
            item("MIG20-RCA-MDQ", 3, 100.0, "2026-01-01", "2026-12-31", 1, **ramp, SegmentIdentifier="SEGP42F2",
                 SegmentName="Year 2", IsPrimarySegment=False),
            item("MIG20-RCA-SIBLING", 1, 60.0, "2025-01-01", "2026-12-31", 2)])
        s = {"contract": contract, "order": order, "items": ids}
        FLAT.write_text(json.dumps(s, indent=2))
    try:
        L._price(sf, s["order"], L.Timing())
        L._patch(sf, "Order", s["order"], {"Status": "Activated"}, "ACTIVATION_FAILED")
        print("ACTIVATED", s["order"])
    except L.LoadError as e:
        print(f"FAILED {e.code}: {e}")
    show(sf)


def stepped(sf) -> None:
    global STATE
    STATE = STEPPED
    s = json.loads(STEPPED.read_text()) if STEPPED.exists() else {}
    acc = rest.query(sf, "SELECT Id, (SELECT Id FROM Contacts LIMIT 1) FROM Account WHERE Name = 'MIGTEST Phase 23'")[0]
    contact = acc["Contacts"]["records"][0]["Id"]
    pbe = {r["Product2"]["ProductCode"]: r for r in rest.query(sf, (
        "SELECT Id, Product2Id, Product2.ProductCode, Pricebook2Id FROM PricebookEntry WHERE Product2.ProductCode LIKE "
        "'MIG20-RCA-%' AND CurrencyIsoCode = 'USD' AND IsActive = true AND Pricebook2.IsStandard = true"))}
    prc = {r["ChildProduct"]["ProductCode"]: r for r in rest.query(sf, (
        "SELECT Id, ChildProduct.ProductCode, ProductRelationshipTypeId FROM ProductRelatedComponent "
        "WHERE ParentProduct.ProductCode = 'MIG20-RCA-PARENT'"))}
    book = pbe["MIG20-RCA-PARENT"]["Pricebook2Id"]

    def item(order, action, code, qty, unit, start, end, **kw):
        return {"OrderId": order, "OrderActionId": action, "Product2Id": pbe[code]["Product2Id"], "PricebookEntryId": pbe[code]["Id"],
                "Quantity": qty, "UnitPrice": unit, "ServiceDate": start, "EndDate": end, **TERM, **kw}

    def rel(parent, child, code):
        return {"MainOrderItemId": parent, "AssociatedOrderItemId": child, "RootOrderItemId": parent,
                "ProductRelatedComponentId": prc[code]["Id"], "ProductRelationshipTypeId": prc[code]["ProductRelationshipTypeId"],
                "AssociatedOrderItemPricing": "NotIncludedInBundlePrice", "AssociatedQuantScaleMethod": "Constant"}

    try:
        if not s:
            contract = L._create(sf, "Contract", {"AccountId": acc["Id"], "StartDate": "2025-01-01", "ContractTerm": 24,
                                                  "Status": "Draft", "Name": "P42 spike stepped bundle"})
            L._ensure_usage(sf, contract)
            L._patch(sf, "Contract", contract, {"Status": "Activated"}, "ACTIVATION_FAILED")
            order = L._create(sf, "Order", {"AccountId": acc["Id"], "ContractId": contract, "EffectiveDate": "2025-01-01",
                                            "Status": "Draft", "Pricebook2Id": book, "BillToContactId": contact,
                                            "Name": "P42 spike stepped bundle", **ADDRESS})
            L._ensure_usage(sf, order)
            action = L._create(sf, "OrderAction", {"OrderId": order, "Type": "Add"})
            ids = L._create_many(sf, "OrderItem", [
                item(order, action, "MIG20-RCA-PARENT", 1, 50.0, "2025-01-01", "2026-12-31", PricingTermCount=2),
                item(order, action, "MIG20-RCA-MDQ", 2, 100.0, "2025-01-01", "2026-12-31", PricingTermCount=2),
                item(order, action, "MIG20-RCA-SIBLING", 1, 60.0, "2025-01-01", "2026-12-31", PricingTermCount=2)])
            L._create_many(sf, "OrderItemRelationship", [rel(ids[0], ids[1], "MIG20-RCA-MDQ"), rel(ids[0], ids[2], "MIG20-RCA-SIBLING")])
            s = {"contract": contract, "order": order, "items": ids}
            STEPPED.write_text(json.dumps(s, indent=2))
        if not s.get("activated"):
            L._price(sf, s["order"], L.Timing())
            L._patch(sf, "Order", s["order"], {"Status": "Activated"}, "ACTIVATION_FAILED")
            s["activated"] = True
            STEPPED.write_text(json.dumps(s, indent=2))
            print("initial ACTIVATED")
            s["assets"] = L._wait_for_assets(sf, type("P", (), {"lines": [{"source": i} for i in s["items"]]})(),
                                             {i: i for i in s["items"]}, L.Timing())
            STEPPED.write_text(json.dumps(s, indent=2))
        if not s.get("change"):
            parent_asset, mdq_asset = s["assets"][s["items"][0]], s["assets"][s["items"][1]]
            order = L._create(sf, "Order", {"AccountId": acc["Id"], "ContractId": s["contract"], "EffectiveDate": "2026-01-01",
                                            "Status": "Draft", "Pricebook2Id": book, "BillToContactId": contact,
                                            "Name": "P42 spike stepped bundle: Year 2 step", **ADDRESS})
            L._ensure_usage(sf, order)
            nochange = L._create(sf, "OrderAction", {"OrderId": order, "Type": "No Change", "SourceAssetId": parent_asset})
            amend = L._create(sf, "OrderAction", {"OrderId": order, "Type": "Amend", "SourceAssetId": mdq_asset})
            p, c = L._create_many(sf, "OrderItem", [
                item(order, nochange, "MIG20-RCA-PARENT", 0, 50.0, "2026-01-01", "2026-12-31", StartQuantity=1),
                item(order, amend, "MIG20-RCA-MDQ", 1, 100.0, "2026-01-01", "2026-12-31", StartQuantity=2,
                     CPQ_Net_Total__c=100.0, CPQ_Net_Total_Per_Unit__c=100.0)])
            L._create_many(sf, "OrderItemRelationship", [rel(p, c, "MIG20-RCA-MDQ")])
            s["change"] = {"order": order, "items": [p, c]}
            STEPPED.write_text(json.dumps(s, indent=2))
        L._price(sf, s["change"]["order"], L.Timing())
        L._patch(sf, "Order", s["change"]["order"], {"Status": "Activated"}, "ACTIVATION_FAILED")
        print("change order ACTIVATED")
    except L.LoadError as e:
        print(f"FAILED {e.code}: {e}")
    for o in [s["order"]] + ([s["change"]["order"]] if s.get("change") else []):
        r = rest.query(sf, f"SELECT Name, Status, TotalAmount FROM Order WHERE Id = '{o}'")[0]
        print(f"order {r['Name']} {r['Status']} total={r['TotalAmount']}")
        for i in rest.query(sf, "SELECT Product2.ProductCode, Quantity, ServiceDate, EndDate, TotalLineAmount FROM OrderItem "
                                f"WHERE OrderId = '{o}' ORDER BY Product2.ProductCode"):
            print(f"   {i['Product2']['ProductCode']} qty={i['Quantity']} {i['ServiceDate']}..{i['EndDate']} amount={i['TotalLineAmount']}")


if __name__ == "__main__":
    client = SalesforceClient()
    if not client.auth.token().org_id.startswith("00DdN000012SXAg"):
        raise SystemExit("Wrong org")
    cmd = (sys.argv[1:] or ["show"])[0]
    if cmd == "whole":
        whole(client)
    elif cmd == "show-whole":
        STATE = WHOLE
        show(client)
    elif cmd == "flat":
        flat(client)
    elif cmd == "show-flat":
        STATE = FLAT
        show(client)
    elif cmd == "stepped":
        stepped(client)
    elif cmd == "show-stepped":
        STATE = STEPPED
        show(client)
    else:
        run(client) if cmd == "run" else show(client)
