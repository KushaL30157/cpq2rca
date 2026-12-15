"""The org calls the automation engine makes, behind one small class so tests can replace it (FakeOrg)."""
import base64

from app.automation.metadata_api import DeployResult, MetadataApi
from app.sf import rest
from app.sf.auth import SalesforceClient


class OrgApi:
    def __init__(self, client: SalesforceClient | None = None):
        self.client = client or SalesforceClient()
        self.metadata = MetadataApi(self.client)

    @property
    def org_id(self) -> str:
        return self.client.auth.token().org_id

    def query(self, soql: str) -> list[dict]:
        return rest.query(self.client, soql)

    def tooling_query(self, soql: str) -> list[dict]:
        rows, path, params = [], "tooling/query", {"q": soql}
        while True:
            r = self.client.request("GET", path, params=params)
            if r.status_code >= 400:
                raise rest.QueryRejected(r.status_code, r.text)
            body = r.json()
            rows += body.get("records", [])
            if body.get("done", True) or not body.get("nextRecordsUrl"):
                return rows
            path, params = body["nextRecordsUrl"].split(f"/services/data/{self.client.version}/", 1)[1], None

    def retrieve(self, members: dict[str, list[str]]) -> tuple[str, bytes]:
        res = self.metadata.retrieve(members)
        return res.job_id, res.zip_bytes

    def deploy(self, zip_bytes: bytes, check_only: bool, test_level: str = "NoTestRun",
               tests: list[str] | None = None) -> DeployResult:
        return self.metadata.deploy(zip_bytes, check_only, test_level, tests)

    def flow_set_active_version(self, definition_id: str, version_number: int) -> None:
        """Tooling FlowDefinition PATCH (41b): 0 switches the flow off; N reactivates that same version record."""
        r = self.client.request("PATCH", f"tooling/sobjects/FlowDefinition/{definition_id}",
                                json={"Metadata": {"activeVersionNumber": version_number}})
        if r.status_code not in (200, 204):
            raise RuntimeError(f"FlowDefinition {definition_id} PATCH HTTP {r.status_code}: {r.text[:400]}")

    def create(self, sobject: str, rows: list[dict]) -> list[str]:
        ids: list[str] = []
        for i in range(0, len(rows), rest.BATCH):
            ids += rest.create_records(self.client, sobject, rows[i:i + rest.BATCH])
        return ids

    def create_one(self, sobject: str, row: dict) -> tuple[bool, str]:
        """(True, id) on success; (False, error codes) on a record-level rejection (e.g. DUPLICATE_VALUE)."""
        r = self.client.request("POST", f"sobjects/{sobject}", json=row)
        if r.status_code == 201:
            return True, r.json()["id"]
        if r.status_code == 400:
            return False, ",".join(sorted({e.get("errorCode", "?") for e in r.json()}))
        r.raise_for_status()
        raise RuntimeError(f"{sobject} create HTTP {r.status_code}")

    def update(self, sobject: str, record_id: str, values: dict) -> None:
        r = self.client.request("PATCH", f"sobjects/{sobject}/{record_id}", json=values)
        if r.status_code != 204:
            raise RuntimeError(f"{sobject} {record_id} update HTTP {r.status_code}: {r.text[:400]}")

    def upload_file(self, title: str, filename: str, data: bytes, parent_id: str) -> str:
        r = self.client.request("POST", "sobjects/ContentVersion", json={
            "Title": title, "PathOnClient": filename, "FirstPublishLocationId": parent_id,
            "VersionData": base64.b64encode(data).decode("ascii")})
        if r.status_code != 201:
            raise RuntimeError(f"ContentVersion upload HTTP {r.status_code}: {r.text[:400]}")
        return r.json()["id"]

    def download_file(self, content_version_id: str) -> bytes:
        r = self.client.request("GET", f"sobjects/ContentVersion/{content_version_id}/VersionData")
        if r.status_code != 200:
            raise RuntimeError(f"ContentVersion download HTTP {r.status_code}")
        return r.content
