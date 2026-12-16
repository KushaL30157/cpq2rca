"""REST queries, describes, Files and sObject Collections."""
import base64
from app.sf.auth import SalesforceClient

BATCH = 200


class QueryRejected(RuntimeError):
    def __init__(self, code: int, details: str):
        self.code = code
        super().__init__(f"SOQL query failed {code}: {details}")


class WriteRejected(ValueError):
    """The API returned an authoritative record-level rejection."""


def describe(client: SalesforceClient, sobject: str) -> dict | None:
    """None means the object is unavailable to the current identity."""
    response = client.request("GET", f"sobjects/{sobject}/describe")
    if response.status_code in (403, 404):
        return None
    response.raise_for_status()
    return response.json()


def create_records(client: SalesforceClient, sobject: str, records: list[dict]) -> list[str]:
    """One atomic collection per request. The caller owns quote-level compensation."""
    if len(records) > BATCH:
        raise ValueError(f"At most {BATCH} records per create collection")
    payload = [{"attributes": {"type": sobject}, **row} for row in records]
    response = client.request("POST", "composite/sobjects", json={"allOrNone": True, "records": payload})
    if 400 <= response.status_code < 500:
        raise WriteRejected(f"{sobject} create rejected with HTTP {response.status_code}")
    response.raise_for_status()
    results = response.json()
    if len(results) != len(records):
        raise RuntimeError(f"{sobject} returned an incomplete create result")
    if any(not row.get("success") for row in results):
        codes = {e.get("statusCode", "UNKNOWN") for row in results for e in row.get("errors", [])}
        raise WriteRejected(f"{sobject} create failed: {', '.join(sorted(codes))}")
    if any(not row.get("id") for row in results):
        raise RuntimeError(f"{sobject} create succeeded without record IDs")
    return [row["id"] for row in results]


def query(client: SalesforceClient, soql: str) -> list[dict]:
    """Paginated REST SOQL query."""
    records, path, params = [], "query", {"q": soql}
    while True:
        r = client.request("GET", path, params=params)
        if r.status_code >= 400:
            raise QueryRejected(r.status_code, r.text)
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


def upload_file(client: SalesforceClient, title: str, filename: str, data: bytes, parent_id: str) -> str:
    response = client.request("POST", "sobjects/ContentVersion", json={
        "Title": title, "PathOnClient": filename, "FirstPublishLocationId": parent_id,
        "VersionData": base64.b64encode(data).decode("ascii"),
    })
    if response.status_code != 201:
        raise RuntimeError(f"ContentVersion upload HTTP {response.status_code}: {response.text[:400]}")
    return response.json()["id"]
