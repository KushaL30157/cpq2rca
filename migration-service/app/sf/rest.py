"""sObject Collections PATCH, used for status callbacks only (spec 5.2, 7 step 5). Basic version."""
from app.sf.auth import SalesforceClient

BATCH = 200


def query(client: SalesforceClient, soql: str) -> list[dict]:
    """Small REST SOQL query (tracking objects only; migration data always goes through Bulk API 2.0)."""
    records, path, params = [], "query", {"q": soql}
    while True:
        r = client.request("GET", path, params=params)
        if r.status_code >= 400:
            raise RuntimeError(f"SOQL query failed {r.status_code}: {r.text}")
        body = r.json()
        records.extend(body.get("records", []))
        if body.get("done", True) or not body.get("nextRecordsUrl"):
            return records
        path, params = body["nextRecordsUrl"].split(f"/services/data/{client.version}/", 1)[1], None


def patch_records(client: SalesforceClient, sobject: str, records: list[dict]) -> list[dict]:
    """Updates records (each dict needs 'Id'), 200 per call, allOrNone = false. Returns the per-record results."""
    results: list[dict] = []
    for i in range(0, len(records), BATCH):
        chunk = [{"attributes": {"type": sobject}, **r} for r in records[i:i + BATCH]]
        r = client.request("PATCH", "composite/sobjects", json={"allOrNone": False, "records": chunk})
        if r.status_code >= 400:
            raise RuntimeError(f"sObject Collections PATCH failed {r.status_code}: {r.text}")
        results.extend(r.json())
    return results
