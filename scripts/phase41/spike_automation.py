"""Phase 41b spike: switch one validation rule, one Apex trigger and one flow off and back on, as the migration
INTEGRATION user (JWT), through the Metadata API (SOAP) and the Tooling API: the path the Phase 41 engine will use.

It follows the Phase 41 core principle on a small scale:
  1. capture: Tooling state + Metadata API retrieve of the originals -> out/original.zip (sha256 of every file)
  2. prove the way back: check-only deploy of original.zip
  3. switch off: deploy the changed files (VR active=false, trigger status=Inactive) + flow activeVersionNumber=0
  4. verify off (Tooling)
  5. restore: deploy original.zip unchanged + flow back to the captured version number
  6. verify on: Tooling state = captured, and a fresh retrieve is byte-identical to original.zip
If anything fails after step 3, the finally block restores. Every call is logged to out/spike.jsonl.

    migration-service\\.venv\\Scripts\\python.exe scripts\\phase41\\spike_automation.py [--prod-test-check]

--prod-test-check also runs a check-only deploy of the switched-off trigger with RunSpecifiedTests
ContractRecordTypeTest, to show what a production deploy (which must run tests) does when a test relies on the trigger.
"""
import base64
import hashlib
import io
import json
import re
import sys
import time
import zipfile
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "migration-service"))
from app.sf.auth import SalesforceClient  # noqa: E402

ORG_ID = "00DdN000012SXAg"
OUT = Path(__file__).resolve().parent / "out"

VR_OBJECT, VR_NAME = "QuoteLineItem", "Price_Override_Not_Negative"  # MIGTEST_Reject_Qty_13 deleted (D-173)
TRIGGER = "ContractRecordTypeTrigger"
TRIGGER_TEST = "ContractRecordTypeTest"
FLOW = "RLM_Update_Quote_Billing_Info_From_Opportunity_Account"

NS = {"s": "http://schemas.xmlsoap.org/soap/envelope/", "m": "http://soap.sforce.com/2006/04/metadata"}


def log(event: str, **data) -> None:
    OUT.mkdir(exist_ok=True)
    rec = {"at": datetime.now().isoformat(timespec="seconds"), "event": event, **data}
    with (OUT / "spike.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, default=str) + "\n")
    print(f"[{rec['at']}] {event}: " + json.dumps(data, default=str)[:600])


class Org:
    def __init__(self):
        self.c = SalesforceClient()
        tok = self.c.auth.token()
        if not tok.org_id.startswith(ORG_ID):
            raise SystemExit("Wrong org")
        self.api = self.c.version.lstrip("v")

    # ---- Tooling ----
    def tq(self, soql: str) -> list[dict]:
        r = self.c.request("GET", "tooling/query", params={"q": soql})
        if r.status_code != 200:
            raise RuntimeError(f"tooling query {r.status_code}: {r.text[:400]}")
        return r.json()["records"]

    def q(self, soql: str) -> list[dict]:
        """Standard REST query. ApexTrigger is readable here by the integration user, but not through Tooling (41b)."""
        r = self.c.request("GET", "query", params={"q": soql})
        if r.status_code != 200:
            raise RuntimeError(f"query {r.status_code}: {r.text[:400]}")
        return r.json()["records"]

    def flow_set_active_version(self, definition_id: str, version: int) -> None:
        r = self.c.request("PATCH", f"tooling/sobjects/FlowDefinition/{definition_id}",
                           json={"Metadata": {"activeVersionNumber": version}})
        log("flow.patch", definition=definition_id, version=version, status=r.status_code, body=r.text[:400])
        if r.status_code not in (200, 204):
            raise RuntimeError(f"FlowDefinition PATCH {r.status_code}: {r.text[:400]}")

    # ---- Metadata API (SOAP) ----
    def soap(self, body: str) -> str:
        tok = self.c.auth.token()
        env = (f'<s:Envelope xmlns:s="{NS["s"]}" xmlns:m="{NS["m"]}"><s:Header><m:SessionHeader><m:sessionId>'
               f'{escape(tok.access_token)}</m:sessionId></m:SessionHeader></s:Header><s:Body>{body}</s:Body></s:Envelope>')
        r = self.c.http.post(f"{tok.instance_url}/services/Soap/m/{self.api}", content=env.encode("utf-8"),
                             headers={"Content-Type": "text/xml; charset=UTF-8", "SOAPAction": '""'})
        if r.status_code != 200:
            raise RuntimeError(f"SOAP {r.status_code}: {r.text[:800]}")
        return r.text

    @staticmethod
    def tag(xml: str, name: str) -> str | None:
        m = re.search(rf"<{name}>(.*?)</{name}>", xml, re.S)
        return m.group(1) if m else None

    def retrieve(self, types: dict[str, list[str]]) -> bytes:
        t = "".join(f"<m:types>{''.join(f'<m:members>{escape(x)}</m:members>' for x in mem)}<m:name>{n}</m:name></m:types>"
                    for n, mem in types.items())
        resp = self.soap(f"<m:retrieve><m:retrieveRequest><m:apiVersion>{self.api}</m:apiVersion>"
                         f"<m:singlePackage>true</m:singlePackage><m:unpackaged>{t}<m:version>{self.api}</m:version>"
                         f"</m:unpackaged></m:retrieveRequest></m:retrieve>")
        job = self.tag(resp, "id")
        for _ in range(60):
            time.sleep(2)
            st = self.soap(f"<m:checkRetrieveStatus><m:asyncProcessId>{job}</m:asyncProcessId>"
                           f"<m:includeZip>true</m:includeZip></m:checkRetrieveStatus>")
            if self.tag(st, "done") == "true":
                if self.tag(st, "status") != "Succeeded":
                    raise RuntimeError(f"retrieve failed: {st[:800]}")
                msgs = re.findall(r"<messages>(.*?)</messages>", st, re.S)
                if msgs:
                    raise RuntimeError(f"retrieve warnings (component missing?): {msgs}")
                log("retrieve.done", job=job)
                return base64.b64decode(self.tag(st, "zipFile"))
        raise RuntimeError("retrieve timeout")

    def deploy(self, zip_bytes: bytes, check_only: bool, test_level: str = "NoTestRun",
               tests: list[str] | None = None) -> dict:
        run = "".join(f"<m:runTests>{t}</m:runTests>" for t in (tests or []))
        resp = self.soap(f"<m:deploy><m:ZipFile>{base64.b64encode(zip_bytes).decode()}</m:ZipFile><m:DeployOptions>"
                         f"<m:checkOnly>{str(check_only).lower()}</m:checkOnly><m:rollbackOnError>true</m:rollbackOnError>"
                         f"{run}<m:singlePackage>true</m:singlePackage><m:testLevel>{test_level}</m:testLevel>"
                         f"</m:DeployOptions></m:deploy>")
        job = self.tag(resp, "id")
        for _ in range(300):
            time.sleep(2)
            st = self.soap(f"<m:checkDeployStatus><m:asyncProcessId>{job}</m:asyncProcessId>"
                           f"<m:includeDetails>true</m:includeDetails></m:checkDeployStatus>")
            if self.tag(st, "done") == "true":
                res = {"id": job, "status": self.tag(st, "status"), "success": self.tag(st, "success") == "true",
                       "check_only": check_only, "test_level": test_level,
                       "component_failures": re.findall(r"<componentFailures>.*?<problem>(.*?)</problem>", st, re.S),
                       "test_failures": re.findall(r"<failures>.*?<message>(.*?)</message>", st, re.S),
                       "tests_run": self.tag(st, "numberTestsCompleted")}
                log("deploy.done", **res)
                return res
        raise RuntimeError(f"deploy timeout {job}")


def files(zip_bytes: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as z:
        return {n: z.read(n) for n in z.namelist()}


def make_zip(content: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for n, b in content.items():
            z.writestr(n, b)
    return buf.getvalue()


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def switched_off(orig: dict[str, bytes]) -> dict[str, bytes]:
    out = dict(orig)
    obj = next(n for n in orig if n.endswith(f"{VR_OBJECT}.object"))
    xml = orig[obj].decode("utf-8")
    pat = re.compile(rf"(<validationRules>\s*<fullName>{VR_NAME}</fullName>\s*<active>)true(</active>)")
    new, n = pat.subn(r"\1false\2", xml)
    if n != 1:
        raise RuntimeError(f"could not find the active flag of {VR_NAME} in {obj}")
    out[obj] = new.encode("utf-8")
    meta = next(n for n in orig if n.endswith(f"{TRIGGER}.trigger-meta.xml"))
    m = orig[meta].decode("utf-8")
    if "<status>Active</status>" not in m:
        raise RuntimeError("trigger meta has no <status>Active</status>")
    out[meta] = m.replace("<status>Active</status>", "<status>Inactive</status>").encode("utf-8")
    return out


def state(org: Org) -> dict:
    vr = org.tq(f"SELECT Id, Active FROM ValidationRule WHERE ValidationName = '{VR_NAME}' "
                f"AND EntityDefinition.QualifiedApiName = '{VR_OBJECT}'")
    tr = org.q(f"SELECT Id, Status, ApiVersion, LengthWithoutComments FROM ApexTrigger WHERE Name = '{TRIGGER}' "
               f"AND NamespacePrefix = null")
    fd = org.tq(f"SELECT Id, ActiveVersionId, LatestVersionId, ActiveVersion.VersionNumber FROM FlowDefinition "
                f"WHERE DeveloperName = '{FLOW}'")
    return {"vr_active": vr[0]["Active"], "trigger_status": tr[0]["Status"], "trigger_len": tr[0]["LengthWithoutComments"],
            "flow_definition_id": fd[0]["Id"], "flow_active_version_id": fd[0]["ActiveVersionId"],
            "flow_active_version": (fd[0].get("ActiveVersion") or {}).get("VersionNumber")}


def flow_only(org: Org) -> None:
    """Flow alone: captured version -> 0 -> captured version, with the restore in finally."""
    before = state(org)
    log("flow.capture", **before)
    if not before["flow_active_version"]:
        raise SystemExit("flow not active, stopping")
    try:
        org.flow_set_active_version(before["flow_definition_id"], 0)
        mid = state(org)
        log("flow.verify.off", ok=mid["flow_active_version_id"] is None, **mid)
    finally:
        org.flow_set_active_version(before["flow_definition_id"], int(before["flow_active_version"]))
        after = state(org)
        log("flow.result", state_equal=(after == before), **after)


def main() -> None:
    prod_check = "--prod-test-check" in sys.argv
    org = Org()
    log("start", user="integration (JWT)", api=org.api)
    if "--flow-only" in sys.argv:
        return flow_only(org)

    # 1. capture
    before = state(org)
    log("capture.state", **before)
    if not (before["vr_active"] and before["trigger_status"] == "Active" and before["flow_active_version"]):
        raise SystemExit(f"Unexpected starting state, stopping: {before}")
    original = org.retrieve({"ValidationRule": [f"{VR_OBJECT}.{VR_NAME}"], "ApexTrigger": [TRIGGER]})
    orig_files = files(original)
    OUT.mkdir(exist_ok=True)
    (OUT / "original.zip").write_bytes(original)
    (OUT / "capture.json").write_text(json.dumps({"state": before, "zip_sha256": sha(original),
                                                  "files": {n: sha(b) for n, b in orig_files.items()}}, indent=2))
    log("capture.backup", files={n: sha(b)[:12] for n, b in orig_files.items()}, zip_sha256=sha(original))

    # 2. prove the way back before anything is switched off
    chk = org.deploy(original, check_only=True)
    if not chk["success"]:
        raise SystemExit("RESTORE_CHECK failed: nothing switched off")

    off_zip = make_zip(switched_off(orig_files))
    if prod_check:
        org.deploy(off_zip, check_only=True, test_level="RunSpecifiedTests", tests=[TRIGGER_TEST])

    deactivated = False
    try:
        # 3. switch off
        deactivated = True
        off = org.deploy(off_zip, check_only=False)
        if not off["success"]:
            raise RuntimeError(f"switch-off deploy failed: {off}")
        org.flow_set_active_version(before["flow_definition_id"], 0)
        # 4. verify off
        mid = state(org)
        log("verify.off", **mid)
        ok_off = (mid["vr_active"] is False and mid["trigger_status"] == "Inactive" and mid["flow_active_version_id"] is None)
        log("verify.off.result", ok=ok_off)
    finally:
        if deactivated:
            # 5. restore from the captured originals only
            back = org.deploy(original, check_only=False)
            org.flow_set_active_version(before["flow_definition_id"], int(before["flow_active_version"]))
            # 6. verify on: state and bytes
            after = state(org)
            log("verify.on", **after, restore_deploy_ok=back["success"])
            again = files(org.retrieve({"ValidationRule": [f"{VR_OBJECT}.{VR_NAME}"], "ApexTrigger": [TRIGGER]}))
            same = {n: sha(orig_files[n]) == sha(again.get(n, b"")) for n in orig_files}
            log("verify.on.bytes", identical=same)
            log("result", state_equal=(after == before), bytes_equal=all(same.values()))


if __name__ == "__main__":
    main()
