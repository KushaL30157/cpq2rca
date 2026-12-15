"""SOAP Metadata API client (Phase 41, proven in the 41b spike): retrieve, and deploy (check-only or real).

The JWT access token is the SOAP session Id. SalesforceClient.url() builds only /services/data/... paths, so the SOAP
endpoint is built here from the token's instance URL.
"""
import base64
import re
import time
from dataclasses import dataclass
from xml.sax.saxutils import escape

from app.sf.auth import SalesforceClient

ENVELOPE = ('<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
            'xmlns:m="http://soap.sforce.com/2006/04/metadata"><s:Header><m:SessionHeader><m:sessionId>{session}'
            '</m:sessionId></m:SessionHeader></s:Header><s:Body>{body}</s:Body></s:Envelope>')


class MetadataApiError(RuntimeError):
    pass


class RetrieveIncomplete(MetadataApiError):
    """The org did not return every requested component (deleted, renamed, or no access)."""


@dataclass
class DeployResult:
    job_id: str
    success: bool
    status: str
    check_only: bool
    test_level: str
    component_failures: list[str]
    test_failures: list[str]
    tests_run: int

    def summary(self) -> dict:
        return {"id": self.job_id, "status": self.status, "success": self.success, "check_only": self.check_only,
                "test_level": self.test_level, "component_failures": self.component_failures,
                "test_failures": self.test_failures, "tests_run": self.tests_run}


@dataclass
class RetrieveResult:
    job_id: str
    zip_bytes: bytes


def tag(xml: str, name: str) -> str | None:
    m = re.search(rf"<{name}>(.*?)</{name}>", xml, re.S)
    return m.group(1) if m else None


def package_types(members: dict[str, list[str]]) -> str:
    return "".join(
        f"<m:types>{''.join(f'<m:members>{escape(x)}</m:members>' for x in sorted(names))}<m:name>{t}</m:name></m:types>"
        for t, names in sorted(members.items()))


class MetadataApi:
    def __init__(self, client: SalesforceClient, poll_s: float = 2.0, timeout_s: float = 600.0):
        self.c = client
        self.api = client.version.lstrip("v")
        self.poll_s, self.timeout_s = poll_s, timeout_s

    def _call(self, body: str) -> str:
        tok = self.c.auth.token()
        r = self.c.http.post(f"{tok.instance_url}/services/Soap/m/{self.api}",
                             content=ENVELOPE.format(session=escape(tok.access_token), body=body).encode("utf-8"),
                             headers={"Content-Type": "text/xml; charset=UTF-8", "SOAPAction": '""'})
        if r.status_code == 500 and "INVALID_SESSION_ID" in r.text:
            self.c.auth.invalidate()
            return self._call(body)
        if r.status_code != 200:
            raise MetadataApiError(f"Metadata API HTTP {r.status_code}: {r.text[:800]}")
        return r.text

    def retrieve(self, members: dict[str, list[str]]) -> RetrieveResult:
        """Retrieves exactly these components (single package). Raises RetrieveIncomplete if any is missing."""
        resp = self._call(f"<m:retrieve><m:retrieveRequest><m:apiVersion>{self.api}</m:apiVersion>"
                          f"<m:singlePackage>true</m:singlePackage><m:unpackaged>{package_types(members)}"
                          f"<m:version>{self.api}</m:version></m:unpackaged></m:retrieveRequest></m:retrieve>")
        job = tag(resp, "id")
        deadline = time.monotonic() + self.timeout_s
        while time.monotonic() < deadline:
            time.sleep(self.poll_s)
            st = self._call(f"<m:checkRetrieveStatus><m:asyncProcessId>{job}</m:asyncProcessId>"
                            f"<m:includeZip>true</m:includeZip></m:checkRetrieveStatus>")
            if tag(st, "done") != "true":
                continue
            if tag(st, "status") != "Succeeded":
                raise MetadataApiError(f"retrieve {job} {tag(st, 'status')}: {tag(st, 'errorMessage')}")
            problems = re.findall(r"<messages>.*?<problem>(.*?)</problem>.*?</messages>", st, re.S)
            if problems:
                raise RetrieveIncomplete(f"retrieve {job}: {problems}")
            return RetrieveResult(job, base64.b64decode(tag(st, "zipFile") or ""))
        raise MetadataApiError(f"retrieve {job} timed out after {self.timeout_s} s")

    def deploy(self, zip_bytes: bytes, check_only: bool, test_level: str = "NoTestRun",
               tests: list[str] | None = None) -> DeployResult:
        """Single-package deploy, all or none (rollbackOnError). Returns the result; never raises for a failed deploy."""
        run = "".join(f"<m:runTests>{escape(t)}</m:runTests>" for t in (tests or []))
        resp = self._call(f"<m:deploy><m:ZipFile>{base64.b64encode(zip_bytes).decode()}</m:ZipFile><m:DeployOptions>"
                          f"<m:checkOnly>{str(check_only).lower()}</m:checkOnly><m:rollbackOnError>true"
                          f"</m:rollbackOnError>{run}<m:singlePackage>true</m:singlePackage>"
                          f"<m:testLevel>{test_level}</m:testLevel></m:DeployOptions></m:deploy>")
        job = tag(resp, "id")
        deadline = time.monotonic() + self.timeout_s
        while time.monotonic() < deadline:
            time.sleep(self.poll_s)
            st = self._call(f"<m:checkDeployStatus><m:asyncProcessId>{job}</m:asyncProcessId>"
                            f"<m:includeDetails>true</m:includeDetails></m:checkDeployStatus>")
            if tag(st, "done") != "true":
                continue
            return DeployResult(
                job_id=job, success=tag(st, "success") == "true", status=tag(st, "status") or "", check_only=check_only,
                test_level=test_level,
                component_failures=re.findall(r"<componentFailures>.*?<problem>(.*?)</problem>", st, re.S),
                test_failures=re.findall(r"<failures>.*?<message>(.*?)</message>", st, re.S),
                tests_run=int(tag(st, "numberTestsCompleted") or 0))
        raise MetadataApiError(f"deploy {job} timed out after {self.timeout_s} s")
