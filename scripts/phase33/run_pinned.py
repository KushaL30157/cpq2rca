r"""Phase 33: migrate CPQ contracts with the CPQ net total pinned, in-process (no service or tunnel needed).

    migration-service\.venv\Scripts\python.exe scripts\phase33\run_pinned.py <cpqContractId> ...

Like the Contracts tab: the admin sf CLI login creates one Migration_Batch__c ("Contract Migration") and one queued
Migration_Job__c per contract (the integration user can't create them); then the same worker the service runs
(run_contract_batch) migrates them as the integration user, with CONTRACT_PIN_CPQ_TOTAL=true for this run only.
Prints each job's status and, per RCA order line, TotalLineAmount next to CPQ_Net_Total__c.
"""
import json
import os
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "migration-service"))
os.chdir(ROOT / "migration-service")                     # the service reads .env from here
os.environ["CONTRACT_PIN_CPQ_TOTAL"] = "true"

from app.api.schemas import ContractJobIn, ContractMigrationRequest  # noqa: E402
from app.contracts.soql import query_in  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.sf import rest  # noqa: E402
from app.sf.auth import SalesforceClient  # noqa: E402
from app.workers.contract_tasks import run_contract_batch  # noqa: E402

SF = shutil.which("sf") or shutil.which("sf.cmd")


def admin_create(sobject: str, values: str) -> str:
    out = subprocess.run([SF, "data", "create", "record", "--sobject", sobject, "--values", values, "--target-org", "cpq2rca",
                          "--json"], capture_output=True, text=True, encoding="utf-8").stdout
    r = json.loads(out)
    if r.get("status") != 0:
        raise SystemExit(f"create {sobject} failed: {r.get('message')}")
    return r["result"]["id"]


def main():
    contracts = sys.argv[1:]
    assert get_settings().contract_pin_cpq_total, "switch not on"
    batch = admin_create("Migration_Batch__c", "Type__c='Contract Migration' Status__c='Submitted'")
    jobs = [ContractJobIn(jobId=admin_create("Migration_Job__c", f"Migration_Batch__c={batch} Source_Type__c=Contract "
                                             f"CPQ_Contract__c={c} Idempotency_Key__c={c} Status__c=Queued Attempt__c=1"),
                          cpqContractId=c) for c in contracts]
    print("batch", batch, flush=True)
    run_contract_batch(ContractMigrationRequest(batchId=batch, orgId=get_settings().expected_org_id, jobs=jobs), str(uuid.uuid4()))
    sf = SalesforceClient()
    for j in jobs:
        r = rest.query(sf, "SELECT Status__c, Stage__c, Error_Code__c, Error_Message__c, RCA_Contract__c, Amount_Variance__c, "
                           f"Order_Count__c FROM Migration_Job__c WHERE Id = '{j.jobId}'")[0]
        print(f"\nCPQ {j.cpqContractId} job {j.jobId}: {r['Status__c']} / {r['Stage__c']} variance={r['Amount_Variance__c']} "
              f"{r['Error_Code__c'] or ''} {(r['Error_Message__c'] or '')[:400]}")
        if not r["RCA_Contract__c"]:
            continue
        orders = rest.query(sf, "SELECT Id, OrderNumber, Status, EffectiveDate, TotalAmount FROM Order "
                                f"WHERE ContractId = '{r['RCA_Contract__c']}' ORDER BY EffectiveDate, OrderNumber")
        items = query_in(sf, "SELECT OrderId, Product2.ProductCode, OrderAction.Type, Quantity, TotalLineAmount, CPQ_Net_Total__c, "
                             "Legacy_CPQ_Order_Item__c FROM OrderItem WHERE OrderId IN {ids}", [o["Id"] for o in orders])
        cpq = {x["Id"]: x["TotalPrice"] for x in query_in(sf, "SELECT Id, TotalPrice FROM OrderItem WHERE Id IN {ids}",
                                                           [i["Legacy_CPQ_Order_Item__c"] for i in items if i["Legacy_CPQ_Order_Item__c"]])}
        for o in orders:
            print(f"  RCA #{o['OrderNumber']} {o['Status']} {o['EffectiveDate']} total={o['TotalAmount']}")
            for i in (i for i in items if i["OrderId"] == o["Id"]):
                c = cpq.get(i["Legacy_CPQ_Order_Item__c"])
                ok = "" if c is None else ("  = CPQ" if abs(float(i["TotalLineAmount"] or 0) - float(c)) <= 0.01 else f"  CPQ {c}  DIFF")
                print(f"     {i['Product2']['ProductCode']:<16} {(i.get('OrderAction') or {}).get('Type') or '':<7} "
                      f"qty={i['Quantity']:g} total={i['TotalLineAmount']} pin={i['CPQ_Net_Total__c']}{ok}")


if __name__ == "__main__":
    main()
