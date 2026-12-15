"""Phase 41 test double: a fake org with a live automation state that retrieve, deploy and flow activation act on."""
import io
import re
import zipfile

from app.automation.backup import package_xml
from app.automation.handlers import drop_blocks
from app.automation.metadata_api import DeployResult, RetrieveIncomplete

ORG = "00DdN000012SXAgUAK"

QLI_OBJECT = """<?xml version="1.0" encoding="UTF-8"?>
<CustomObject xmlns="http://soap.sforce.com/2006/04/metadata">
    <validationRules>
        <fullName>Price_Override_Not_Negative</fullName>
        <active>true</active>
        <errorConditionFormula>UnitPrice &lt; 0</errorConditionFormula>
    </validationRules>
    <validationRules>
        <fullName>Other_Rule</fullName>
        <active>true</active>
        <errorConditionFormula>false</errorConditionFormula>
    </validationRules>
</CustomObject>
"""


def unzip(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return {n: z.read(n) for n in z.namelist()}


def make_zip(files: dict[str, str | bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n, b in files.items():
            z.writestr(n, b)
    return buf.getvalue()


ORIGINAL_FILES = {
    "package.xml": "<Package/>",
    "objects/QuoteLineItem.object": QLI_OBJECT,
    "triggers/RLM_QuoteLineItemRampTrigger.trigger": "trigger RLM_QuoteLineItemRampTrigger on QuoteLineItem (before insert) {}",
    "triggers/RLM_QuoteLineItemRampTrigger.trigger-meta.xml": "<ApexTrigger><status>Active</status></ApexTrigger>",
    "flows/RLM_Update_Quote_Billing_Info_From_Opportunity_Account.flow": "<Flow><status>Active</status></Flow>",
}


class FakeOrg:
    def __init__(self, org_id=ORG):
        self.org_id = org_id
        self.records: dict[str, dict[str, dict]] = {}
        self.files: dict[str, bytes] = {}
        self.retrieved: list[dict] = []
        self.retrieve_files = dict(ORIGINAL_FILES)    # the org's live metadata
        self.deploys: list[dict] = []
        self.deploy_failures = 0
        self.flow_calls: list[tuple] = []
        self.flow_failures = 0
        self.flow_hook = None
        self.ignore_deploys = False       # a deploy that reports success but changes nothing
        self.flow_versions = {"301A1": ("300dN00000SSrivQAD", 1), "301A2": ("300dN00000SSrivQAD", 2),
                              "301A3": ("300dN00000SSrivQAD", 3)}
        self.flow_active = {"300dN00000SSrivQAD": "301A2"}
        self.corrupt_download = False
        self.down = False
        self.seq = 0
        self.scope = ["Quote", "QuoteLineItem", "Order", "Contract", "Asset"]
        self.exclusions = [
            {"Type__c": "ApexTrigger", "Full_Name__c": "ContractRecordTypeTrigger", "Reason__c": "D-160"},
            {"Type__c": "Flow", "Full_Name__c": "RLM_Submit_Order_on_Activation", "Reason__c": "assets"},
            {"Type__c": "Flow", "Full_Name__c": "No_Such_Flow", "Reason__c": "stale"},
        ]

    # ---- reads ----
    def query(self, soql: str) -> list[dict]:
        if "Automation_Scope_Object__mdt" in soql:
            return [{"Object_API_Name__c": o} for o in self.scope]
        if "Automation_Exclusion__mdt" in soql:
            return list(self.exclusions)
        if "FROM ApexTrigger WHERE Id IN" in soql:      # 41f: the trigger's own Status flag, from the live meta
            meta = self.retrieve_files.get("triggers/RLM_QuoteLineItemRampTrigger.trigger-meta.xml", "")
            status = "Active" if "<status>Active</status>" in meta else "Inactive"
            return [{"Id": "01q1", "Status": status}] if "'01q1'" in soql else []
        m = re.search(r"FROM Automation_Snapshot__c WHERE Status__c IN \((.*?)\)", soql)
        if m:
            wanted = set(re.findall(r"'([^']+)'", m.group(1)))
            return [r for r in self.records.get("Automation_Snapshot__c", {}).values() if r.get("Status__c") in wanted]
        if "FROM ApexTrigger" in soql:
            return [
                {"Id": "01q1", "Name": "RLM_QuoteLineItemRampTrigger", "TableEnumOrId": "QuoteLineItem", "NamespacePrefix": None,
                 "ApiVersion": 67.0, "LastModifiedDate": "2026-08-24T05:58:18.000+0000", "Body": "trigger ..."},
                {"Id": "01q2", "Name": "ContractRecordTypeTrigger", "TableEnumOrId": "Contract", "NamespacePrefix": None,
                 "ApiVersion": 68.0, "Body": "trigger ..."},
                {"Id": "01q3", "Name": "OrderAfter", "TableEnumOrId": "Order", "NamespacePrefix": "SBQQ", "ApiVersion": 50.0,
                 "Body": "(hidden)"},
                {"Id": "01q4", "Name": "AccountTrigger", "TableEnumOrId": "Account", "NamespacePrefix": None, "ApiVersion": 60.0},
            ]
        if "FROM FlowDefinitionView" in soql:
            return [
                {"ApiName": "RLM_Update_Quote_Billing_Info_From_Opportunity_Account", "DurableId": "300dN00000SSrivQAD", "ProcessType":
                 "AutoLaunchedFlow", "TriggerType": "RecordAfterSave", "TriggerObjectOrEventId": "Quote", "ActiveVersionId": "301A2"},
                {"ApiName": "RLM_Submit_Order_on_Activation", "DurableId": "300dN00000SSriyQAD", "ProcessType": "AutoLaunchedFlow",
                 "TriggerType": "RecordAfterSave", "TriggerObjectOrEventId": "Order", "ActiveVersionId": "301B1"},
                {"ApiName": "RLM_Auto_Renew", "DurableId": "300dN00000SSrjDQAT", "ProcessType": "AutoLaunchedFlow", "TriggerType": "Scheduled",
                 "TriggerObjectOrEventId": None, "ActiveVersionId": "301C1"},
                {"ApiName": "Invoice_Flow", "DurableId": "300dN00000SSrizQAD", "ProcessType": "AutoLaunchedFlow", "TriggerType": "RecordAfterSave",
                 "TriggerObjectOrEventId": "Invoice", "ActiveVersionId": "301D1"},
                {"ApiName": "Screen_Flow", "DurableId": "300dN00000SSrj1QAD", "ProcessType": "Flow", "TriggerType": None,
                 "TriggerObjectOrEventId": None, "ActiveVersionId": "301E1"},
                {"ApiName": "Recurrence", "DurableId": "runtime_industries_recurrence__Orch", "ProcessType": "AutoLaunchedFlow",
                 "TriggerType": "Scheduled", "TriggerObjectOrEventId": None, "NamespacePrefix": "runtime_industries_recurrence",
                 "ActiveVersionId": "runtime_industries_recurrence__Orch-1"},
            ]
        if "MAX(Sequence__c)" in soql:
            sid = re.search(r"Snapshot__c = '(\w+)'", soql).group(1)
            seqs = [r["Sequence__c"] for r in self.records.get("Automation_Execution_Journal__c", {}).values()
                    if r["Snapshot__c"] == sid]
            return [{"m": max(seqs) if seqs else None}]
        m = re.search(r"FROM Automation_Snapshot__c WHERE Name = '([\w-]+)'", soql)
        if m:
            return [r for r in self.records.get("Automation_Snapshot__c", {}).values() if r.get("Name") == m.group(1)]
        m = re.search(r"FROM Automation_Component__c WHERE Snapshot__c = '(\w+)'", soql)
        if m:
            return [r for r in self.records.get("Automation_Component__c", {}).values() if r["Snapshot__c"] == m.group(1)]
        m = re.search(r"FROM Migration_Batch__c WHERE \(Automation_Snapshot__c = '(\w+)'(?: OR Id IN \((.*?)\))?\)", soql)
        if m:                                           # 41h: the batches of an orphaned window
            held = set(re.findall(r"'(\w+)'", m.group(2) or ""))
            return [r for rid, r in self.records.get("Migration_Batch__c", {}).items()
                    if r.get("Automation_Snapshot__c") == m.group(1) or rid in held]
        m = re.search(r"FROM Migration_Job__c WHERE Migration_Batch__c = '(\w+)'", soql)
        if m:
            return [r for r in self.records.get("Migration_Job__c", {}).values() if r["Migration_Batch__c"] == m.group(1)]
        m = re.search(r"FROM (\w+) WHERE Id = '(\w+)'", soql)
        if m and m.group(1) in self.records:
            r = self.records[m.group(1)].get(m.group(2))
            return [r] if r else []
        raise AssertionError(f"unexpected query: {soql}")

    def tooling_query(self, soql: str) -> list[dict]:
        if "FROM ValidationRule WHERE Id IN" in soql:   # 41f: the rule's own Active flag, from the live file
            obj = self.retrieve_files.get("objects/QuoteLineItem.object", "")
            m = re.search(r"<fullName>Price_Override_Not_Negative</fullName>\s*<active>(\w+)</active>", obj)
            return [{"Id": "03d1", "Active": m.group(1) == "true"}] if m and "'03d1'" in soql else []
        if "FROM ValidationRule" in soql:
            return [
                {"Id": "03d1", "ValidationName": "Price_Override_Not_Negative", "NamespacePrefix": None,
                 "EntityDefinition": {"QualifiedApiName": "QuoteLineItem"}, "LastModifiedDate": "2026-01-01T00:00:00.000+0000"},
                {"Id": "03d2", "ValidationName": "Validate_billing_type", "NamespacePrefix": "SBQQ",
                 "EntityDefinition": {"QualifiedApiName": "Order"}},
                {"Id": "03d3", "ValidationName": "Products_Required", "NamespacePrefix": None,
                 "EntityDefinition": {"QualifiedApiName": "Renewal_Cross_Sell_Rule__c"}},
            ]
        if "FROM WorkflowRule" in soql:
            return []
        if "FROM FlowDefinition WHERE Id IN" in soql:
            ids = re.findall(r"'(\w+)'", soql)
            return [{"Id": i, "ActiveVersionId": self.flow_active.get(i)} for i in ids if i in self.flow_active]
        if "FROM Flow WHERE Id IN" in soql:
            ids = re.findall(r"'(\w+)'", soql)
            return [{"Id": i, "DefinitionId": self.flow_versions[i][0], "VersionNumber": self.flow_versions[i][1]}
                    for i in ids if i in self.flow_versions]
        if "FROM Flow WHERE DefinitionId IN" in soql:
            return [
                {"Id": "301A1", "DefinitionId": "300dN00000SSrivQAD", "VersionNumber": 1, "Status": "Obsolete", "ApiVersion": 66.0},
                {"Id": "301A2", "DefinitionId": "300dN00000SSrivQAD", "VersionNumber": 2, "Status": "Active", "ApiVersion": 67.0},
                {"Id": "301A3", "DefinitionId": "300dN00000SSrivQAD", "VersionNumber": 3, "Status": "Draft", "ApiVersion": 68.0},
                {"Id": "301B1", "DefinitionId": "300dN00000SSriyQAD", "VersionNumber": 1, "Status": "Active", "ApiVersion": 67.0},
                {"Id": "301C1", "DefinitionId": "300dN00000SSrjDQAT", "VersionNumber": 1, "Status": "Active", "ApiVersion": 67.0},
            ]
        raise AssertionError(f"unexpected tooling query: {soql}")

    def retrieve(self, members):
        """Like the org: only the requested members, from the live state; a missing one fails the whole retrieve."""
        self.retrieved.append(members)
        out = {"package.xml": package_xml({t: list(n) for t, n in members.items()}, "68.0")}
        for t, names in members.items():
            for n in names:
                if t == "ApexTrigger":
                    paths = [f"triggers/{n}.trigger", f"triggers/{n}.trigger-meta.xml"]
                elif t == "Flow":
                    paths = [f"flows/{n}.flow"]
                else:
                    obj, rule = n.split(".", 1)
                    path = f"objects/{obj}.object"
                    live = self.retrieve_files.get(path)
                    if live is None or f"<fullName>{rule}</fullName>" not in live:
                        raise RetrieveIncomplete(f"{t} {n} not found")
                    keep = set(re.findall(r"<fullName>([^<]+)</fullName>", out.get(path, ""))) | {rule}
                    out[path] = drop_blocks(live, "validationRules", keep)
                    continue
                found = [p for p in paths if p in self.retrieve_files]
                if not found:                      # gone from the org: the whole retrieve reports a problem
                    raise RetrieveIncomplete(f"{t} {n} not found")
                for p in found:                    # a file lost on the way: the fingerprint finds it missing
                    out[p] = self.retrieve_files[p]
        return "09S1", make_zip(out)

    # ---- metadata and flow writes (41e) ----
    def deploy(self, zip_bytes, check_only, test_level="NoTestRun", tests=None):
        self.deploys.append({"check_only": check_only, "test_level": test_level, "tests": tests,
                             "files": unzip(zip_bytes)})
        job = f"0Af{len(self.deploys):05d}"
        if self.deploy_failures:
            self.deploy_failures -= 1
            return DeployResult(job, False, "Failed", check_only, test_level, ["boom"], [], 0)
        if not check_only and not self.ignore_deploys:
            for path, data in unzip(zip_bytes).items():
                if path == "package.xml":
                    continue
                text = data.decode("utf-8")
                if path.startswith("objects/") and path in self.retrieve_files:
                    live = self.retrieve_files[path]
                    for block in re.findall(r"<validationRules>.*?</validationRules>", text, re.S):
                        name = re.search(r"<fullName>([^<]+)</fullName>", block).group(1)
                        old = re.search(rf"<validationRules>\s*<fullName>{name}</fullName>.*?</validationRules>",
                                        live, re.S)
                        live = live.replace(old.group(0), block) if old else live
                    self.retrieve_files[path] = live
                else:
                    self.retrieve_files[path] = text
        return DeployResult(job, True, "Succeeded", check_only, test_level, [], [], 0)

    def flow_set_active_version(self, definition_id, version_number):
        if self.flow_hook:
            self.flow_hook(definition_id, version_number)
        self.flow_calls.append((definition_id, version_number))
        if self.flow_failures:
            self.flow_failures -= 1
            raise RuntimeError("FlowDefinition PATCH HTTP 500")
        versions = {num: vid for vid, (d, num) in self.flow_versions.items() if d == definition_id}
        self.flow_active[definition_id] = versions.get(version_number) if version_number else None

    # ---- switch-off helpers for tests (41f does this for real) ----
    def switch_off_rule(self, rule="Price_Override_Not_Negative"):
        path = "objects/QuoteLineItem.object"
        live = self.retrieve_files[path]
        block = re.search(rf"<validationRules>\s*<fullName>{rule}</fullName>.*?</validationRules>", live, re.S).group(0)
        self.retrieve_files[path] = live.replace(block, block.replace("<active>true</active>", "<active>false</active>"))

    def switch_off_trigger(self, name="RLM_QuoteLineItemRampTrigger"):
        p = f"triggers/{name}.trigger-meta.xml"
        self.retrieve_files[p] = self.retrieve_files[p].replace("<status>Active</status>", "<status>Inactive</status>")

    # ---- writes ----
    def _new(self, sobject, row):
        self.seq += 1
        rid = f"{sobject[:3]}{self.seq:05d}"
        rec = {"Id": rid, **row}
        if sobject == "Automation_Snapshot__c":
            rec["Name"] = f"AS-{self.seq:05d}"
        self.records.setdefault(sobject, {})[rid] = rec
        return rid

    def create(self, sobject, rows):
        return [self._new(sobject, r) for r in rows]

    def create_one(self, sobject, row):
        if self.down:
            raise ConnectionError("org down")
        key = row.get("Idempotency_Key__c")
        if key and any(r.get("Idempotency_Key__c") == key for r in self.records.get(sobject, {}).values()):
            return False, "DUPLICATE_VALUE"
        return True, self._new(sobject, row)

    def update(self, sobject, rid, values):
        self.records[sobject][rid].update(values)

    def upload_file(self, title, filename, data, parent_id):
        fid = f"068{len(self.files):05d}"
        self.files[fid] = data
        return fid

    def download_file(self, fid):
        return b"tampered" if self.corrupt_download else self.files[fid]

    # ---- helpers ----
    def snapshot(self):
        return next(iter(self.records["Automation_Snapshot__c"].values()))

    def journal(self):
        return sorted(self.records.get("Automation_Execution_Journal__c", {}).values(), key=lambda r: r["Sequence__c"])


