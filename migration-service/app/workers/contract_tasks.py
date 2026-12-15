"""Contract migration runner (Phase 26-28). Runs in a FastAPI BackgroundTask like the quote batch (D-47), one contract
after another. It never reprices and never calls the quote worker. Per job:
  Extracting (Discovery) -> Validating -> Transforming (Plan) -> Loading (Contract .. Assets, Amendment k/n, Reconcile, Marker)
  -> Succeeded | Failed. Phase 30: committed amendments are replayed in order after the initial sale, then reconciled.
A blocked contract fails before any target write (D-115). The batch roll-up is shared with the quote path."""
import hashlib
import json
import logging
from decimal import Decimal

from app.api.schemas import ContractMigrationRequest
from app.automation import batch as automation
from app.contracts import codes
from app.contracts.discover import discover
from app.contracts.lineage import build_events
from app.contracts.load import LoadError, load, load_amendment, mark
from app.contracts.plan import build_amendment_plans, build_plan, resolve_catalog
from app.contracts.reconcile import expected_timelines, reconcile
from app.contracts.validate import validate
from app.core.config import get_settings
from app.mappings.apply import MappingSet, for_run
from app.migration import status
from app.migration.extract import CapabilityCache
from app.sf.auth import SalesforceClient

log = logging.getLogger("migration.contracts")


def run_contract_batch(request: ContractMigrationRequest, request_id: str) -> None:
    sf = SalesforceClient()
    log.info("contract batch %s request %s: %d job(s)", request.batchId, request_id, len(request.jobs))
    # Phase 41f: org automation off around the batch when AUTOMATION_CONTROL_ENABLED (off: exactly as before)
    window = automation.prepare(sf, request.batchId, lambda: [j.jobId for j in request.jobs])
    if window == automation.FAILED:
        return
    try:
        # Phase 36 (D-154): custom mappings, once per batch from the in-memory copy; they never fail a job
        mappings = for_run(CapabilityCache(sf), "contract")
        if mappings:
            log.info("contract batch %s: %d custom mapping(s) applied, %d skipped", request.batchId,
                     len(mappings.mappings), len(mappings.skipped))
        for job in request.jobs:
            migrate_contract(sf, job.jobId, job.cpqContractId, request_id, mappings)
    finally:
        if window == automation.JOINED:
            log.info("contract batch %s status -> %s", request.batchId, automation.finish(sf, request.batchId))
        else:
            status.finish_batch(sf, request.batchId)


def migrate_contract(sf: SalesforceClient, job_id: str, contract_id: str, request_id: str,
                     mappings: MappingSet | None = None) -> None:
    mappings = mappings or MappingSet()
    trace = hashlib.sha1(f"{request_id}:{job_id}".encode()).hexdigest()[:16]

    def stage(name: str, job_status: str = "Loading", **extra) -> None:
        status.update_jobs(sf, [{"Id": job_id, "Status__c": job_status, "Stage__c": name, **extra}])

    try:
        stage("Discovery", "Extracting", Started_At__c=status.now(), Worker_Trace_Id__c=trace, Source_Type__c="Contract",
              Error_Code__c=None, Error_Message__c=None)
        d = discover(sf, contract_id, {obj: mappings.source_fields(obj) for obj in ("Contract", "Order", "OrderItem")})
        stage("Validation", "Validating", Source_Line_Count__c=len(d.lines))
        blockers = validate(d)
        events, ignored = [], []
        if not blockers:
            stage("Plan", "Transforming")
            events, lineage_blockers, ignored = build_events(d)
            cat = resolve_catalog(sf, d)
            plan, blockers = build_plan(d, cat, job_id, get_settings().contract_default_bill_to_contact_id or None)
            blockers += lineage_blockers
            if plan and not blockers:
                amendment_plans, blockers = build_amendment_plans(d, events, cat, plan, job_id,
                                                                  pin_cpq_total=get_settings().contract_pin_cpq_total)
        if blockers:
            _fail(sf, job_id, blockers[0][0], "\n".join(f"{c}: {m}" for c, m in blockers), d.summary())
            return
        custom = mappings.apply_contract(d, plan, amendment_plans) if mappings else None
        snapshot = {"discovery": d.summary(), "ignoredUncommittedAmendments": ignored, "plan": plan.snapshot(),
                    "amendments": [ap.snapshot() for ap in amendment_plans]}
        if custom:
            snapshot["customMappings"] = custom["mappings"]
            if custom.get("skipped"):
                snapshot["customMappingsSkipped"] = custom["skipped"]
        stage("Contract", Mapping_Snapshot__c=json.dumps(snapshot, default=str))
        result = load(sf, plan, stage=lambda name: stage(name), mark_source=False,
                      reuse=get_settings().contract_reuse_source)
        # Phase 39 (D-158): in place, the plan's Contract record (and any Contract custom mapping) isn't written
        snapshot["contractMode"] = "reuse" if result.reused else "new"
        assets = dict(result.assets)
        variances = []
        for k, ap in enumerate(amendment_plans, start=1):
            stage(f"Amendment {k}/{len(amendment_plans)}")
            done = load_amendment(sf, ap, result.contract_id, assets, get_settings().contract_amount_tolerance_pct,
                                  pin_cpq_total=get_settings().contract_pin_cpq_total)
            assets.update(done.new_assets)
            variances += [{"order": ap.cpq_order["OrderNumber"], **v} for v in done.variances]
        stage("Reconcile")
        problems = reconcile(sf, expected_timelines(d, events), assets)
        variance = float(sum(Decimal(v["diff"]) for v in variances))
        snapshot["amountVariances"] = variances
        if problems:
            _fail(sf, job_id, codes.RECONCILE_MISMATCH, "Activated RCA records differ from CPQ (review): " + "; ".join(problems))
            status.update_jobs(sf, [{"Id": job_id, "RCA_Contract__c": result.contract_id, "Amount_Variance__c": variance,
                                     "Mapping_Snapshot__c": json.dumps(snapshot, default=str)}])
            return
        mark(sf, plan.contract["Legacy_CPQ_Contract__c"], result.contract_id, stage)
        status.update_jobs(sf, [{"Id": job_id, "Status__c": "Succeeded", "Stage__c": "Done", "RCA_Contract__c": result.contract_id,
                                 "Order_Count__c": 1 + len(amendment_plans), "Asset_Count__c": len(set(assets.values())),
                                 "Migrated_Line_Count__c": len(result.assets), "Amount_Variance__c": variance,
                                 "Mapping_Snapshot__c": json.dumps(snapshot, default=str), "Completed_At__c": status.now()}])
        log.info("contract %s -> RCA contract %s, %d amendment(s), %d assets, variance %s", contract_id, result.contract_id,
                 len(amendment_plans), len(set(assets.values())), variance)
    except LoadError as e:
        _fail(sf, job_id, e.code, str(e))
    except Exception as e:  # noqa: BLE001 - every job must end terminal
        log.exception("contract %s failed", contract_id)
        _fail(sf, job_id, codes.UNEXPECTED, f"{type(e).__name__}: {e}")


def _fail(sf: SalesforceClient, job_id: str, code: str, message: str, discovery: dict | None = None) -> None:
    fields = {"Id": job_id, "Status__c": "Failed", "Error_Code__c": code, "Error_Message__c": message, "Completed_At__c": status.now()}
    if discovery is not None:
        fields["Mapping_Snapshot__c"] = json.dumps({"discovery": discovery}, default=str)
    try:
        status.update_jobs(sf, [fields])
    except Exception:  # noqa: BLE001
        log.exception("could not record failure of job %s", job_id)
