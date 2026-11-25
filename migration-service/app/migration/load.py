"""LOAD (spec 7 step 4): four ordered Bulk ingest stages for quote-level consistency. Basic version.
A: upsert Quote (IsMigrated__c = false) -> B: upsert QuoteLineItem -> C: delete quotes with failed lines -> D: IsMigrated__c = true."""
import logging
from dataclasses import dataclass, field

from app.migration import codes
from app.sf.bulk import BulkClient

log = logging.getLogger("migration.load")


@dataclass
class LoadOutcome:
    ok: bool = False
    rca_quote_id: str | None = None
    line_count: int = 0
    error_code: str | None = None
    errors: list[str] = field(default_factory=list)


def load(bulk: BulkClient, headers: dict[str, dict], lines: dict[str, list[dict]]) -> tuple[dict[str, LoadOutcome], list[str]]:
    """headers / lines are keyed by CPQ quote Id. Returns (outcome per CPQ quote Id, [bulk ingest job ids])."""
    out = {qid: LoadOutcome() for qid in headers}
    job_ids: list[str] = []
    if not headers:
        return out, job_ids

    def fail(qid: str, code: str, message: str) -> None:
        o = out[qid]
        o.ok, o.error_code = False, o.error_code or code
        o.errors.append(message)

    # ---- Stage A: quotes ----
    a = bulk.ingest("Quote", "upsert", list(headers.values()), external_id="Legacy_Quote__c")
    job_ids.append(a.job_id)
    for qid, row in a.by_key("Legacy_Quote__c").items():
        if qid not in out:
            continue
        if row["_status"] == "successful":
            out[qid].rca_quote_id = row["sf__Id"]
        else:
            fail(qid, codes.SF_LOAD_ERROR, f"Quote: {row.get('sf__Error') or row['_status']}")
    loaded = [qid for qid, o in out.items() if o.rca_quote_id and not o.errors]

    # ---- Stage B: lines, only for quotes that loaded in A ----
    line_rows = [r for qid in loaded for r in lines.get(qid, [])]
    if line_rows:
        b = bulk.ingest("QuoteLineItem", "upsert", line_rows, external_id="Legacy_Quote_Line__c")
        job_ids.append(b.job_id)
        for status_name, rows in (("successful", b.successful), ("failed", b.failed), ("unprocessed", b.unprocessed)):
            for row in rows:
                qid = row.get("Quote.Legacy_Quote__c")
                if qid not in out:
                    continue
                if status_name == "successful":
                    out[qid].line_count += 1
                else:
                    fail(qid, codes.SF_LOAD_ERROR, f"Line {row.get('Legacy_Quote_Line__c')}: {row.get('sf__Error') or status_name}")

    # ---- Stage C: compensation, delete quotes whose lines did not all load ----
    broken = [qid for qid in loaded if out[qid].errors]
    if broken:
        c = bulk.ingest("Quote", "delete", [{"Id": out[qid].rca_quote_id} for qid in broken])
        job_ids.append(c.job_id)
        deleted = {r.get("Id") or r.get("sf__Id") for r in c.successful}
        for qid in broken:
            if out[qid].rca_quote_id in deleted:
                out[qid].errors.append(f"Compensation: RCA quote {out[qid].rca_quote_id} deleted")
                out[qid].rca_quote_id = None
            else:
                out[qid].error_code = codes.COMPENSATION_FAILED   # quote stays with IsMigrated__c = false
                out[qid].errors.append(f"Compensation FAILED: RCA quote {out[qid].rca_quote_id} could not be deleted")

    # ---- Stage D: finalize fully loaded quotes ----
    good = [qid for qid in loaded if not out[qid].errors]
    if good:
        d = bulk.ingest("Quote", "update", [{"Id": out[qid].rca_quote_id, "IsMigrated__c": "true"} for qid in good])
        job_ids.append(d.job_id)
        done = {r.get("Id") or r.get("sf__Id") for r in d.successful}
        for qid in good:
            if out[qid].rca_quote_id in done:
                out[qid].ok = True
            else:
                fail(qid, codes.SF_LOAD_ERROR, f"Finalize: could not set IsMigrated__c on {out[qid].rca_quote_id}")
    log.info("load done: %d ok, %d failed; ingest jobs %s", sum(o.ok for o in out.values()),
             sum(not o.ok for o in out.values()), job_ids)
    return out, job_ids
