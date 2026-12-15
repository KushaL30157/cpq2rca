"""Writes the snapshot, its components and their versions to Salesforce (objects of Phase 41 section 7)."""
import re

from app.automation.models import Component

SNAPSHOT = "Automation_Snapshot__c"
COMPONENT = "Automation_Component__c"
VERSION = "Automation_Version__c"


def is_sf_id(value: str | None) -> bool:
    """A packaged flow's DurableId is its name, not an Id; such values stay in the backup only."""
    return bool(value) and re.fullmatch(r"[A-Za-z0-9]{15}(?:[A-Za-z0-9]{3})?", value) is not None


def create_snapshot(org, org_id: str, service_version: str) -> tuple[str, str]:
    ok, info = org.create_one(SNAPSHOT, {"Status__c": "Capturing", "Org_Id__c": org_id,
                                         "Service_Version__c": service_version})
    if not ok:
        raise RuntimeError(f"snapshot create rejected: {info}")
    name = org.query(f"SELECT Name FROM {SNAPSHOT} WHERE Id = '{info}'")[0]["Name"]
    return info, name


def component_row(snapshot_id: str, c: Component) -> dict:
    return {
        "Snapshot__c": snapshot_id, "Type__c": c.type, "Full_Name__c": c.full_name[:255], "Object__c": c.object,
        "Namespace__c": c.namespace, "Salesforce_Id__c": c.salesforce_id if is_sf_id(c.salesforce_id) else None, "Action__c": c.action,
        "Exclusion_Reason__c": (c.exclusion_reason or "")[:255] or None, "Original_Active__c": c.original_active,
        "Original_Active_Version__c": c.active_version, "State__c": c.state, "Original_Sha256__c": c.sha256,
        "Original_Last_Modified__c": c.last_modified, "Unique_Key__c": c.unique_key(snapshot_id)[:255],
    }


def version_row(component_id: str, v) -> dict:
    return {
        "Component__c": component_id, "Version_Number__c": v.number, "Version_Salesforce_Id__c": v.salesforce_id,
        "Status__c": v.status, "Api_Version__c": v.api_version, "Is_Active__c": v.is_active,
        "Last_Modified_Date__c": v.last_modified, "Last_Modified_By__c": (v.last_modified_by or "")[:121] or None,
        "Sha256__c": v.sha256, "Metadata_Excerpt__c": v.excerpt,
    }


def _clean(row: dict) -> dict:
    return {k: v for k, v in row.items() if v is not None}


def write_components(org, snapshot_id: str, comps: list[Component]) -> None:
    ids = org.create(COMPONENT, [_clean(component_row(snapshot_id, c)) for c in comps])
    for c, i in zip(comps, ids):
        c.record_id = i
    pairs = [(c, v) for c in comps for v in c.versions]
    vids = org.create(VERSION, [_clean(version_row(c.record_id, v)) for c, v in pairs])
    for (_, v), i in zip(pairs, vids):
        v.record_id = i


def update_snapshot(org, snapshot_id: str, values: dict) -> None:
    org.update(SNAPSHOT, snapshot_id, values)
