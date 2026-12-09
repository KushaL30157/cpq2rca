"""Phase 36: the Review Mapping endpoints (D-151 built-in, D-152/D-153 custom). Mounted in main.py behind the bearer token.

GET  /v1/mappings                         built-in catalog + custom rows (custom from the in-memory cache, cache.py)
GET  /v1/mappings/candidates?pair=        fields the user may pick, from the integration user's describes
POST /v1/mappings/custom/validate         dry run: {ok, issues, resolved}
POST /v1/mappings/custom                  201 created / 422 issues / 409 duplicate target
POST /v1/mappings/custom/{id}/deactivate
DELETE /v1/mappings/custom/{id}?orgId=
POST /v1/mappings/reload                  re-read Migration_Field_Mapping__c into the cache

The custom endpoints call Salesforce synchronously (describes, one write): an explicit exception to D-47 (D-153).
"""
import json
import logging
import re

from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.core.config import get_settings
from app.mappings import catalog, rules, store
from app.mappings.cache import CACHE
from app.sf import rest
from app.sf.auth import SalesforceClient

log = logging.getLogger("migration.mappings")
router = APIRouter()

_RECORD_ID = re.compile(r"^[A-Za-z0-9]{15}([A-Za-z0-9]{3})?$")
_USER_ID = re.compile(r"^005[A-Za-z0-9]{12}([A-Za-z0-9]{3})?$")
UNPROCESSABLE = 422


def sf_client() -> SalesforceClient:
    """Monkeypatched in the offline tests."""
    return SalesforceClient()


class CustomMappingIn(BaseModel):
    orgId: str
    requestedBy: str
    pair: str
    mappingType: str
    targetField: str
    sourceField: str | None = None
    constantValue: str | None = None
    description: str | None = None

    def spec(self) -> rules.Spec:
        return rules.Spec(pair=self.pair, mapping_type=self.mappingType, target_field=(self.targetField or "").strip(),
                          source_field=(self.sourceField or "").strip() or None,
                          constant_value=self.constantValue if self.constantValue not in ("",) else None,
                          description=(self.description or "").strip() or None)


class MappingActionIn(BaseModel):
    orgId: str
    requestedBy: str


# ------------------------------------------------------------------ guards

def _enabled() -> None:
    if not get_settings().custom_mappings_enabled:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Custom mappings are not enabled on this service")


def _org(org_id: str) -> None:
    if (org_id or "")[:15] != get_settings().expected_org_id[:15]:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Unexpected org")


def _user(user_id: str) -> None:
    if not _USER_ID.match(user_id or ""):
        raise HTTPException(UNPROCESSABLE, "requestedBy must be a User Id")


def _pair(key: str) -> rules.Pair:
    pair = rules.PAIRS.get(key)
    if pair is None:
        raise HTTPException(UNPROCESSABLE,
                            f"pair must be one of {', '.join(rules.PAIRS)}")
    return pair


def _loaded() -> None:
    try:
        CACHE.ensure_loaded(sf_client)
    except Exception:  # noqa: BLE001
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                            f"Custom mappings could not be loaded from Salesforce: {CACHE.error}")


def _record(record_id: str) -> dict:
    if not _RECORD_ID.match(record_id or ""):
        raise HTTPException(UNPROCESSABLE, "Not a record Id")
    _loaded()
    record = CACHE.get(record_id)
    if record is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No custom mapping with this Id (built-in rows can't be changed)")
    return record


def _fields(sf: SalesforceClient, sobject: str) -> dict[str, dict] | None:
    describe = rest.describe(sf, sobject)
    if describe is None:
        return None
    return {f["name"]: f for f in describe.get("fields", []) if not f.get("deprecatedAndHidden")}


def _write(action):
    """Runs a Salesforce write; a refusal is a 502 with the reason, and the cache is not touched."""
    try:
        return action()
    except (store.Duplicate, store.NotFound):
        raise
    except Exception as e:  # noqa: BLE001
        log.warning("custom mapping write failed: %s", e)
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Salesforce refused the change: {e}")


# ------------------------------------------------------------------ JSON

def custom_row(r: dict) -> dict:
    field_copy = r.get("Mapping_Type__c") == rules.FIELD_COPY
    return {
        "key": r["Id"], "id": r["Id"], "name": r.get("Name"), "origin": "custom", "active": bool(r.get("Active__c")),
        "mappingType": r.get("Mapping_Type__c"), "kind": catalog.DIRECT if field_copy else catalog.CONSTANT,
        "sourceField": r.get("Source_Field__c") if field_copy else None,
        "targetField": r.get("Target_Field__c"), "constantValue": r.get("Constant_Value__c"),
        "description": r.get("Description__c"), "paths": [],
        "requestedBy": r.get("Requested_By__r.Name"), "requestedAt": r.get("Requested_At__c"),
        "deactivatedBy": r.get("Deactivated_By__r.Name"), "deactivatedAt": r.get("Deactivated_At__c"),
    }


def _pair_key(partition: str, obj: dict) -> str | None:
    for p in rules.PAIRS.values():
        if p.partition == partition and p.source_object == obj["sourceObject"] and p.target_object == obj["targetObject"]:
            return p.key
    return None


@router.get("/v1/mappings")
def get_mappings(includeInactive: bool = False) -> dict:
    """Phase 36: the CPQ -> RCA field mapping per migration (endpoint) and object. Built-in rows from code (D-151);
    custom rows from the in-memory cache (D-153). A cache load failure still answers 200, with customError."""
    enabled = get_settings().custom_mappings_enabled
    body = catalog.as_json()
    body["customEnabled"] = enabled
    body["customError"] = None
    records: list[dict] = []
    if enabled:
        try:
            CACHE.ensure_loaded(sf_client)
            records = CACHE.records(include_inactive=includeInactive)
        except Exception:  # noqa: BLE001
            body["customError"] = f"Custom mappings could not be loaded from Salesforce: {CACHE.error}"
    body["version"] = CACHE.version
    for p in body["partitions"]:
        for o in p["objects"]:
            pair = _pair_key(p["key"], o)
            o["pair"] = pair
            o["editable"] = bool(enabled and pair)
            if pair:
                picklist = rules.PAIRS[pair].picklist
                o["rows"].extend(custom_row(r) for r in records if r.get("Pair__c") == picklist)
    return body


@router.get("/v1/mappings/candidates")
def get_candidates(pair: str = Query(...)) -> dict:
    _enabled()
    p = _pair(pair)
    _loaded()
    sf = sf_client()
    sources, targets = _fields(sf, p.source_object), _fields(sf, p.target_object)
    return {
        "pair": p.key, "sourceObject": p.source_object, "targetObject": p.target_object,
        "sources": rules.source_candidates(sources or {}),
        "targets": rules.target_candidates(p, targets or {}, CACHE.active_targets(p.target_object)),
        "builtinTargets": sorted(rules.builtin_targets(p)),
    }


def _validate(body: CustomMappingIn, sf: SalesforceClient) -> rules.Result:
    spec = body.spec()
    pair = rules.PAIRS.get(spec.pair)
    if pair is None:
        return rules.check(spec, None, None, set())
    targets = _fields(sf, pair.target_object)
    sources = _fields(sf, pair.source_object) if spec.mapping_type == rules.FIELD_COPY else {}
    return rules.check(spec, sources, targets, CACHE.active_targets(pair.target_object))


@router.post("/v1/mappings/custom/validate")
def validate_mapping(body: CustomMappingIn) -> dict:
    _enabled()
    _org(body.orgId)
    _loaded()
    return _validate(body, sf_client()).as_json()


@router.post("/v1/mappings/custom", status_code=status.HTTP_201_CREATED)
def create_mapping(body: CustomMappingIn):
    _enabled()
    _org(body.orgId)
    _user(body.requestedBy)
    _loaded()
    sf = sf_client()
    with CACHE.lock:      # validate + write + cache update as one step
        result = _validate(body, sf)
        if not result.ok:
            return JSONResponse(status_code=UNPROCESSABLE, content=result.as_json())
        spec, pair = body.spec(), rules.PAIRS[body.pair]
        try:
            record = _write(lambda: store.create(sf, pair, spec.mapping_type, spec.target_field,
                                  spec.source_field if spec.mapping_type == rules.FIELD_COPY else None,
                                  result.resolved.get("constantValue"), spec.description, body.requestedBy,
                                  json.dumps(result.resolved, sort_keys=True)))
        except store.Duplicate:
            return JSONResponse(status_code=status.HTTP_409_CONFLICT, content={
                "ok": False, "issues": [{"rule": "TARGET_DUPLICATE", "message":
                                         f"Another active custom mapping already writes {pair.target_object}."
                                         f"{spec.target_field}."}]})
        CACHE.put(record)
    log.info("custom mapping %s added: %s.%s (%s) by %s", record.get("Name"), pair.target_object, spec.target_field,
             spec.mapping_type, body.requestedBy)
    return {"ok": True, "mapping": custom_row(record), "version": CACHE.version}


@router.post("/v1/mappings/custom/{record_id}/deactivate")
def deactivate_mapping(record_id: str, body: MappingActionIn) -> dict:
    _enabled()
    _org(body.orgId)
    _user(body.requestedBy)
    record = _record(record_id)
    if not record.get("Active__c"):
        raise HTTPException(status.HTTP_409_CONFLICT, f"{record.get('Name')} is already deactivated")
    with CACHE.lock:
        updated = _write(lambda: store.deactivate(sf_client(), record_id, body.requestedBy))
        CACHE.put(updated)
    log.info("custom mapping %s deactivated by %s", record.get("Name"), body.requestedBy)
    return {"ok": True, "mapping": custom_row(updated), "version": CACHE.version}


@router.delete("/v1/mappings/custom/{record_id}")
def delete_mapping(record_id: str, orgId: str = Query(...), requestedBy: str = Query(...)) -> dict:
    _enabled()
    _org(orgId)
    _user(requestedBy)
    record = _record(record_id)
    with CACHE.lock:
        try:
            _write(lambda: store.delete(sf_client(), record_id))
        except store.NotFound:
            pass          # already gone in Salesforce: drop it from the cache too
        CACHE.remove(record_id)
    log.info("custom mapping %s deleted by %s", record.get("Name"), requestedBy)
    return {"ok": True, "deleted": record_id, "version": CACHE.version}


class ReloadIn(BaseModel):
    orgId: str


@router.post("/v1/mappings/reload")
def reload_mappings(body: ReloadIn) -> dict:
    _enabled()
    _org(body.orgId)
    try:
        CACHE.reload(sf_client())
    except Exception:  # noqa: BLE001
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                            f"Custom mappings could not be loaded from Salesforce: {CACHE.error}")
    return {"ok": True, "count": len(CACHE.records(include_inactive=True)), "version": CACHE.version}
