"""Salesforce-backed plan, Bulk manifest and rollback ledger for product batches."""
from hashlib import sha256
import json
from urllib.parse import quote

from app.contracts.soql import lit, query_in
from app.sf import rest

from .preview import canonical_json

OBJECT = "Migration_Record_Map__c"
FIELDS = ("Id, Unique_Key__c, Mapping_Key__c, Target_Id__c, Target_Object__c, "
          "Source_Id__c, Source_Object__c, Action__c, Before_Values__c, Migration_Batch__c")
ACTIONS = {"create": "Created", "reuse": "Reused", "update": "Updated", "skip": "Skipped"}
PLAN_TITLE = "D1 Execution Plan"
BULK_TITLE = "D1 Bulk "
BULK_DONE_TITLE = "D1 Bulk Recorded "
ROLLBACK_TITLE = "D1 Rollback Report"


def mapping_key(change):
    key = change["key"]
    if key.startswith("configure:"):
        key = f"configure:{change['source_id']}"
    return sha256(key.encode("utf-8")).hexdigest()


class MutationRejected(ValueError):
    """An authoritative failure of a rolled-back Salesforce composite transaction."""


def submit_composite(sf, calls):
    response = sf.request("POST", "composite", json={"allOrNone": True, "collateSubrequests": False,
                                                    "compositeRequest": calls})
    if response.status_code in (400, 403, 404):
        raise MutationRejected(f"Composite HTTP {response.status_code}: {response.text[:500]}")
    response.raise_for_status()
    rows = response.json()["compositeResponse"]
    if len(rows) != len(calls) or {r["referenceId"] for r in rows} != {c["referenceId"] for c in calls}:
        raise RuntimeError("Composite returned an incomplete response")
    failures = [r for r in rows if not 200 <= r["httpStatusCode"] < 300]
    if failures:
        raise MutationRejected("; ".join(f"{r['referenceId']}: {r['body']}" for r in failures)[:1500])
    return {r["referenceId"]: r.get("body") for r in rows}


def subrequest(sf, method, path, reference, body=None):
    request = {"method": method, "url": f"/services/data/{sf.version}/sobjects/{path}", "referenceId": reference}
    if body is not None:
        request["body"] = body
    return request


class Ledger:
    def __init__(self, sf, batch_id, job_ids=None):
        self.sf, self.batch_id = sf, batch_id
        self.job_ids = job_ids or {}
        self.rows = {}
        self.reload()

    def reload(self):
        rows = query_in(self.sf, f"SELECT {FIELDS} FROM {OBJECT} WHERE Migration_Batch__c IN {{ids}}",
                        [self.batch_id])
        self.rows = {row["Mapping_Key__c"]: row for row in rows}

    def get(self, change):
        return self.rows.get(mapping_key(change))

    def payload(self, change, target_id, before=None):
        key = mapping_key(change)
        return {
            "Unique_Key__c": f"{self.batch_id}:{key}", "Mapping_Key__c": key,
            "Migration_Batch__c": self.batch_id, "Target_Id__c": target_id, "Target_Object__c": change["object"],
            "Source_Id__c": change["source_id"], "Source_Object__c": change["source_object"],
            "Action__c": ACTIONS[change["action"]],
            "Migration_Job__c": next((self.job_ids[p] for p in change["owners"] if p in self.job_ids), None),
            "Before_Values__c": None if before is None else canonical_json(before).decode("utf-8"),
        }

    def commit(self, changes):
        """Record confirmed writes, reuses or skips with one unique ledger row per operation."""
        pending = []
        for change, target_id in changes:
            known = self.get(change)
            if known:
                if known["Target_Id__c"] != target_id or known["Action__c"] != ACTIONS[change["action"]]:
                    raise RuntimeError(f"Ledger ownership conflict for {change['key']}")
                continue
            pending.append(self.payload(change, target_id))
        for start in range(0, len(pending), rest.BATCH):
            chunk = pending[start:start + rest.BATCH]
            ids = rest.create_records(self.sf, OBJECT, chunk)
            for row, record_id in zip(chunk, ids, strict=True):
                self.rows[row["Mapping_Key__c"]] = {**row, "Id": record_id}

    def mutate(self, change, fields, before=None):
        """For REST writes the target and its ledger row commit together."""
        obj, values = change["object"], dict(fields)
        if change["action"] == "update":
            target_id = values.pop("Id")
            call = subrequest(self.sf, "PATCH", f"{obj}/{target_id}", "target", values)
            ledger_target = target_id
        else:
            call = subrequest(self.sf, "POST", obj, "target", values)
            ledger_target = "@{target.id}"
        payload = self.payload(change, ledger_target, before)
        result = submit_composite(self.sf, [call, subrequest(self.sf, "POST", OBJECT, "ledger", payload)])
        target_id = result["target"]["id"] if change["action"] == "create" else ledger_target
        self.rows[payload["Mapping_Key__c"]] = {**payload, "Target_Id__c": target_id, "Id": result["ledger"]["id"]}
        return target_id

    def rolled_back(self, row, target_call=None):
        update = subrequest(self.sf, "PATCH", f"{OBJECT}/{row['Id']}", "ledger", {"Action__c": "Rolled Back"})
        submit_composite(self.sf, [target_call, update] if target_call else [update])
        row["Action__c"] = "Rolled Back"

    def upload(self, title, data):
        return rest.upload_file(self.sf, title, f"{title.replace(' ', '-').lower()}.json",
                                canonical_json(data), self.batch_id)

    def versions(self, prefix):
        return batch_files(self.sf, self.batch_id, prefix)

    def download(self, version_id):
        return download_file(self.sf, version_id)


def batch_files(sf, batch_id, prefix):
    links = rest.query(sf, "SELECT ContentDocumentId FROM ContentDocumentLink "
                           f"WHERE LinkedEntityId = '{lit(batch_id)}'")
    # File titles alone aren't an authority. Accept artifacts published by the JWT identity only.
    user_id = sf.auth.token().identity_url.rstrip("/").rsplit("/", 1)[-1]
    if not user_id:
        raise RuntimeError("Integration identity is unavailable")
    versions = query_in(sf, "SELECT Id, Title, CreatedDate FROM ContentVersion "
                            "WHERE ContentDocumentId IN {ids} AND IsLatest = true "
                            f"AND Title LIKE '{lit(prefix)}%' AND CreatedById = '{lit(user_id)}'",
                        [row["ContentDocumentId"] for row in links])
    return sorted(versions, key=lambda row: (row["CreatedDate"], row["Id"]))


def download_file(sf, version_id):
    response = sf.request("GET", f"sobjects/ContentVersion/{quote(version_id, safe='')}/VersionData")
    response.raise_for_status()
    return json.loads(response.content)
