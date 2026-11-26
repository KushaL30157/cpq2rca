"""Batch processing (spec 7). Basic version (D-47): runs in a FastAPI BackgroundTask; plain functions so they can become Celery
tasks later. Pipeline per chunk: EXTRACT -> VALIDATE -> TRANSFORM -> LOAD (A-D) -> CALLBACK.
After the last chunk: a separate REPRICE run (Phase 15) on the batch's Succeeded jobs; also callable via POST /v1/reprices."""
import hashlib
import logging
import threading

from app.api.schemas import MigrationRequest
from app.core.config import get_settings
from app.migration import codes, reprice, status
from app.sf import rest
from app.sf.auth import SalesforceClient
from app.migration.extract import extract
from app.migration.load import load
from app.migration.transform import snapshot, transform_quote
from app.migration.validate import validate_quote
from app.sf.bulk import BulkClient

log = logging.getLogger("migration.worker")


def run_batch(request: MigrationRequest, request_id: str) -> None:
    s = get_settings()
    size = s.chunk_size
    jobs = request.jobs
    chunks = [jobs[i:i + size] for i in range(0, len(jobs), size)]
    log.info("batch %s request %s: %d jobs in %d chunk(s)", request.batchId, request_id, len(jobs), len(chunks))
    for n, chunk in enumerate(chunks, start=1):
        migrate_chunk(request.batchId, f"{request_id}-{n}", [j.model_dump() for j in chunk])
    # Separate reprice run after the whole batch (Phase 15/16). It never changes the job or batch migration status;
    # it has its own batch fields Reprice_Status__c / Reprice_Started_At__c / Reprice_Completed_At__c.
    if not s.reprice_enabled:
        _set_batch_quietly(request.batchId, Reprice_Status__c="Skipped")
        return
    key = reprice_key(request.batchId, [])
    if reprice.try_start(key):
        run_reprice(key, batch_id=request.batchId)
    else:
        log.warning("batch %s: a reprice run is already in progress; skipped", request.batchId)


def _set_batch_quietly(batch_id: str, sf: SalesforceClient | None = None, **fields) -> None:
    try:
        status.set_batch(sf or SalesforceClient(), batch_id, **fields)
    except Exception:
        log.exception("batch %s: could not write %s", batch_id, fields)


# ---------------- Reprice (Phase 15/16) ----------------
PROGRESS_FLUSH = 25          # write final job results in groups of this size (console progress bar)


def reprice_key(batch_id: str | None, job_ids: list[str]) -> str:
    if batch_id:
        return f"batch:{batch_id}"
    return "jobs:" + hashlib.sha1(",".join(sorted(job_ids)).encode()).hexdigest()


def select_reprice_jobs(sf: SalesforceClient, batch_id: str | None, job_ids: list[str]) -> list[dict]:
    """Succeeded migration jobs that have an RCA quote, from a batch and/or an explicit job list."""
    base = ("SELECT Id, Reprice_Status__c, RCA_Quote__c, RCA_Quote__r.CalculationStatus "
            "FROM Migration_Job__c "
            "WHERE Status__c = 'Succeeded' AND RCA_Quote__c != null AND ")
    found: dict[str, dict] = {}
    if batch_id:
        for r in rest.query(sf, base + f"Migration_Batch__c = '{batch_id}'"):
            found[r["Id"]] = r
    for i in range(0, len(job_ids), reprice.IN_BATCH):
        ids = "','".join(job_ids[i:i + reprice.IN_BATCH])
        for r in rest.query(sf, base + f"Id IN ('{ids}')"):
            found[r["Id"]] = r
    return list(found.values())


def run_reprice(key: str, batch_id: str | None = None, job_ids: list[str] | None = None,
                only_unpriced: bool = True, sf: SalesforceClient | None = None) -> dict[str, int]:
    """Reprice the selected jobs' RCA quotes and record Reprice_Status__c / Reprice_Error__c / Repriced_At__c.
    In batch mode the batch gets Reprice_Status__c (In Progress -> Completed / Completed With Errors / Skipped) and
    Reprice_Started_At__c / Reprice_Completed_At__c. `key` must have been claimed with reprice.try_start(); it is
    released here. Returns counts per result."""
    s = get_settings()
    counts = {"Succeeded": 0, "Failed": 0, "Skipped": 0}
    batch_final = "Completed With Errors"          # unless we get to the end cleanly
    try:
        sf = sf or SalesforceClient()
        if batch_id:
            status.set_batch(sf, batch_id, Reprice_Status__c="In Progress", Reprice_Started_At__c=status.now(),
                             Reprice_Completed_At__c=None)
        rows = select_reprice_jobs(sf, batch_id, job_ids or [])
        todo, skipped = [], []
        for r in rows:
            quote = r.get("RCA_Quote__r") or {}
            if only_unpriced and quote.get("CalculationStatus") in reprice.PRICED:
                if r.get("Reprice_Status__c") != "Succeeded":   # keep an earlier Succeeded result as it is
                    skipped.append({"Id": r["Id"], "Reprice_Status__c": "Skipped", "Reprice_Error__c": None})
                counts["Skipped"] += 1
            else:
                todo.append(reprice.RepriceItem(r["Id"], r["RCA_Quote__c"]))
        status.update_jobs(sf, skipped)
        log.info("reprice %s: %d to reprice, %d already priced (skipped)", key, len(todo), counts["Skipped"])
        if not todo:
            batch_final = "Skipped" if not counts["Skipped"] else "Completed"
            return counts
        status.update_jobs(sf, [{"Id": it.job_id, "Reprice_Status__c": "Queued", "Reprice_Error__c": None,
                                 "Reprice_Tracker_Id__c": None} for it in todo])

        # Final results are written as they arrive, in groups of PROGRESS_FLUSH (console progress bar).
        buffer, block = [], threading.Lock()

        def write(updates: list[dict], force: bool = False) -> None:
            with block:
                buffer.extend(updates)
                ready = buffer[:] if force or len(buffer) >= PROGRESS_FLUSH else []
                if ready:
                    buffer.clear()
            if ready:
                try:
                    status.update_jobs(sf, ready)
                except Exception:
                    log.exception("reprice %s: job update of %d rows failed", key, len(ready))

        def on_result(job_id: str, o: reprice.RepriceOutcome) -> None:
            write([{"Id": job_id, "Reprice_Status__c": "Succeeded" if o.ok else "Failed",
                    "Reprice_Error__c": o.error, "Repriced_At__c": status.now()}])

        def on_async(job_id: str, tracker_id: str) -> None:
            write([{"Id": job_id, "Reprice_Status__c": "In Progress", "Reprice_Tracker_Id__c": tracker_id}], force=True)

        outcomes = reprice.reprice_quotes(sf, todo, s.reprice_concurrency, s.reprice_timeout_s,
                                          s.reprice_pricing_pref, s.reprice_config_method, s.reprice_poll_s,
                                          s.reprice_async_timeout_s, on_result=on_result, on_async=on_async)
        write([], force=True)                      # flush the rest
        for o in outcomes.values():
            counts["Succeeded" if o.ok else "Failed"] += 1
        batch_final = "Completed With Errors" if counts["Failed"] else "Completed"
        return counts
    except Exception:
        log.exception("reprice %s failed unexpectedly", key)
        return counts
    finally:
        reprice.finish(key)
        if batch_id:
            _set_batch_quietly(batch_id, sf, Reprice_Status__c=batch_final, Reprice_Completed_At__c=status.now())
        log.info("reprice %s finished: %s (batch reprice status %s)", key, counts, batch_final if batch_id else "-")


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
