"""Run D1 acceptance through the Apex entry points used by the Products tab."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "migration-service"))

from app.products.ledger import batch_files, download_file  # noqa: E402
from app.sf import rest  # noqa: E402
from app.sf.auth import SalesforceClient  # noqa: E402

ORG = "cpq2rca"
ORG_ID = "00DdN000012SXAg"
SF = shutil.which("sf") or shutil.which("sf.cmd")
OUTPUT = ROOT / "migration-service" / "data" / "phase43h"
BATCH_ID = re.compile(r"a1M[a-zA-Z0-9]{12}(?:[a-zA-Z0-9]{3})?")
TERMINAL = {"Completed", "Completed With Errors", "Dispatch Failed"}
INTERRUPT_WORKER = r"""
import os
import sys
from uuid import uuid4
from app.core.config import get_settings
from app.sf.auth import SalesforceClient
from app.sf.bulk import BulkClient
from app.workers.product_tasks import _run_mutation

wait = BulkClient._wait
def stop_after_submit(self, path):
    if path.startswith("jobs/ingest/"):
        print("D1 INTERRUPTED " + path.rsplit("/", 1)[1], flush=True)
        os._exit(75)
    return wait(self, path)

BulkClient._wait = stop_after_submit
settings = get_settings().model_copy(update={"product_bulk_min_rows": 1, "product_refresh_enabled": False})
sf = SalesforceClient()
with sf.http:
    _run_mutation(sf, sys.argv[1], settings.expected_org_id, str(uuid4()), "EXECUTE", settings)
"""


def apex(code):
    """Run the normal Apex methods with the CLI admin identity used in the console."""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".apex", delete=False, encoding="utf-8") as source:
        source.write(
            f"System.assert(UserInfo.getOrganizationId().startsWith('{ORG_ID}'), 'Wrong org');\n"
            + code
        )
        path = Path(source.name)
    try:
        env = {**os.environ, "SF_DISABLE_LOG_FILE": "true", "SF_DISABLE_TELEMETRY": "true"}
        result = subprocess.run([SF, "apex", "run", "-o", ORG, "-f", str(path), "--json"],
                                env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90)
        response = json.loads(result.stdout)
        if result.returncode or response["status"]:
            raise RuntimeError(response.get("message", result.stderr[-2000:]))
        return response["result"]["logs"]
    finally:
        path.unlink(missing_ok=True)


def literal(value):
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


def start_preview(sf, scenario):
    products = rest.query(sf, "SELECT Id, ProductCode FROM Product2 WHERE ProductCode LIKE 'MIGP-TP-%' "
                               "AND (Migration_Test_Case__c != null OR ProductCode = 'MIGP-TP-14') "
                               "AND Legacy_CPQ_Product__c = null")
    codes = {r["ProductCode"] for r in products}
    if not all(f"MIGP-TP-{n:02d}" in codes for n in range(1, 17) if n != 4):
        raise RuntimeError("Seed the D1 source fixtures first")
    if scenario == "cycle":
        ids = [r["Id"] for r in products if r["ProductCode"] == "MIGP-TP-14"]
    elif scenario in ("partner", "books-only"):
        ids = [r["Id"] for r in products if r["ProductCode"] == "MIGP-TP-16"]
    else:
        ids = [r["Id"] for r in products if r["ProductCode"] not in ("MIGP-TP-14", "MIGP-TP-16")]
    clause = "Name = 'MIGTEST Partner Price Book' AND IsStandard = false" if scenario in ("partner", "books-only") else "IsStandard = true"
    books = rest.query(sf, f"SELECT Id FROM Pricebook2 WHERE {clause}")
    if len(books) != 1:
        raise RuntimeError("Expected one source price book")
    book = {"source_id": books[0]["Id"], "mode": "reuse"}
    if scenario in ("partner", "books-only"):
        book.update(mode="create", name=("MIGTEST RCA Partner Books Only" if scenario == "books-only" else
                                         "MIGTEST RCA Partner Price Book"))
    config = {
        "strategy": "create_new", "selection": "selected", "product_ids": sorted(ids),
        "structures": ["bundle", "standalone"], "product_code_prefix": "RCA-",
        "catalog": {"mode": "create", "name": "MIGTEST D1 Products"},
        "price_books": [book], "include_price_entries": scenario != "books-only",
    }
    source = literal(json.dumps(config, ensure_ascii=True))
    return batch_from_logs(apex(f"System.debug(LoggingLevel.ERROR,'D1 BATCH='+ProductMigrationController.startPreview({source}));"))


def batch_from_logs(logs):
    found = re.search(r"D1 BATCH=(a1M\w+)", logs)
    if not found or not BATCH_ID.fullmatch(found[1]):
        raise RuntimeError("The Apex entry point did not return a product batch")
    return found[1]


def get_batch(sf, batch_id):
    if not BATCH_ID.fullmatch(batch_id):
        raise ValueError("Invalid batch ID")
    return rest.query(sf, "SELECT Id, Type__c, Status__c, Dispatch_Response__c, Service_Request_Id__c, Completed_At__c "
                         f"FROM Migration_Batch__c WHERE Id = '{batch_id}'")[0]


def wait(sf, batch_id):
    deadline = time.monotonic() + 1800
    while time.monotonic() < deadline:
        row = get_batch(sf, batch_id)
        detail = row["Dispatch_Response__c"] or ""
        if detail.startswith(("RECOVERY_REQUIRED", "PRODUCT_DISPATCH_UNCONFIRMED", "PRODUCT_BATCH_BUSY", "PRODUCT_DISPATCH_FAILED")):
            raise RuntimeError(f"{batch_id}: {detail}")
        if row["Status__c"] in TERMINAL and not detail.startswith("PRODUCT_QUEUED:"):
            return row
        time.sleep(5)
    raise TimeoutError(f"Batch still running: {batch_id}")


def artifact(sf, batch_id, title):
    matches = batch_files(sf, batch_id, title)
    if not matches:
        raise RuntimeError(f"Batch {batch_id} has no {title} File")
    payload = download_file(sf, matches[-1]["Id"])
    OUTPUT.mkdir(parents=True, exist_ok=True)
    path = OUTPUT / f"{batch_id}-{title.replace(' ', '-').lower()}.json"
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return payload


def run(sf, scenario):
    pid = start_preview(sf, scenario)
    print("Preview", scenario, pid, flush=True)
    wait(sf, pid)
    plan = artifact(sf, pid, "D1 Product Preview")
    print("Preview summary", plan["summary"], flush=True)
    if scenario == "cycle":
        assert not plan["canExecute"] and any(i["code"] == "BUNDLE_CYCLE" for i in plan["issues"])
        return
    if not plan["canExecute"]:
        raise RuntimeError([issue for issue in plan["issues"] if issue["severity"] == "blocker"])
    eid = batch_from_logs(apex(f"System.debug(LoggingLevel.ERROR,'D1 BATCH='+ProductMigrationController.startExecution('{pid}'));"))
    print("Execution", scenario, eid, flush=True)
    state = wait(sf, eid)
    if state["Status__c"] != "Completed":
        print("Execution status", state["Status__c"], state["Dispatch_Response__c"], flush=True)
    report = artifact(sf, eid, "D1 Migration Report")
    print("Execution summary", report["summary"], "refresh", report["refresh"]["status"], flush=True)
    assert not report["issues"] and not report["verificationDifferences"], report["issues"]
    if scenario == "books-only":
        assert not any(r["object"] == "PricebookEntry" for r in report["records"])


def interrupt_and_resume(sf):
    """Stop one disposable worker after Bulk submission and resume via Apex."""
    active = rest.query(sf, "SELECT Id FROM Migration_Batch__c WHERE Type__c = 'Product Migration' "
                            "AND Status__c = 'In Progress'")
    if active:
        raise RuntimeError("Resume or finish the active product batch first")
    preview = start_preview(sf, "books-only")
    print("Interruption preview", preview, flush=True)
    wait(sf, preview)
    plan = artifact(sf, preview, "D1 Product Preview")
    assert plan["canExecute"], plan["issues"]
    if len([r for r in plan["records"] if r["object"] == "Product2" and r["action"] == "create"]) != 1:
        raise RuntimeError("Interruption test requires a fresh target for TP-16")
    execution = rest.create_records(sf, "Migration_Batch__c", [{
        "Type__c": "Product Migration", "Status__c": "Draft", "Preview_Batch__c": preview,
        "Requested_By__c": rest.query(sf, f"SELECT Requested_By__c FROM Migration_Batch__c WHERE Id = '{preview}'")[0]["Requested_By__c"],
    }])[0]
    print("Interruption batch", execution, flush=True)
    worker = subprocess.run([sys.executable, "-c", INTERRUPT_WORKER, execution], cwd=ROOT / "migration-service",
                            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
    interrupted = re.search(r"D1 INTERRUPTED (\w+)", worker.stdout)
    if worker.returncode != 75 or not interrupted:
        raise RuntimeError(f"Isolated execution did not interrupt as expected: {worker.stdout[-1000:]} {worker.stderr[-1000:]}")
    print("Stopped isolated worker after job submission", interrupted[1], flush=True)
    apex(f"ProductMigrationController.retryExecution('{execution}');")
    wait(sf, execution)
    result = artifact(sf, execution, "D1 Migration Report")
    assert interrupted[1] in result["bulkJobIds"], result["bulkJobIds"]
    assert result["summary"]["outcomes"] == {"Migrated": 1} and not result["issues"], result["issues"]
    assert not any(entry["object"] == "PricebookEntry" for entry in result["records"])
    targets = rest.query(sf, "SELECT Id FROM Product2 WHERE Legacy_CPQ_Product__r.ProductCode = 'MIGP-TP-16'")
    assert len(targets) == 1, targets
    print("Recovered one target and zero price entries", execution, flush=True)


def downstream(sf, start):
    quote = rest.query(sf, "SELECT Id FROM SBQQ__Quote__c WHERE SBQQ__BillingName__c = 'MIGTEST D1 TP-01 DOWNSTREAM'")
    if not quote:
        logs = apex((Path(__file__).parent / "seed_downstream_quote.apex").read_text(encoding="utf-8"))
        found = re.search(r"D1 QUOTE=(\w+)", logs)
        if not found:
            raise RuntimeError("No downstream quote ID")
        qid = found[1]
    else:
        qid = quote[0]["Id"]
    print("Downstream CPQ quote", qid, flush=True)
    if not start:
        return
    previous = rest.query(sf, f"SELECT Migration_Batch__c FROM Migration_Job__c WHERE CPQ_Quote__c = '{qid}' "
                              "ORDER BY CreatedDate DESC LIMIT 1")
    if previous:
        bid = previous[0]["Migration_Batch__c"]
    else:
        bid = batch_from_logs(apex("System.debug(LoggingLevel.ERROR,'D1 BATCH='+"
                                   f"MigrationConsoleController.startMigration(new List<Id>{{'{qid}'}}));"))
    print("Downstream quote batch", bid, flush=True)
    deadline = time.monotonic() + 600
    while time.monotonic() < deadline:
        jobs = rest.query(sf, f"SELECT Status__c,Error_Code__c,Error_Message__c,Reprice_Status__c,Reprice_Error__c,"
                             f"RCA_Quote__c FROM Migration_Job__c WHERE Migration_Batch__c = '{bid}' AND CPQ_Quote__c = '{qid}'")
        if jobs and (jobs[0]["Status__c"] == "Failed" or jobs[0]["Reprice_Status__c"] in {"Succeeded", "Failed", "Skipped"}):
            job = jobs[0]
            if job["Status__c"] != "Succeeded" or job["Reprice_Status__c"] != "Succeeded":
                raise RuntimeError(job)
            items = rest.query(sf, "SELECT Product2.Legacy_CPQ_Product__r.ProductCode, Quantity, UnitPrice, "
                                   f"TotalLineAmount FROM QuoteLineItem WHERE QuoteId = '{job['RCA_Quote__c']}'")
            assert len(items) == 1 and items[0]["Product2"]["Legacy_CPQ_Product__r"]["ProductCode"] == "MIGP-TP-01", items
            assert items[0]["Quantity"] == 2 and items[0]["TotalLineAmount"] == 250, items
            print("Verified RCA quote", job["RCA_Quote__c"], "TP-01 x2 at 250 USD, repriced", flush=True)
            return
        time.sleep(5)
    raise TimeoutError("Downstream quote or reprice still running")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    suite = sub.add_parser("run")
    suite.add_argument("scenario", choices=("cycle", "core", "partner", "books-only"))
    sub.add_parser("interrupt")
    child = sub.add_parser("downstream")
    child.add_argument("--seed-only", action="store_true")
    for action in ("retry", "rollback", "report"):
        op = sub.add_parser(action)
        op.add_argument("batch")
    args = parser.parse_args()
    sf = SalesforceClient()
    with sf.http:
        if not sf.auth.token().org_id.startswith(ORG_ID):
            raise RuntimeError("Fixtures and reports are scoped to cpq2rca")
        if args.command == "run":
            run(sf, args.scenario)
            return
        if args.command == "interrupt":
            interrupt_and_resume(sf)
            return
        if args.command == "downstream":
            downstream(sf, not args.seed_only)
            return
        state = get_batch(sf, args.batch)
        if state["Type__c"] != "Product Migration":
            raise RuntimeError("A Product Migration batch is required")
        if args.command == "rollback":
            apex(f"ProductMigrationController.rollbackExecution('{args.batch}',true);")
            wait(sf, args.batch)
            result = artifact(sf, args.batch, "D1 Rollback Report")
            print("Rollback complete", result["complete"], "items", len(result["removedOrRestored"]), flush=True)
            assert result["complete"], result
        else:
            if args.command == "retry":
                apex(f"ProductMigrationController.retryExecution('{args.batch}');")
                wait(sf, args.batch)
            result = artifact(sf, args.batch, "D1 Migration Report")
            print("Execution summary", result["summary"], "refresh", result["refresh"]["status"], flush=True)
            if args.command == "retry":
                assert not result["issues"], result["issues"]


if __name__ == "__main__":
    main()
