r"""Phase 31: wait for a contract batch and print each job plus the RCA ramp result (lines and asset periods). Read-only.
    migration-service\.venv\Scripts\python.exe scripts\phase31\watch_batch.py <batchId>"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "migration-service"))
from app.sf import rest  # noqa: E402
from app.sf.auth import SalesforceClient  # noqa: E402

sf = SalesforceClient()
b = sys.argv[1]
for _ in range(150):
    batch = rest.query(sf, f"SELECT Status__c FROM Migration_Batch__c WHERE Id = '{b}'")[0]
    if batch["Status__c"] in ("Completed", "Completed With Errors", "Dispatch Failed"):
        break
    time.sleep(6)
print("BATCH", batch["Status__c"], flush=True)
for j in rest.query(sf, "SELECT CPQ_Contract__r.ContractNumber, Status__c, Stage__c, Error_Code__c, Error_Message__c, RCA_Contract__c, "
                        f"RCA_Contract__r.ContractNumber, Order_Count__c, Asset_Count__c FROM Migration_Job__c WHERE Migration_Batch__c = '{b}' "
                        "ORDER BY CPQ_Contract__r.ContractNumber"):
    print(f"#{j['CPQ_Contract__r']['ContractNumber']} {j['Status__c']} stage={j['Stage__c']} rca=#{(j.get('RCA_Contract__r') or {}).get('ContractNumber')} "
          f"assets={j['Asset_Count__c']} {j['Error_Code__c'] or ''} {(j['Error_Message__c'] or '')[:600]}", flush=True)
    order = rest.query(sf, f"SELECT Id FROM Order WHERE Legacy_CPQ_Order__c != null AND ContractId = '{j['RCA_Contract__c']}'") if j.get("RCA_Contract__c") else []
    if not order:
        order = rest.query(sf, "SELECT Id FROM Order WHERE Migration_Job__c IN (SELECT Id FROM Migration_Job__c WHERE Migration_Batch__c = "
                               f"'{b}' AND CPQ_Contract__r.ContractNumber = '{j['CPQ_Contract__r']['ContractNumber']}')")
    for o in order:
        for i in rest.query(sf, "SELECT Product2.ProductCode, Quantity, UnitPrice, TotalLineAmount, ServiceDate, EndDate, SegmentName, "
                                f"RampIdentifier FROM OrderItem WHERE OrderId = '{o['Id']}' ORDER BY Product2.ProductCode, ServiceDate"):
            print(f"   line {i['Product2']['ProductCode']:<18} {i['SegmentName'] or '-':<7} x{i['Quantity']:g} @{i['UnitPrice']} = {i['TotalLineAmount']} "
                  f"{i['ServiceDate']}..{i['EndDate']} ramp={(i['RampIdentifier'] or '-')[:9]}", flush=True)
    if j.get("RCA_Contract__c"):
        for l in rest.query(sf, f"SELECT AssetId, Asset.Name FROM AssetContractRelationship WHERE ContractId = '{j['RCA_Contract__c']}'"):
            per = rest.query(sf, f"SELECT StartDate, EndDate, Quantity, SegmentName FROM AssetStatePeriod WHERE AssetId = '{l['AssetId']}' ORDER BY StartDate")
            print(f"   asset {l['Asset']['Name']:<18} " + " | ".join(f"{p['StartDate'][:10]}..{(p['EndDate'] or '')[:10]}={p['Quantity']:g}({p['SegmentName'] or '-'})" for p in per), flush=True)
