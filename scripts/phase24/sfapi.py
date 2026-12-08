"""Phase 24 spike helper: one REST session to cpq2rca as the migration INTEGRATION user (the service's JWT login),
with every call logged as evidence to scripts/phase24/out/<log>.jsonl.

The sf CLI redacts the admin access token, so the spike runs as the identity the real migration uses. Its extra access
comes from the Contract_Migration_Integration permission set plus the standard Assetize Order / PlaceOrder API /
CreateContract API permission sets (Phase 24, D-127).
"""
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "migration-service"))
from app.sf.auth import SalesforceClient  # noqa: E402

ORG_ID = "00DdN000012SXAg"
OUT = Path(__file__).resolve().parent / "out"


class Sf:
    def __init__(self, log: str):
        self.client = SalesforceClient()
        if not self.client.auth.token().org_id.startswith(ORG_ID):
            raise SystemExit("Wrong org")
        self.base = self.client.auth.token().instance_url
        OUT.mkdir(exist_ok=True)
        self.log = OUT / f"{log}.jsonl"

    def call(self, method: str, path: str, body=None, params=None):
        if path.startswith("http"):
            path = path.split(f"/services/data/{self.client.version}/", 1)[1]
        r = self.client.request(method, path, json=body, params=params)
        try:
            data = r.json()
        except ValueError:
            data = r.text
        with self.log.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"at": datetime.now().isoformat(timespec="seconds"), "method": method, "path": path,
                                "params": params, "body": body, "status": r.status_code, "response": data}) + "\n")
        return r

    def query(self, soql: str, tooling: bool = False) -> list[dict]:
        rows, path = [], ("tooling/query" if tooling else "query")
        r = self.call("GET", path, params={"q": soql})
        while True:
            if r.status_code != 200:
                raise RuntimeError(f"{r.status_code} {r.text[:500]} :: {soql}")
            data = r.json()
            rows += data["records"]
            if data.get("done", True):
                return rows
            r = self.call("GET", self.base + data["nextRecordsUrl"])

    def describe(self, obj: str) -> dict:
        r = self.call("GET", f"sobjects/{obj}/describe")
        if r.status_code != 200:
            raise RuntimeError(f"describe {obj}: {r.status_code} {r.text[:300]}")
        return r.json()
