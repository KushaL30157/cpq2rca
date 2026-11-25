"""Batch processing (spec 7). Basic version (D-47): runs in a FastAPI BackgroundTask; plain functions so they can become Celery
tasks later. Pipeline per chunk: EXTRACT -> VALIDATE -> TRANSFORM -> LOAD (A-D) -> CALLBACK."""
import logging

from app.api.schemas import MigrationRequest
from app.core.config import get_settings
from app.migration import codes, status
from app.migration.extract import extract
from app.migration.load import load
from app.migration.transform import snapshot, transform_quote
from app.migration.validate import validate_quote
from app.sf.bulk import BulkClient

log = logging.getLogger("migration.worker")


def run_batch(request: MigrationRequest, request_id: str) -> None:
    size = get_settings().chunk_size
    jobs = request.jobs
    chunks = [jobs[i:i + size] for i in range(0, len(jobs), size)]
    log.info("batch %s request %s: %d jobs in %d chunk(s)", request.batchId, request_id, len(jobs), len(chunks))
    for n, chunk in enumerate(chunks, start=1):
        migrate_chunk(request.batchId, f"{request_id}-{n}", [j.model_dump() for j in chunk])


def migrate_chunk(batch_id: str, chunk_id: str, jobs: list[dict], bulk: BulkClient | None = None) -> None:
    bulk = bulk or BulkClient()
    sf = bulk.sf
    job_by_quote = {j["cpqQuoteId"]: j["jobId"] for j in jobs}
    open_jobs = set(job_by_quote.values())          # jobs not yet given a final status

    def finalize(updates: list[dict]) -> None:
        status.update_jobs(sf, updates)
        for u in updates:
            open_jobs.discard(u["Id"])

    try:
        status.set_batch(sf, batch_id, Status__c="In Progress")
        status.set_stage(sf, list(open_jobs), "Extracting", Started_At__c=status.now(), Worker_Trace_Id__c=chunk_id)

        # 1. EXTRACT
        quotes, lines_by_quote, catalog, query_jobs = extract(bulk, list(job_by_quote))
        log.info("chunk %s extracted %d quotes, %d lines; query jobs %s", chunk_id, len(quotes),
                 sum(map(len, lines_by_quote.values())), query_jobs)

        # 2. VALIDATE
        status.set_stage(sf, list(open_jobs), "Validating")
        failed, checks = [], {}
        for qid, job_id in job_by_quote.items():
            quote, lines = quotes.get(qid), lines_by_quote.get(qid, [])
            common = {"Id": job_id, "Source_Line_Count__c": len(lines), "Bulk_Job_Ids__c": ", ".join(query_jobs)}
            if quote is None:
                failed.append({**common, "Status__c": "Failed", "Error_Code__c": codes.UNEXPECTED,
                               "Error_Message__c": f"CPQ quote {qid} not found", "Completed_At__c": status.now()})
                continue
            check = validate_quote(quote, lines, catalog)
            if check.ok:
                checks[qid] = check
            else:
                failed.append({**common, "Status__c": "Failed", "Error_Code__c": check.error_code,
                               "Error_Message__c": check.error_message(), "Completed_At__c": status.now()})
        finalize(failed)
        log.info("chunk %s validation: %d ok, %d failed", chunk_id, len(checks), len(failed))

        # 3. TRANSFORM
        headers, line_rows, snapshots = {}, {}, {}
        if checks:
            status.set_stage(sf, [job_by_quote[q] for q in checks], "Transforming")
            for qid, check in checks.items():
                headers[qid], line_rows[qid] = transform_quote(quotes[qid], check, job_by_quote[qid])
                snapshots[qid] = snapshot(headers[qid], line_rows[qid])

        # 4. LOAD (stages A-D)
        if headers:
            status.set_stage(sf, [job_by_quote[q] for q in headers], "Loading")
            outcomes, ingest_jobs = load(bulk, headers, line_rows)

            # 5. CALLBACK
            all_jobs = ", ".join(query_jobs + ingest_jobs)
            updates = []
            for qid, o in outcomes.items():
                u = {"Id": job_by_quote[qid], "Source_Line_Count__c": len(lines_by_quote.get(qid, [])),
                     "Bulk_Job_Ids__c": all_jobs, "Mapping_Snapshot__c": snapshots[qid], "Completed_At__c": status.now()}
                if o.ok:
                    u.update(Status__c="Succeeded", RCA_Quote__c=o.rca_quote_id, Migrated_Line_Count__c=o.line_count,
                             Error_Code__c=None, Error_Message__c=None)
                else:
                    u.update(Status__c="Failed", Error_Code__c=o.error_code, Error_Message__c="\n".join(o.errors),
                             Migrated_Line_Count__c=0)
                updates.append(u)
            finalize(updates)
    except Exception as e:   # basic version: no retries yet; fail whatever is still open
        log.exception("chunk %s failed unexpectedly", chunk_id)
        try:
            finalize([{"Id": j, "Status__c": "Failed", "Error_Code__c": codes.UNEXPECTED,
                       "Error_Message__c": f"{type(e).__name__}: {e}", "Completed_At__c": status.now()} for j in open_jobs])
        except Exception:
            log.exception("chunk %s: could not write the failure status", chunk_id)
    finally:
        try:
            log.info("batch %s status -> %s", batch_id, status.finish_batch(sf, batch_id))
        except Exception:
            log.exception("batch %s: could not update the batch status", batch_id)
