"""Phase 41d: discovery, classification, fingerprints, journal and capture/backup, offline against a fake org."""
import io
import json
import re
import zipfile

import pytest

from app.automation import backup, handlers
from app.automation.discover import classify, discover
from app.automation.handlers import MissingMetadata
from app.automation.journal import Journal
from app.automation.models import (APEX_TRIGGER, DEACTIVATE, EXCLUDED, FLOW, MANAGED, PROCESS_BUILDER, REPORT_ONLY,
                                   SCHEDULED, VALIDATION_RULE, Component, Version)
from app.automation.snapshot import WrongOrg, capture

from tests.automation_fakes import ORG, ORIGINAL_FILES, QLI_OBJECT, FakeOrg, make_zip  # noqa: F401


def run(org, tmp_path):
    return capture(org, tmp_path / "backups", tmp_path / "automation.db", "00DdN000012SXAg")


# ---------------- discovery ----------------

def test_discovery_tags_every_automation_in_scope():
    d = discover(FakeOrg())
    got = {(c.type, c.full_name): c.action for c in d.components}
    assert got == {
        (VALIDATION_RULE, "QuoteLineItem.Price_Override_Not_Negative"): DEACTIVATE,
        (VALIDATION_RULE, "Order.SBQQ__Validate_billing_type"): MANAGED,
        (APEX_TRIGGER, "RLM_QuoteLineItemRampTrigger"): DEACTIVATE,
        (APEX_TRIGGER, "ContractRecordTypeTrigger"): EXCLUDED,
        (APEX_TRIGGER, "SBQQ__OrderAfter"): MANAGED,
        (FLOW, "RLM_Update_Quote_Billing_Info_From_Opportunity_Account"): DEACTIVATE,
        (FLOW, "RLM_Submit_Order_on_Activation"): EXCLUDED,
        (FLOW, "RLM_Auto_Renew"): REPORT_ONLY,
        (FLOW, "runtime_industries_recurrence__Recurrence"): MANAGED,
    }  # out of scope: Renewal_Cross_Sell_Rule__c rule, AccountTrigger, the Invoice flow; screen flows never listed
    assert d.unmatched_exclusions == ["Flow:No_Such_Flow"]
    assert [c.action for c in d.components] == sorted([c.action for c in d.components],
                                                       key=[DEACTIVATE, EXCLUDED, MANAGED, REPORT_ONLY].index)


def test_flows_keep_every_version_and_the_active_number():
    d = discover(FakeOrg())
    f = next(c for c in d.components if c.full_name.startswith("RLM_Update_Quote"))
    assert [v.number for v in f.versions] == [1, 2, 3]
    assert [v.is_active for v in f.versions] == [False, True, False]
    assert f.active_version == 2 and f.active_version_id == "301A2" and f.salesforce_id == "300dN00000SSrivQAD"
    packaged = next(c for c in d.components if c.namespace == "runtime_industries_recurrence")
    assert packaged.versions == []  # its DurableId is not an Id: never put in the version query


def _text_lengths(obj: str) -> dict[str, int]:
    from pathlib import Path
    folder = Path(__file__).resolve().parents[2] / "force-app/main/default/objects" / obj / "fields"
    out = {}
    for f in folder.glob("*.field-meta.xml"):
        m = re.search(r"<length>(\d+)</length>", f.read_text(encoding="utf-8"))
        if m:
            out[f.name.split(".")[0]] = int(m.group(1))
    return out


def test_every_row_fits_the_deployed_field_lengths():
    # live 41d: a packaged flow's namespace (29 chars) and name-like DurableId broke the component insert
    from app.automation import store
    d = discover(FakeOrg())
    comp_len, ver_len = _text_lengths("Automation_Component__c"), _text_lengths("Automation_Version__c")
    for c in d.components:
        row = store.component_row("a0X000000000001AAA", c)
        for field, value in row.items():
            if isinstance(value, str) and field in comp_len:
                assert len(value) <= comp_len[field], (c.full_name, field, value)
        for v in c.versions:
            for field, value in store.version_row("a0Y000000000001AAA", v).items():
                if isinstance(value, str) and field in ver_len:
                    assert len(value) <= ver_len[field], (c.full_name, field, value)
    packaged = next(c for c in d.components if c.namespace == "runtime_industries_recurrence")
    assert store.component_row("a0X000000000001AAA", packaged)["Salesforce_Id__c"] is None


def test_exclusion_reason_and_process_builder_matches_flow_entry():
    pb = Component(type=PROCESS_BUILDER, full_name="Quote_Process", object="Quote", namespace=None, salesforce_id="300P")
    managed = Component(type=FLOW, full_name="SBQQ__X", object="Quote", namespace="SBQQ", salesforce_id="300M")
    sched = Component(type=FLOW, full_name="Nightly", object=None, namespace=None, salesforce_id="300S",
                      trigger_kind=SCHEDULED)
    unmatched = classify([pb, managed, sched], {("Flow", "Quote_Process"): "keep", ("Flow", "Gone"): "old"})
    assert (pb.action, pb.exclusion_reason) == (EXCLUDED, "keep")
    assert managed.action == MANAGED and sched.action == REPORT_ONLY
    assert unmatched == ["Flow:Gone"]


def test_empty_scope_is_refused():
    org = FakeOrg()
    org.scope = []
    with pytest.raises(RuntimeError, match="no active object"):
        discover(org)


# ---------------- fingerprints ----------------

def test_validation_rule_fingerprint_covers_only_its_own_rule():
    c = Component(type=VALIDATION_RULE, full_name="QuoteLineItem.Price_Override_Not_Negative", object="QuoteLineItem",
                  namespace=None, salesforce_id="03d1", versions=[Version("03d1", "Active", True)])
    files = {"objects/QuoteLineItem.object": QLI_OBJECT.encode()}
    handlers.ValidationRuleHandler().fingerprint(c, files)
    first = c.sha256
    assert "Price_Override_Not_Negative" in c.versions[0].excerpt and "Other_Rule" not in c.versions[0].excerpt
    files["objects/QuoteLineItem.object"] = QLI_OBJECT.replace("<errorConditionFormula>false", "<errorConditionFormula>true").encode()
    handlers.ValidationRuleHandler().fingerprint(c, files)
    assert c.sha256 == first  # another rule changed: this rule's fingerprint does not
    files["objects/QuoteLineItem.object"] = QLI_OBJECT.replace("UnitPrice &lt; 0", "UnitPrice &lt; 1").encode()
    handlers.ValidationRuleHandler().fingerprint(c, files)
    assert c.sha256 != first


def test_missing_metadata_is_an_error():
    c = Component(type=APEX_TRIGGER, full_name="T", object="Quote", namespace=None, salesforce_id="01q",
                  versions=[Version("01q", "Active", True)])
    with pytest.raises(MissingMetadata):
        handlers.ApexTriggerHandler().fingerprint(c, {"triggers/T.trigger": b"x"})


# ---------------- capture ----------------

def test_capture_records_backs_up_twice_and_switches_nothing_off(tmp_path):
    org = FakeOrg()
    res = run(org, tmp_path)

    snap = org.snapshot()
    assert snap["Status__c"] == "Captured" and snap["Backup_File_Id__c"] == res.backup_file_id
    # two retrieves: rules and triggers (original.zip, what a restore deploys), flows apart (flows.zip, never deployed)
    assert org.retrieved == [{"ApexTrigger": ["RLM_QuoteLineItemRampTrigger"],
                              "ValidationRule": ["QuoteLineItem.Price_Override_Not_Negative"]},
                             {"Flow": ["RLM_Update_Quote_Billing_Info_From_Opportunity_Account"]}]

    comps = list(org.records["Automation_Component__c"].values())
    assert len(comps) == 9 and all(c["State__c"] == "Captured" for c in comps)
    assert len({c["Unique_Key__c"] for c in comps}) == 9
    deact = [c for c in comps if c["Action__c"] == DEACTIVATE]
    assert len(deact) == 3 and all(c.get("Original_Sha256__c") for c in deact)
    flow = next(c for c in comps if c["Full_Name__c"].startswith("RLM_Update_Quote"))
    assert flow["Original_Active_Version__c"] == 2
    versions = list(org.records["Automation_Version__c"].values())
    assert len([v for v in versions if v["Component__c"] == flow["Id"]]) == 3

    # local copy: original.zip is byte-identical to what the org returned, and every file matches the manifest
    folder = res.backup_folder
    original = backup.unzip((folder / "original.zip").read_bytes())
    assert not any(n.startswith("flows/") for n in original)
    assert "Other_Rule" not in original["objects/QuoteLineItem.object"].decode()  # only the rules asked for
    assert original["triggers/RLM_QuoteLineItemRampTrigger.trigger"] ==         ORIGINAL_FILES["triggers/RLM_QuoteLineItemRampTrigger.trigger"].encode()
    assert list(backup.unzip((folder / "flows.zip").read_bytes())) == [
        "package.xml", "flows/RLM_Update_Quote_Billing_Info_From_Opportunity_Account.flow"]
    manifest = json.loads((folder / "manifest.json").read_text())
    assert backup.verify_local(folder, manifest) == []
    assert snap["Backup_Sha256__c"] == manifest["original.zip"]
    plan = json.loads((folder / "restore_plan.json").read_text())
    assert plan["metadata"]["members"] == {"ApexTrigger": ["RLM_QuoteLineItemRampTrigger"],
                                           "ValidationRule": ["QuoteLineItem.Price_Override_Not_Negative"]}
    assert plan["flows"] == [{"full_name": "RLM_Update_Quote_Billing_Info_From_Opportunity_Account",
                              "definition_id": "300dN00000SSrivQAD", "version_number": 2, "version_id": "301A2"}]
    # Salesforce copy: the same five files
    stored = backup.unzip(org.files[res.backup_file_id])
    assert backup.verify_files(stored, manifest) == []

    steps = [(j["Step__c"], j["Status__c"]) for j in org.journal()]
    assert steps == [("DISCOVER", "Succeeded"), ("RETRIEVE", "Succeeded"), ("RETRIEVE", "Succeeded"),
                     ("BACKUP", "Succeeded")]


def test_incomplete_retrieve_abandons_the_snapshot(tmp_path):
    org = FakeOrg()
    del org.retrieve_files["triggers/RLM_QuoteLineItemRampTrigger.trigger-meta.xml"]
    with pytest.raises(MissingMetadata):
        run(org, tmp_path)
    snap = org.snapshot()
    assert snap["Status__c"] == "Abandoned" and "MissingMetadata" in snap["Error__c"]
    assert org.files == {} and "Automation_Component__c" not in org.records
    assert [(j["Step__c"], j["Status__c"]) for j in org.journal()][-1] == ("RETRIEVE", "Failed")


def test_a_file_that_does_not_read_back_identically_abandons_the_snapshot(tmp_path):
    org = FakeOrg()
    org.corrupt_download = True
    with pytest.raises(RuntimeError, match="does not match"):
        run(org, tmp_path)
    assert org.snapshot()["Status__c"] == "Abandoned"
    assert [(j["Step__c"], j["Status__c"]) for j in org.journal()][-1] == ("BACKUP", "Failed")


def test_wrong_org_writes_nothing(tmp_path):
    org = FakeOrg(org_id="00D000000000001AAA")
    with pytest.raises(WrongOrg):
        run(org, tmp_path)
    assert org.records == {}


def test_nothing_to_switch_off_still_captures(tmp_path):
    org = FakeOrg()
    org.scope = ["Contract"]  # only the excluded trigger is in scope
    res = run(org, tmp_path)
    assert org.retrieved == [] and res.original_sha256 is None
    assert org.snapshot()["Status__c"] == "Captured"
    assert not (res.backup_folder / "original.zip").exists()


def test_a_backup_folder_is_never_overwritten(tmp_path):
    b = backup.build("AS-00001", None, [], {}, {})
    backup.write_local(tmp_path, b)
    with pytest.raises(FileExistsError):
        backup.write_local(tmp_path, b)


# ---------------- journal ----------------

def test_journal_writes_locally_before_the_org_and_mirrors_once(tmp_path):
    org = FakeOrg()
    j = Journal(tmp_path / "a.db", org, "local-1")
    e = j.start("DISCOVER")
    assert [(r["step"], r["status"], r["synced"]) for r in j.rows()] == [("DISCOVER", "Started", 0)]
    org.down = True
    j.attach("a1S1")                       # org unreachable: nothing lost, nothing raised
    j.finish(e, True, response={"n": 1})
    assert j.rows()[0]["synced"] == 0
    org.down = False
    assert j.sync() == 1 and j.rows()[0]["synced"] == 1
    with j.db:                              # a lost "synced" flag: re-sending is recognised as a duplicate
        j.db.execute("UPDATE journal SET synced = 0")
    assert j.sync() == 1
    assert len(org.journal()) == 1
    j.close()
