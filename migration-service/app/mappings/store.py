"""Phase 36 (D-153): Salesforce I/O on Migration_Field_Mapping__c, the durable copy of the custom mappings.
Only the migration service (integration user) writes the object; cache.py keeps the working copy in memory."""
from datetime import datetime, timezone

from app.mappings.rules import PAIR_BY_PICKLIST, Pair
from app.sf import rest
from app.sf.auth import SalesforceClient

OBJECT = "Migration_Field_Mapping__c"
FIELDS = [
    "Id", "Name", "Migration__c", "Pair__c", "Mapping_Type__c", "Source_Object__c", "Source_Field__c",
    "Target_Object__c", "Target_Field__c", "Constant_Value__c", "Description__c", "Active__c", "Unique_Key__c",
    "Requested_By__c", "Requested_By__r.Name", "Requested_At__c", "Deactivated_By__c", "Deactivated_By__r.Name",
    "Deactivated_At__c",
]


class Duplicate(RuntimeError):
    """Another active mapping already holds the target (Unique_Key__c)."""


class NotFound(RuntimeError):
    pass


def unique_key(target_object: str, target_field: str) -> str:
    return f"{target_object}.{target_field}"


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000+0000")


def _flatten(row: dict) -> dict:
    """REST rows carry relationship objects; keep the record flat (Requested_By__r.Name -> key 'Requested_By__r.Name')."""
    out = {k: v for k, v in row.items() if k != "attributes" and not isinstance(v, dict)}
    for rel in ("Requested_By__r", "Deactivated_By__r"):
        out[f"{rel}.Name"] = (row.get(rel) or {}).get("Name")
    return out


def load_all(sf: SalesforceClient) -> list[dict]:
    rows = rest.query(sf, f"SELECT {', '.join(FIELDS)} FROM {OBJECT} ORDER BY Name")
    return [_flatten(r) for r in rows]


def get(sf: SalesforceClient, record_id: str) -> dict:
    rows = rest.query(sf, f"SELECT {', '.join(FIELDS)} FROM {OBJECT} WHERE Id = '{record_id}'")
    if not rows:
        raise NotFound(record_id)
    return _flatten(rows[0])


def create(sf: SalesforceClient, pair: Pair, mapping_type: str, target_field: str, source_field: str | None,
           constant_value: str | None, description: str | None, requested_by: str, snapshot: str) -> dict:
    record = {
        "Migration__c": pair.migration, "Pair__c": pair.picklist, "Mapping_Type__c": mapping_type,
        "Source_Object__c": pair.source_object, "Source_Field__c": source_field or None,
        "Target_Object__c": pair.target_object, "Target_Field__c": target_field,
        "Constant_Value__c": constant_value, "Description__c": description or None, "Active__c": True,
        "Unique_Key__c": unique_key(pair.target_object, target_field),
        "Requested_By__c": requested_by, "Requested_At__c": now(), "Validation_Snapshot__c": snapshot,
    }
    payload = [{"attributes": {"type": OBJECT}, **{k: v for k, v in record.items() if v is not None}}]
    r = sf.request("POST", "composite/sobjects", json={"allOrNone": True, "records": payload})
    if r.status_code >= 400:
        raise RuntimeError(f"{OBJECT} create failed {r.status_code}: {r.text}")
    result = r.json()[0]
    if not result.get("success"):
        codes = {e.get("statusCode") for e in result.get("errors", [])}
        if "DUPLICATE_VALUE" in codes:
            raise Duplicate(unique_key(pair.target_object, target_field))
        raise RuntimeError(f"{OBJECT} create failed: {result.get('errors')}")
    return get(sf, result["id"])


def deactivate(sf: SalesforceClient, record_id: str, user_id: str) -> dict:
    results = rest.patch_records(sf, OBJECT, [{"Id": record_id, "Active__c": False, "Unique_Key__c": None,
                                               "Deactivated_By__c": user_id, "Deactivated_At__c": now()}])
    if not results or not results[0].get("success"):
        raise RuntimeError(f"{OBJECT} deactivate failed: {results}")
    return get(sf, record_id)


def delete(sf: SalesforceClient, record_id: str) -> None:
    r = sf.request("DELETE", f"sobjects/{OBJECT}/{record_id}")
    if r.status_code == 404:
        raise NotFound(record_id)
    if r.status_code >= 400:
        raise RuntimeError(f"{OBJECT} delete failed {r.status_code}: {r.text}")


def pair_of(record: dict) -> Pair | None:
    return PAIR_BY_PICKLIST.get(record.get("Pair__c") or "")
