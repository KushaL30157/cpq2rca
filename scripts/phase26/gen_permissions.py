"""Regenerate the field permissions of Contract_Migration_Integration from the org describe (admin sf CLI login).
Writable: Contract, Order, OrderItem, Asset (the migration's targets). Read-only: the CPQ source objects it discovers.
    python scripts/phase26/gen_permissions.py"""
import json
import re
import shutil
import subprocess
from pathlib import Path

PS = Path(__file__).resolve().parents[2] / "force-app/main/default/permissionsets/Contract_Migration_Integration.permissionset-meta.xml"
WRITE = ["Contract", "Order", "OrderItem", "Asset"]
READ = ["SBQQ__Subscription__c", "SBQQ__Quote__c", "SBQQ__QuoteLine__c", "Opportunity"]
SF = shutil.which("sf") or shutil.which("sf.cmd")


def describe(obj):
    out = subprocess.run([SF, "sobject", "describe", "--sobject", obj, "--target-org", "cpq2rca", "--json"],
                         capture_output=True, text=True, encoding="utf-8").stdout
    return json.loads(out)["result"]


def blocks(obj, writable):
    d = describe(obj)
    parts_editable = {f["compoundFieldName"] for f in d["fields"] if f.get("compoundFieldName") and f["updateable"]}
    out = []
    for f in sorted(d["fields"], key=lambda f: f["name"]):
        if not f.get("permissionable") or f.get("compoundFieldName") or re.search(r"(Latitude|Longitude|GeocodeAccuracy)$", f["name"]):
            continue
        edit = writable and ((((f["updateable"] or f["createable"]) and not f["calculated"]) or f["name"] in parts_editable))
        out.append(f"    <fieldPermissions>\n        <editable>{'true' if edit else 'false'}</editable>\n"
                   f"        <field>{obj}.{f['name']}</field>\n        <readable>true</readable>\n    </fieldPermissions>")
    return out


xml = PS.read_text(encoding="utf-8")
xml = re.sub(r"\s*<fieldPermissions>.*?</fieldPermissions>", "", xml, flags=re.S)
fields = [b for o in WRITE for b in blocks(o, True)] + [b for o in READ for b in blocks(o, False)]
xml = xml.replace("    <hasActivationRequired>", "\n".join(fields) + "\n    <hasActivationRequired>", 1)
for obj in READ:
    if f"<object>{obj}</object>" not in xml:
        xml = xml.replace("    <userPermissions>", f"""    <objectPermissions>
        <allowCreate>false</allowCreate>
        <allowDelete>false</allowDelete>
        <allowEdit>false</allowEdit>
        <allowRead>true</allowRead>
        <modifyAllRecords>false</modifyAllRecords>
        <object>{obj}</object>
        <viewAllRecords>true</viewAllRecords>
    </objectPermissions>
    <userPermissions>""", 1)
PS.write_text(xml, encoding="utf-8")
print(len(fields), "field permissions")
