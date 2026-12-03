"""Phase 24 step 0 (READ-ONLY): what a historical RCA order / contract / asset needs in cpq2rca.

- required createable fields and relevant picklists of the target objects
- active Apex triggers and record-triggered flows on those objects (automation that activation could fire)
- the shape of an existing RCA order (OrderAction, AppUsageAssignment, line fields) and its generated asset records
Writes scripts/phase24/out/step0_inventory.json and prints a summary.

    migration-service\\.venv\\Scripts\\python.exe scripts\\phase24\\step0_inventory.py
"""
import json
import shutil
import subprocess

from sfapi import OUT, Sf


def admin_query(soql: str, tooling: bool = False) -> list[dict]:
    sf = shutil.which("sf") or shutil.which("sf.cmd")
    cmd = [sf, "data", "query", "--target-org", "cpq2rca", "--json", "-q", soql] + (["--use-tooling-api"] if tooling else [])
    res = json.loads(subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8").stdout)
    if res.get("status") != 0:
        raise RuntimeError(f"{res.get('message')} :: {soql}")
    return res["result"]["records"]

OBJECTS = ["Contract", "Order", "OrderItem", "OrderAction", "AppUsageAssignment", "OrderItemRelationship",
           "Asset", "AssetAction", "AssetActionSource", "AssetStatePeriod", "AssetRelationship", "AssetContractRelationship"]
PICKLISTS = {"Contract": ["Status"], "Order": ["Status", "Type", "TransactionType", "OriginalActionType"],
             "OrderAction": ["Type"], "AppUsageAssignment": ["AppUsageType"],
             "OrderItem": ["BillingFrequency2", "PeriodBoundary", "SegmentType"], "Asset": ["Status"],
             "AssetAction": ["Category", "Type"], "OrderItemRelationship": [], "AssetRelationship": ["RelationshipType"]}


def main() -> None:
    sf = Sf("step0")
    report: dict = {"objects": {}, "automation": {}, "examples": {}}
    for obj in OBJECTS:
        try:
            d = sf.describe(obj)
        except RuntimeError as e:
            report["objects"][obj] = {"error": str(e)}
            continue
        fields = {f["name"]: f for f in d["fields"]}
        required = sorted(n for n, f in fields.items()
                          if f["createable"] and not f["nillable"] and not f["defaultedOnCreate"] and f["type"] != "boolean")
        refs = {n: f["referenceTo"] for n, f in fields.items() if f["type"] == "reference" and f["createable"]}
        picks = {}
        for name in PICKLISTS.get(obj, []):
            if name in fields:
                picks[name] = [v["value"] for v in fields[name]["picklistValues"] if v["active"]]
        report["objects"][obj] = {"createable": d["createable"], "required": required, "picklists": picks,
                                  "createable_refs": refs}

    # Automation inventory via the admin sf CLI login (ApexTrigger isn't queryable by the integration user).
    names = "','".join(OBJECTS)
    report["automation"]["triggers"] = [
        {"name": t["Name"], "object": t["TableEnumOrId"], "namespace": t["NamespacePrefix"]}
        for t in admin_query(f"SELECT Name, TableEnumOrId, NamespacePrefix FROM ApexTrigger WHERE Status = 'Active' "
                             f"AND TableEnumOrId IN ('{names}')", tooling=True)]
    report["automation"]["flows"] = [
        {"name": f["ApiName"], "object": f["TriggerObjectOrEventLabel"], "type": f["TriggerType"], "process": f["ProcessType"]}
        for f in admin_query("SELECT ApiName, TriggerObjectOrEventLabel, TriggerType, ProcessType FROM FlowDefinitionView "
                             "WHERE IsActive = true AND TriggerType IN ('RecordAfterSave','RecordBeforeSave','RecordBeforeDelete')")
        if f["TriggerObjectOrEventLabel"] in {"Contract", "Order", "Order Product", "Order Action", "Asset",
                                              "Asset Action", "Asset State Period", "App Usage Assignment"}]

    # An existing RCA order (has OrderAction lines) and what RCA generated from it. FIELDS(STANDARD) avoids guessing names.
    orders = sf.query("SELECT FIELDS(STANDARD) FROM Order WHERE Id IN (SELECT OrderId FROM OrderAction) "
                      "AND Status = 'Activated' ORDER BY CreatedDate LIMIT 1")
    if orders:
        oid = orders[0]["Id"]
        ex = report["examples"]
        ex["order"] = orders[0]
        ex["orderActions"] = sf.query(f"SELECT FIELDS(STANDARD) FROM OrderAction WHERE OrderId = '{oid}'")
        ex["orderUsage"] = sf.query(f"SELECT FIELDS(STANDARD) FROM AppUsageAssignment WHERE RecordId = '{oid}'")
        ex["orderItems"] = sf.query(f"SELECT FIELDS(STANDARD) FROM OrderItem WHERE OrderId = '{oid}'")
        item_ids = "','".join(i["Id"] for i in ex["orderItems"])
        ex["assetActionSources"] = sf.query(
            f"SELECT FIELDS(STANDARD) FROM AssetActionSource WHERE ReferenceEntityItemId IN ('{item_ids}')")
        action_ids = "','".join({s["AssetActionId"] for s in ex["assetActionSources"]})
        ex["assetActions"] = sf.query(f"SELECT FIELDS(STANDARD) FROM AssetAction WHERE Id IN ('{action_ids}')")
        asset_ids = "','".join({a["AssetId"] for a in ex["assetActions"]})
        ex["assets"] = sf.query(f"SELECT FIELDS(STANDARD) FROM Asset WHERE Id IN ('{asset_ids}')")
        ex["assetStatePeriods"] = sf.query(f"SELECT FIELDS(STANDARD) FROM AssetStatePeriod WHERE AssetId IN ('{asset_ids}')")
        if orders[0].get("ContractId"):
            ex["contract"] = sf.query(f"SELECT FIELDS(STANDARD) FROM Contract WHERE Id = '{orders[0]['ContractId']}'")
            ex["contractUsageRows"] = sf.query(
                f"SELECT FIELDS(STANDARD) FROM AppUsageAssignment WHERE RecordId = '{orders[0]['ContractId']}'")
    report["examples"]["contractUsage"] = sf.query(
        "SELECT AppUsageType, COUNT(Id) n FROM AppUsageAssignment WHERE RecordId IN (SELECT Id FROM Contract) GROUP BY AppUsageType")
    report["examples"]["orderUsageTypes"] = sf.query(
        "SELECT AppUsageType, COUNT(Id) n FROM AppUsageAssignment WHERE RecordId IN (SELECT Id FROM Order) GROUP BY AppUsageType")

    path = OUT / "step0_inventory.json"
    path.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    for obj, info in report["objects"].items():
        print(f"{obj}: {info.get('error') or ('required=' + str(info['required']) + ' picklists=' + json.dumps(info['picklists']))}")
    print("triggers:", report["automation"]["triggers"])
    print("flows:", report["automation"]["flows"])
    print("written", path)


if __name__ == "__main__":
    main()
