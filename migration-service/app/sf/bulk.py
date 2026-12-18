"""Bulk API 2.0 client (spec 5.3). Basic version: positive flow, simple polling, no tenacity retries or 100 MB splitting yet."""
import csv
import io
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from app.sf.auth import SalesforceClient

log = logging.getLogger("migration.bulk")
POLL_MIN_S, POLL_MAX_S, TIMEOUT_S = 2, 30, 1800


class BulkJobError(RuntimeError):
    """BULK_JOB_FAILED: the job ended Failed/Aborted, or did not finish in time."""


@dataclass
class IngestResult:
    job_id: str
    state: str
    successful: list[dict] = field(default_factory=list)   # sf__Id, sf__Created + the uploaded columns
    failed: list[dict] = field(default_factory=list)       # sf__Id, sf__Error + the uploaded columns
    unprocessed: list[dict] = field(default_factory=list)

    def by_key(self, column: str) -> dict[str, dict]:
        """Rows from all three files keyed by a column (e.g. the external id); later files win."""
        out: dict[str, dict] = {}
        for status, rows in (("successful", self.successful), ("failed", self.failed), ("unprocessed", self.unprocessed)):
            for row in rows:
                out[row.get(column, "")] = {**row, "_status": status}
        return out


class BulkClient:
    def __init__(self, client: SalesforceClient | None = None):
        self.sf = client or SalesforceClient()

    # ---------- query ----------
    def query(self, soql: str) -> tuple[list[dict], str]:
        r = self._ok(self.sf.request("POST", "jobs/query", json={"operation": "query", "query": soql}))
        job_id = r.json()["id"]
        log.info("bulk query job %s created", job_id)
        self._wait(f"jobs/query/{job_id}")
        rows: list[dict] = []
        locator = None
        while True:
            params = {"maxRecords": 50000}
            if locator:
                params["locator"] = locator
            res = self._ok(self.sf.request("GET", f"jobs/query/{job_id}/results", params=params, headers={"Accept": "text/csv"}))
            rows.extend(_parse_csv(res.text))
            locator = res.headers.get("Sforce-Locator")
            if not locator or locator == "null":
                break
        return rows, job_id

    # ---------- ingest ----------
    def ingest(self, sobject: str, operation: str, rows: list[dict], external_id: str | None = None,
               on_started: Callable[[str], None] | None = None) -> IngestResult:
        spec = {"object": sobject, "operation": operation, "contentType": "CSV", "lineEnding": "LF"}
        if external_id:
            spec["externalIdFieldName"] = external_id
        job_id = self._ok(self.sf.request("POST", "jobs/ingest", json=spec)).json()["id"]
        if on_started:
            on_started(job_id)
        log.info("bulk ingest job %s created (%s %s, %d rows)", job_id, operation, sobject, len(rows))
        self._ok(self.sf.request("PUT", f"jobs/ingest/{job_id}/batches", content=_to_csv(rows).encode("utf-8"),
                                 headers={"Content-Type": "text/csv"}))
        self._ok(self.sf.request("PATCH", f"jobs/ingest/{job_id}", json={"state": "UploadComplete"}))
        info = self._wait(f"jobs/ingest/{job_id}")
        return self.ingest_results(job_id, info["state"])

    def ingest_results(self, job_id: str, state: str) -> IngestResult:
        """Collect row outcomes from a terminal ingest job, including partial successes."""
        result = IngestResult(job_id=job_id, state=state)
        for attr, part in (("successful", "successfulResults"), ("failed", "failedResults"), ("unprocessed", "unprocessedrecords")):
            res = self._ok(self.sf.request("GET", f"jobs/ingest/{job_id}/{part}/", headers={"Accept": "text/csv"}))
            setattr(result, attr, _parse_csv(res.text))
        log.info("bulk ingest job %s: %d ok, %d failed, %d unprocessed",
                 job_id, len(result.successful), len(result.failed), len(result.unprocessed))
        return result

    def ingest_state(self, job_id: str) -> str:
        return self._ok(self.sf.request("GET", f"jobs/ingest/{job_id}")).json()["state"]

    def recover_ingest(self, job_id: str) -> IngestResult:
        """An Open job has never applied records. For a submitted job, wait and read its results."""
        state = self.ingest_state(job_id)
        if state == "Open":
            self._ok(self.sf.request("PATCH", f"jobs/ingest/{job_id}", json={"state": "Aborted"}))
            return IngestResult(job_id, "Aborted")
        if state not in {"JobComplete", "Failed", "Aborted"}:
            try:
                state = self._wait(f"jobs/ingest/{job_id}")["state"]
            except BulkJobError:
                state = self.ingest_state(job_id)
                if state not in {"Failed", "Aborted", "JobComplete"}:
                    raise
        if state == "Aborted":
            info = self._ok(self.sf.request("GET", f"jobs/ingest/{job_id}")).json()
            if info.get("numberRecordsProcessed") == 0:
                return IngestResult(job_id, state)
        return self.ingest_results(job_id, state)

    # ---------- helpers ----------
    def _wait(self, path: str) -> dict:
        delay, waited = POLL_MIN_S, 0
        while waited < TIMEOUT_S:
            info = self._ok(self.sf.request("GET", path)).json()
            state = info["state"]
            if state == "JobComplete":
                return info
            if state in ("Failed", "Aborted"):
                raise BulkJobError(f"BULK_JOB_FAILED: {path} ended {state}: {info.get('errorMessage')}")
            time.sleep(delay)
            waited += delay
            delay = min(delay * 2, POLL_MAX_S)
        raise BulkJobError(f"BULK_JOB_FAILED: {path} did not finish within {TIMEOUT_S}s")

    @staticmethod
    def _ok(r):
        if r.status_code >= 400:
            raise RuntimeError(f"Salesforce API error {r.status_code} on {r.request.method} {r.request.url}: {r.text}")
        return r


def _parse_csv(text: str) -> list[dict]:
    if not text.strip():
        return []
    return list(csv.DictReader(io.StringIO(text)))


def _to_csv(rows: list[dict]) -> str:
    """CSV for Bulk ingest: union of columns (first-seen order); None -> empty. Use '#N/A' explicitly to null a field."""
    columns: list[str] = []
    for row in rows:
        for k in row:
            if k not in columns:
                columns.append(k)
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=columns, lineterminator="\n", extrasaction="ignore")
    w.writeheader()
    for row in rows:
        w.writerow({k: ("" if row.get(k) is None else row.get(k)) for k in columns})
    return buf.getvalue()
