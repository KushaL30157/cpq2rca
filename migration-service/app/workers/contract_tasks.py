"""Contract migration runner (Phase 26-28). Runs in a FastAPI BackgroundTask like the quote batch (D-47), one contract
after another. It never reprices and never calls the quote worker. Per job:
  Extracting (Discovery) -> Validating -> Transforming (Plan) -> Loading (Contract .. Marker) -> Succeeded | Failed
A blocked contract fails before any target write (D-115). The batch roll-up is shared with the quote path."""
import hashlib
import json
import logging

from app.api.schemas import ContractMigrationRequest
from app.contracts import codes
from app.contracts.discover import discover
from app.contracts.load import LoadError, load
from app.contracts.plan import build_plan, resolve_catalog
from app.contracts.validate import validate
from app.migration import status
from app.sf.auth import SalesforceClient

log = logging.getLogger("migration.contracts")


def run_contract_batch(request: ContractMigrationRequest, request_id: str) -> None:
    sf = SalesforceClient()
    log.info("contract batch %s request %s: %d job(s)", request.batchId, request_id, len(request.jobs))
    try:
        for job in request.jobs:
            migrate_contract(sf, job.jobId, job.cpqContractId, request_id)
    finally:
        status.finish_batch(sf, request.batchId)


def migrate_contract(sf: SalesforceClient, job_id: str, contract_id: str, request_id: str) -> None:
    trace = hashlib.sha1(f"{request_id}:{job_id}".encode()).hexdigest()[:16]

    def stage(name: str, job_status: str = "Loading", **extra) -> None:
        status.update_jobs(sf, [{"Id": job_id, "Status__c": job_status, "Stage__c": name, **extra}])

    try:
        stage("Discovery", "Extracting", Started_At__c=status.now(), Worker_Trace_Id__c=trace, Source_Type__c="Contract",
              Error_Code__c=None, Error_Message__c=None)
        d = discover(sf, contract_id)
        stage("Validation", "Validating", Source_Line_Count__c=len(d.lines))
        blockers = validate(d)
        if not blockers:
            stage("Plan", "Transforming")
            plan, blockers = build_plan(d, resolve_catalog(sf, d), job_id)
        if blockers:
            _fail(sf, job_id, blockers[0][0], "\n".join(f"{c}: {m}" for c, m in blockers), d.summary())
            return
        stage("Contract", Mapping_Snapshot__c=json.dumps({"discovery": d.summary(), "plan": plan.snapshot()}, default=str))
        result = load(sf, plan, stage=lambda name: stage(name))
        status.update_jobs(sf, [{"Id": job_id, "Status__c": "Succeeded", "Stage__c": "Done", "RCA_Contract__c": result.contract_id,
                                 "Order_Count__c": 1, "Asset_Count__c": len(result.assets),
                                 "Migrated_Line_Count__c": len(result.assets), "Completed_At__c": status.now()}])
        log.info("contract %s -> RCA contract %s, order %s, %d assets", contract_id, result.contract_id, result.order_id, len(result.assets))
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
