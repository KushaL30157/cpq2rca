"""Manage Phase 43 preview tracking and publish the preview File."""
from collections import Counter
import logging
from threading import Lock

from pydantic import ValidationError

from app.contracts.soql import query_in
from app.core.config import get_settings
from app.migration import status
from app.products.config import ProductConfig
from app.products.ledger import Ledger, PLAN_TITLE, ROLLBACK_TITLE
from app.products.load import Loader
from app.products.preview import SCHEMA_VERSION, build_preview, canonical_json, fingerprint
from app.products.reindex import refresh
from app.products.report import build_report
from app.products.rollback import rollback
from app.products.verify import reconcile
from app.sf import rest
from app.sf.auth import SalesforceClient

log = logging.getLogger("migration.products")
_lock = Lock()
_active_request = None
RESULT_TITLE = "D1 Migration Report"
ROLLBACK_INTENT = "D1 Rollback Intent"


class ExecutionBlocked(ValueError):
    """A precondition failed before further catalog writes."""


def reserve_write(request_id):
    global _active_request
    with _lock:
        if _active_request:
            return _active_request
        _active_request = request_id
        return None


def release_write(request_id):
    global _active_request
    with _lock:
        if _active_request == request_id:
            _active_request = None


def checked_batch_patch(sf, batch_id, **fields):
    rows = rest.patch_records(sf, "Migration_Batch__c", [{"Id": batch_id, **fields}])
    if len(rows) != 1 or not rows[0].get("success"):
        raise RuntimeError(f"Could not update product preview batch {batch_id}: {rows}")


def write_jobs(sf, batch_id, preview, request_id, *, executing=False):
    existing = query_in(
        sf, "SELECT Id, CPQ_Product__c, Idempotency_Key__c FROM Migration_Job__c WHERE Migration_Batch__c IN {ids}"
            " AND Source_Type__c = 'Product'", [batch_id]
    )
    jobs = {r["Idempotency_Key__c"]: r["Id"] for r in existing}
    blockers = {}
    for issue in preview["issues"]:
        if issue["severity"] == "blocker":
            blockers.setdefault(issue["product_id"], issue)
    creates, updates = [], []
    finished = status.now()
    for product in preview["products"]:
        pid = product["sourceId"]
        # Apex and SOQL use 18-character IDs. Missing IDs have no valid lookup.
        key = f"product:{batch_id}:{pid}"
        outcome = product["outcome"]
        blocker = blockers.get(pid, {})
        payload = {
            "Source_Type__c": "Product", "RCA_Product__c": product["targetId"],
            "Stage__c": "Preview", "Status__c": "Failed" if outcome == "Blocked" else "Succeeded",
            "Outcome__c": {"Blocked": "Failed", "Skipped": "Skipped"}.get(outcome),
            "Runtime_Ready__c": False, "Completed_At__c": finished, "Worker_Trace_Id__c": request_id[:16],
            "Error_Code__c": blocker.get("code"), "Error_Message__c": blocker.get("message"),
            "Pending_Dependencies__c": bounded_json(product["pendingDependencies"], status.MAX_TEXT),
            "Mapping_Snapshot__c": canonical_json({
                "planHash": preview["planHash"], "sourceId": pid,
                "previewOutcome": outcome, "issueCodes": product["issueCodes"],
            }).decode("utf-8"),
        }
        if executing:
            payload.update(Stage__c="Catalog", Status__c="Loading", Outcome__c=None,
                           Started_At__c=finished, Completed_At__c=None)
        if key in jobs:
            if not executing:
                updates.append({"Id": jobs[key], **payload})
        else:
            creates.append({"Migration_Batch__c": batch_id, "Idempotency_Key__c": key,
                            "CPQ_Product__c": pid if product["source"]["product"] else None, **payload})
    for start in range(0, len(creates), rest.BATCH):
        chunk = creates[start:start + rest.BATCH]
        ids = rest.create_records(sf, "Migration_Job__c", chunk)
        jobs.update((row["Idempotency_Key__c"], record_id) for row, record_id in zip(chunk, ids, strict=True))
    status.update_jobs(sf, updates)
    return {p["sourceId"]: jobs[f"product:{batch_id}:{p['sourceId']}"] for p in preview["products"]}


def bounded_json(values, limit):
    content = canonical_json(values).decode("utf-8")
    if len(content) <= limit:
        return content
    return canonical_json({"count": len(values), "detail": "See the batch preview File"}).decode("utf-8")


def run_product_preview(batch_id: str, org_id: str, request_id: str):
    settings = get_settings()
    sf = SalesforceClient()
    with sf.http:
        try:
            _run(sf, batch_id, org_id, request_id, settings)
        except Exception:
            log.exception("Product preview %s failed", batch_id)


def _verify_org(sf, org_id, settings):
    actor_org = sf.auth.token().org_id
    if not settings.product_migration_enabled or not actor_org or actor_org[:15] != org_id[:15] or (
        actor_org[:15] != settings.expected_org_id[:15]
    ):
        raise ValueError("Product preview is disabled or the integration org is unexpected")


def _run(sf, batch_id, org_id, request_id, settings):
    _verify_org(sf, org_id, settings)
    batches = query_in(sf, "SELECT Id, Type__c, Configuration__c, Status__c FROM Migration_Batch__c WHERE Id IN {ids}",
                       [batch_id])
    if len(batches) != 1 or batches[0]["Type__c"] != "Product Preview":
        raise ValueError("A Product Preview batch is required")
    batch = batches[0]
    if batch["Status__c"] not in {"Draft", "Submitted"}:
        raise ValueError("Product preview batch has already started")
    batch_id = batch["Id"]
    try:
        checked_batch_patch(sf, batch_id, Status__c="In Progress", Service_Request_Id__c=request_id)
        config = ProductConfig.model_validate_json(batch["Configuration__c"] or "{}")
        preview = build_preview(sf, config, settings)
        write_jobs(sf, batch_id, preview, request_id)
        rest.upload_file(sf, "D1 Product Preview", f"product-preview-{preview['planHash'][:12]}.json",
                         canonical_json(preview), batch_id)
        summary = preview["summary"]
        outcomes = Counter(p["outcome"] for p in preview["products"])
        checked_batch_patch(
            sf, batch_id, Status__c="Completed With Errors" if summary["blockers"] else "Completed",
            Completed_At__c=status.now(), Preview_Hash__c=preview["planHash"], Dispatch_Response__c=None,
            Preview_Blocker_Count__c=summary["blockers"], Preview_Warning_Count__c=summary["warnings"],
            Product_Reused_Count__c=outcomes["Reuse"], Product_Skipped_Count__c=outcomes["Skipped"],
        )
    except Exception as exc:
        checked_batch_patch(sf, batch_id, Status__c="Completed With Errors", Completed_At__c=status.now(),
                            Preview_Hash__c=None, Dispatch_Response__c=f"PRODUCT_PREVIEW_FAILED: {exc}"[:status.MAX_TEXT])
        raise


def _batches(sf, ids):
    return query_in(sf, "SELECT Id, Type__c, Status__c, Preview_Batch__c, Preview_Hash__c, Configuration__c "
                        "FROM Migration_Batch__c WHERE Id IN {ids}", ids)


def _safe_plan(plan, expected_hash):
    if (plan.get("schemaVersion") != SCHEMA_VERSION or not expected_hash or expected_hash != plan.get("planHash")
            or fingerprint(plan) != expected_hash or not plan.get("canExecute")):
        raise ExecutionBlocked("PREVIEW_STALE: The approved preview is missing, changed or blocked")


def _approved_plan(sf, batch, settings):
    if not batch["Preview_Batch__c"]:
        raise ExecutionBlocked("PREVIEW_REQUIRED: Link a completed Product Preview batch")
    previews = _batches(sf, [batch["Preview_Batch__c"]])
    if (len(previews) != 1 or previews[0]["Type__c"] != "Product Preview" or previews[0]["Status__c"] != "Completed"):
        raise ExecutionBlocked("PREVIEW_REQUIRED: Link a completed Product Preview batch")
    source = previews[0]
    try:
        config = ProductConfig.model_validate_json(source["Configuration__c"] or "{}")
        requested = (ProductConfig.model_validate_json(batch["Configuration__c"])
                     if batch.get("Configuration__c") else config)
    except ValidationError as exc:
        raise ExecutionBlocked("PREVIEW_INVALID: The approved product configuration is invalid") from exc
    if requested != config:
        raise ExecutionBlocked("PREVIEW_STALE: Batch configuration differs from the approved preview")
    plan = build_preview(sf, config, settings)
    _safe_plan(plan, source["Preview_Hash__c"])
    return plan


def _source_signature(plan):
    return canonical_json({
        "products": [{"id": row["sourceId"], "source": {k: v for k, v in row["source"].items()
                      if k not in ("existingGroups", "existingComponents")}} for row in plan["products"]],
        "books": plan["sourcePriceBooks"],
    })


def _execution_plan(sf, ledger, batch, settings, mode):
    saved = ledger.versions(PLAN_TITLE)
    if batch.get("Preview_Hash__c"):
        if not saved:
            raise ExecutionBlocked("EXECUTION_PLAN_MISSING: Restore the approved execution File before resuming")
        plan = ledger.download(saved[-1]["Id"])
        _safe_plan(plan, batch["Preview_Hash__c"])
        if mode == "EXECUTE":
            raise ExecutionBlocked("ALREADY_EXECUTED: Use RETRY for a started batch")
        if mode == "RETRY":
            # This batch's own writes alter target planning. Compare just the source
            # evidence, then continue the immutable original operation list.
            current = build_preview(sf, ProductConfig.model_validate(plan["configuration"]), settings)
            if _source_signature(current) != _source_signature(plan):
                raise ExecutionBlocked("SOURCE_CHANGED: Roll back or review the partial batch before a new preview")
        return plan
    if mode == "ROLLBACK":
        raise ExecutionBlocked("EXECUTION_PLAN_MISSING: This batch has no approved execution")
    plan = _approved_plan(sf, batch, settings)
    ledger.upload(PLAN_TITLE, plan)
    checked_batch_patch(sf, batch["Id"], Preview_Hash__c=plan["planHash"],
                        Configuration__c=canonical_json(plan["configuration"]).decode("utf-8"))
    return plan


def _write_results(sf, batch_id, jobs, report, request_id):
    rows = []
    bulk_ids = bounded_json(report["bulkJobIds"], status.MAX_TEXT)
    for p in report["products"]:
        issue = next(iter(p["issues"]), {})
        rows.append({
            "Id": jobs[p["sourceId"]], "Status__c": "Failed" if p["outcome"] in {"Partial", "Failed"} else "Succeeded",
            "Stage__c": "Verification", "Outcome__c": p["outcome"], "RCA_Product__c": p["targetId"],
            "Runtime_Ready__c": p["runtimeReady"], "Completed_At__c": status.now(),
            "Pending_Dependencies__c": bounded_json(p["pendingDependencies"], status.MAX_TEXT),
            "Mapping_Snapshot__c": bounded_json(p, status.MAX_SNAPSHOT), "Bulk_Job_Ids__c": bulk_ids,
            "Error_Code__c": issue.get("code"), "Error_Message__c": issue.get("message"),
            "Worker_Trace_Id__c": request_id,
        })
    status.update_jobs(sf, rows)
    summary = report["summary"]
    counts = summary["outcomes"]
    checked_batch_patch(sf, batch_id, Status__c="Completed With Errors" if report["issues"] or summary["blockedOrPartial"]
                        else "Completed", Completed_At__c=status.now(),
                        Product_Migrated_Count__c=counts.get("Migrated", 0), Product_Reused_Count__c=counts.get("Reused", 0),
                        Product_Skipped_Count__c=counts.get("Skipped", 0), Product_Partial_Count__c=counts.get("Partial", 0),
                        Product_Runtime_Ready_Count__c=summary["runtimeReady"], Dispatch_Response__c=None)


def _perform_rollback(sf, ledger, loader, settings):
    if not ledger.versions(ROLLBACK_INTENT):
        ledger.upload(ROLLBACK_INTENT, {"planHash": loader.preview["planHash"]})
    report = rollback(sf, ledger, loader)
    prior = ledger.versions(ROLLBACK_TITLE)
    if prior and not report["refreshPending"]:
        earlier = ledger.download(prior[-1]["Id"])
        report["refreshPending"] = earlier.get("refreshPending", False)
    # An interrupted rollback is also a journaled recovery operation.
    if report["refreshPending"]:
        report["refresh"] = refresh(sf, settings)
        report["refreshPending"] = report["refresh"]["status"] != "Completed"
    ledger.upload(ROLLBACK_TITLE, report)
    jobs = query_in(sf, "SELECT Id, CPQ_Product__c, RCA_Product__c FROM Migration_Job__c WHERE Migration_Batch__c IN {ids} "
                        "AND Source_Type__c = 'Product'", [ledger.batch_id])
    deleted_rows = [ledger.get(change) for change in loader.changes.values()
                    if change["action"] == "create" and change["object"] == "Product2"]
    deleted_rows = [row for row in deleted_rows if row and row["Action__c"] == "Rolled Back"]
    deleted = {row["Target_Id__c"] for row in deleted_rows}
    incomplete = set()
    for item in report["retained"] + report["errors"]:
        owners = loader.changes[item["key"]]["owners"]
        incomplete.update(owners or [p["sourceId"] for p in loader.preview["products"]])
    removed_products = {row["Source_Id__c"] for row in deleted_rows}
    counts = Counter()
    updates = []
    for job in jobs:
        pid = job["CPQ_Product__c"]
        partial = pid in incomplete
        target = None if job["RCA_Product__c"] in deleted or pid in removed_products else job["RCA_Product__c"]
        outcome = "Partial" if partial else "Reused" if target else "Skipped"
        counts[outcome] += 1
        updates.append({"Id": job["Id"], "Runtime_Ready__c": False, "Stage__c": "Rollback",
                        "RCA_Product__c": target, "Status__c": "Failed" if partial else "Succeeded",
                        "Outcome__c": outcome, "Completed_At__c": status.now(),
                        "Error_Code__c": "ROLLBACK_PARTIAL" if partial else None,
                        "Error_Message__c": "See D1 Rollback Report" if partial else None})
    status.update_jobs(sf, updates)
    checked_batch_patch(sf, ledger.batch_id, Status__c="Completed" if report["complete"] else "Completed With Errors",
                        Completed_At__c=status.now(), Dispatch_Response__c="ROLLED_BACK" if report["complete"]
                        else "ROLLBACK_PARTIAL: See D1 Rollback Report", Product_Runtime_Ready_Count__c=0,
                        Product_Migrated_Count__c=0, Product_Reused_Count__c=counts["Reused"],
                        Product_Skipped_Count__c=counts["Skipped"], Product_Partial_Count__c=counts["Partial"])


def _run_mutation(sf, batch_id, org_id, request_id, mode, settings):
    _verify_org(sf, org_id, settings)
    rows = _batches(sf, [batch_id])
    if len(rows) != 1 or rows[0]["Type__c"] != "Product Migration":
        raise ExecutionBlocked("A Product Migration batch is required")
    batch = rows[0]
    batch_id = batch["Id"]
    if mode == "EXECUTE" and batch["Status__c"] not in {"Draft", "Submitted"}:
        raise ExecutionBlocked("ALREADY_STARTED: Use RETRY for a started batch")
    # Other orphaned batches must be recovered before this one can load against
    # mutable catalog data. The worker reservation serializes the normal service.
    active = rest.query(sf, "SELECT Id FROM Migration_Batch__c WHERE Type__c = 'Product Migration' "
                            "AND Status__c = 'In Progress'")
    if any(row["Id"] != batch_id for row in active):
        queued_status = "Dispatch Failed" if batch["Status__c"] in {"Draft", "Submitted"} else batch["Status__c"]
        checked_batch_patch(sf, batch_id, Status__c=queued_status,
                            Dispatch_Response__c="PRODUCT_BATCH_BUSY: Resume the active product batch first")
        return
    ledger = Ledger(sf, batch_id)
    if mode != "ROLLBACK" and (ledger.versions(ROLLBACK_INTENT) or
                               any(row["Action__c"] == "Rolled Back" for row in ledger.rows.values())):
        raise ExecutionBlocked("A rollback has started. Use a new preview and batch for a subsequent migration")
    try:
        checked_batch_patch(sf, batch_id, Status__c="In Progress", Service_Request_Id__c=request_id,
                            Completed_At__c=None, Dispatch_Response__c=None)
        plan = _execution_plan(sf, ledger, batch, settings, mode)
        loader = Loader(sf, ledger, plan, bulk_min_rows=settings.product_bulk_min_rows)
        if mode == "ROLLBACK":
            _perform_rollback(sf, ledger, loader, settings)
        else:
            ledger.job_ids = write_jobs(sf, batch_id, plan, request_id, executing=True)
            loader.apply()
            actual, differences = reconcile(sf, loader)
            refresh_result = refresh(sf, settings) if loader.ids else {"status": "Pending", "message": "No catalog targets"}
            report = build_report(sf, loader, actual, differences, refresh_result)
            ledger.upload(RESULT_TITLE, report)
            _write_results(sf, batch_id, ledger.job_ids, report, request_id)
    except ExecutionBlocked as exc:
        checked_batch_patch(sf, batch_id, Status__c="Completed With Errors", Completed_At__c=status.now(),
                            Dispatch_Response__c=str(exc))
    except Exception as exc:
        # A transport interruption can leave a submitted Bulk job or an atomic
        # write with an unknown response. Keep the batch recoverable and guard
        # against newer executions until it is reconciled.
        checked_batch_patch(sf, batch_id, Dispatch_Response__c=f"RECOVERY_REQUIRED: {exc}"[:status.MAX_TEXT])
        raise


def run_product_mutation(batch_id, org_id, request_id, mode):
    try:
        sf = SalesforceClient()
        with sf.http:
            _run_mutation(sf, batch_id, org_id, request_id, mode, get_settings())
    except Exception:
        log.exception("Product %s request %s failed for batch %s", mode, request_id, batch_id)
    finally:
        release_write(request_id)
