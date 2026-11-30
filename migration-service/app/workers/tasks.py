"""Batch processing (spec 7). Basic version (D-47): runs in a FastAPI BackgroundTask; plain functions so they can become Celery
tasks later. Pipeline per chunk: EXTRACT -> VALIDATE -> TRANSFORM -> LOAD (A-D) -> CALLBACK.
After the last chunk: a separate REPRICE run (Phase 15) on the batch's Succeeded jobs; also callable via POST /v1/reprices."""
import hashlib
import logging
import threading
from concurrent.futures import ThreadPoolExecutor

import httpx

from app.api.schemas import MigrationRequest
from app.core.config import get_settings
from app.migration import codes, reconcile, reprice, status
from app.sf import rest
from app.sf.auth import SalesforceClient
from app.migration.extract import CapabilityCache, extract, soql_in
from app.migration.load import load
from app.migration.load_plan import load_plan, target_access_errors
from app.migration.transform import snapshot, transform_phase19, transform_quote
from app.migration.validate import validate_phase19, validate_quote
from app.sf.bulk import BulkClient

log = logging.getLogger("migration.worker")


def run_batch(request: MigrationRequest, request_id: str) -> None:
    s = get_settings()
    size = s.chunk_size
    jobs = request.jobs
    chunks = [jobs[i:i + size] for i in range(0, len(jobs), size)]
    log.info("batch %s request %s: %d jobs in %d chunk(s)", request.batchId, request_id, len(jobs), len(chunks))
    bulk = BulkClient() if s.phase19_enabled else None
    capabilities = CapabilityCache(bulk.sf) if bulk else None
    if bulk and bulk.sf.auth.token().org_id[:15] != "00DdN000012SXAg":
        raise RuntimeError("Phase 19 must run in cpq2rca")
    for n, chunk in enumerate(chunks, start=1):
        migrate_chunk(request.batchId, f"{request_id}-{n}", [j.model_dump() for j in chunk], bulk, capabilities)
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
    base = ("SELECT Id, Reprice_Status__c, RCA_Quote__c, RCA_Quote__r.CalculationStatus, Mapping_Snapshot__c "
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
        todo, skipped, prefailed = [], [], []
        verify = {}
        for r in rows:
            quote = r.get("RCA_Quote__r") or {}
            try:
                baseline = reconcile.saved_baseline(r.get("Mapping_Snapshot__c"))
            except (KeyError, ValueError, TypeError, ArithmeticError):
                prefailed.append({"Id": r["Id"], "Reprice_Status__c": "Failed",
                                  "Reprice_Error__c": "PRICE_NOT_VERIFIED: invalid Phase 19 price baseline"})
                continue
            priced = r.get("Reprice_Status__c") == "Succeeded" if baseline else quote.get("CalculationStatus") in reprice.PRICED
            if only_unpriced and priced:
                if r.get("Reprice_Status__c") != "Succeeded":   # keep an earlier Succeeded result as it is
                    skipped.append({"Id": r["Id"], "Reprice_Status__c": "Skipped", "Reprice_Error__c": None})
                counts["Skipped"] += 1
            else:
                if baseline:
                    try:
                        previous = reconcile.price_timestamp(sf, r["RCA_Quote__c"])
                    except (RuntimeError, ValueError, httpx.HTTPError):
                        prefailed.append({"Id": r["Id"], "Reprice_Status__c": "Failed",
                                          "Reprice_Error__c": "PRICE_NOT_VERIFIED: pricing timestamp is unreadable"})
                        continue
                    verify[r["Id"]] = (r["RCA_Quote__c"], baseline, previous)
                todo.append(reprice.RepriceItem(r["Id"], r["RCA_Quote__c"]))
        counts["Failed"] += len(prefailed)
        status.update_jobs(sf, skipped + prefailed)
        log.info("reprice %s: %d to reprice, %d already priced (skipped)", key, len(todo), counts["Skipped"])
        if not todo:
            batch_final = ("Completed With Errors" if prefailed else "Completed" if counts["Skipped"] else "Skipped")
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

        def record_result(job_id: str, o: reprice.RepriceOutcome) -> None:
            write([{"Id": job_id, "Reprice_Status__c": "Succeeded" if o.ok else "Failed",
                    "Reprice_Error__c": o.error, "Repriced_At__c": status.now()}])

        def on_result(job_id: str, o: reprice.RepriceOutcome) -> None:
            if o.ok and job_id in verify:
                write([{"Id": job_id, "Reprice_Status__c": "In Progress"}])
            else:
                record_result(job_id, o)

        def on_async(job_id: str, tracker_id: str) -> None:
            write([{"Id": job_id, "Reprice_Status__c": "In Progress", "Reprice_Tracker_Id__c": tracker_id}], force=True)

        outcomes = reprice.reprice_quotes(sf, todo, s.reprice_concurrency, s.reprice_timeout_s,
                                          s.reprice_pricing_pref, s.reprice_config_method, s.reprice_poll_s,
                                          s.reprice_async_timeout_s, on_result=on_result, on_async=on_async)
        def verify_one(job_id: str) -> tuple[str, reprice.RepriceOutcome]:
            error = reconcile.verify_price(sf, *verify[job_id])
            outcome = outcomes[job_id]
            return job_id, reprice.RepriceOutcome(error is None, error, outcome.tracker_id, outcome.ms)

        pending = [job_id for job_id, result in outcomes.items() if result.ok and job_id in verify]
        if pending:
            write([], force=True)
            with ThreadPoolExecutor(max_workers=max(1, s.reprice_concurrency)) as pool:
                for job_id, result in pool.map(verify_one, pending):
                    outcomes[job_id] = result
                    record_result(job_id, result)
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


def _load_phase19(bulk, extracted, checks, job_by_quote, finalize) -> None:
    sf = bulk.sf
    job_ids = [job_by_quote[qid] for qid in checks]
    if not job_ids:
        return
    status.set_stage(sf, job_ids, "Transforming")
    existing = {row["Id"]: row for row in rest.query(
        sf, "SELECT Id, Mapping_Snapshot__c, Bulk_Job_Ids__c FROM Migration_Job__c "
            f"WHERE Id IN {soql_in(job_ids)}")}
    for qid, check in checks.items():
        job_id = job_by_quote[qid]
        result = {"Id": job_id, "Status__c": "Failed", "Migrated_Line_Count__c": 0,
                  "Source_Line_Count__c": len(extracted.lines[qid])}
        try:
            plan = transform_phase19(extracted.quotes[qid], check, job_id)
            issues = target_access_errors(plan, extracted.capabilities)
            if issues:
                result.update(Error_Code__c=codes.TARGET_ACCESS_MISSING, Error_Message__c=", ".join(issues))
            elif len(plan.snapshot()) > status.MAX_SNAPSHOT:
                result.update(Error_Code__c=codes.QUOTE_DATA_NOT_RECONCILABLE,
                              Error_Message__c="Phase 19 baseline exceeds tracking capacity")
            elif job_id not in existing:
                result.update(Error_Code__c=codes.LOAD_STATE_UNKNOWN, Error_Message__c="Migration job is unreadable")
            else:
                status.set_stage(sf, [job_id], "Loading")
                for line in check.lines:
                    source = line.line
                    if partial := check.partial_terms.get(source["Id"]):
                        log.info("Phase 21 quote %s line %s CPQ multiplier=%s estimated RCA periods=%s",
                                 qid, source["Id"], source.get("SBQQ__ProrateMultiplier__c"), partial.periods)
                outcome = load_plan(bulk, plan, existing[job_id], extracted.query_jobs)
                if outcome.ok:
                    result.update(Status__c="Succeeded", RCA_Quote__c=outcome.rca_quote_id,
                                  Migrated_Line_Count__c=outcome.line_count, Error_Code__c=None, Error_Message__c=None)
                else:
                    result.update(RCA_Quote__c=outcome.rca_quote_id, Error_Code__c=outcome.error_code,
                                  Error_Message__c="\n".join(outcome.errors))
        except (ValueError, ArithmeticError) as exc:
            result.update(Error_Code__c=codes.QUOTE_DATA_NOT_RECONCILABLE, Error_Message__c=type(exc).__name__)
        result["Completed_At__c"] = status.now()
        finalize([result])


def migrate_chunk(batch_id: str, chunk_id: str, jobs: list[dict], bulk: BulkClient | None = None,
                  capabilities: CapabilityCache | None = None) -> None:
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
        settings = get_settings()
        capabilities = (capabilities or CapabilityCache(sf)) if settings.phase19_enabled else None
        extracted = extract(bulk, list(job_by_quote), capabilities, settings)
        quotes, lines_by_quote, catalog = extracted.quotes, extracted.lines, extracted.catalog
        query_jobs = extracted.query_jobs
        log.info("chunk %s extracted %d quotes, %d lines; query jobs %s", chunk_id, len(quotes),
                 sum(map(len, lines_by_quote.values())), query_jobs)

        # 2. VALIDATE
        status.set_stage(sf, list(open_jobs), "Validating")
        failed, checks = [], {}
        phase19_recovery = set()
        if not capabilities:
            retry_ids = [j["jobId"] for j in jobs if j.get("attempt", 1) > 1]
            if retry_ids:
                previous = rest.query(sf, "SELECT Id, Mapping_Snapshot__c, Bulk_Job_Ids__c FROM Migration_Job__c "
                                          f"WHERE Id IN {soql_in(retry_ids)}")
                phase19_recovery = {row["Id"] for row in previous
                                    if (row.get("Mapping_Snapshot__c") or "").startswith('{"price"')
                                    or (row.get("Bulk_Job_Ids__c") or "").startswith('{"version":2')}
        for qid, job_id in job_by_quote.items():
            quote, lines = quotes.get(qid), lines_by_quote.get(qid, [])
            common = {"Id": job_id, "Source_Line_Count__c": len(lines)}
            if not capabilities:
                common["Bulk_Job_Ids__c"] = ", ".join(query_jobs)
            if job_id in phase19_recovery:
                failed.append({"Id": job_id, "Status__c": "Failed", "Error_Code__c": codes.LOAD_STATE_UNKNOWN,
                               "Error_Message__c": "Resume the version 2 write journal using Phase 19",
                               "Completed_At__c": status.now()})
                continue
            if quote is None:
                failed.append({**common, "Status__c": "Failed", "Error_Code__c": codes.UNEXPECTED,
                               "Error_Message__c": f"CPQ quote {qid} not found", "Completed_At__c": status.now()})
                continue
            try:
                check = (validate_phase19(quote, lines, extracted, settings, job_id) if capabilities
                         else validate_quote(quote, lines, catalog))
            except (ValueError, ArithmeticError) as exc:
                failed.append({**common, "Status__c": "Failed", "Error_Code__c": codes.QUOTE_DATA_NOT_RECONCILABLE,
                               "Error_Message__c": f"Invalid source quote data ({type(exc).__name__})",
                               "Completed_At__c": status.now()})
                continue
            if check.ok:
                checks[qid] = check
            else:
                failed.append({**common, "Status__c": "Failed", "Error_Code__c": check.error_code,
                               "Error_Message__c": check.error_message(), "Completed_At__c": status.now()})
        finalize(failed)
        log.info("chunk %s validation: %d ok, %d failed", chunk_id, len(checks), len(failed))

        if capabilities:
            _load_phase19(bulk, extracted, checks, job_by_quote, finalize)
            return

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
