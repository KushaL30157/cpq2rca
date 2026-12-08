r"""Phase 26-28 READ-ONLY verification of migrated contracts: per CPQ contract, the RCA contract, order totals vs CPQ, assets,
periods, bundle relationships, contract links and the source marker. Then re-runs load() for one contract to prove the
retry path creates nothing new (idempotency by legacy keys).
    migration-service\.venv\Scripts\python.exe scripts\phase26\verify_run.py 800dN00000Wp3sfQAB 800dN00000Wp0EwQAJ ..."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "migration-service"))
from app.contracts.discover import discover  # noqa: E402
from app.contracts.load import load  # noqa: E402
from app.contracts.plan import build_plan, resolve_catalog  # noqa: E402
from app.contracts.soql import query_in  # noqa: E402
from app.sf import rest  # noqa: E402
from app.sf.auth import SalesforceClient  # noqa: E402

sf = SalesforceClient()
for cid in sys.argv[1:]:
    src = rest.query(sf, f"SELECT ContractNumber, Migrated_To_RCA_Contract__c FROM Contract WHERE Id = '{cid}'")[0]
    rca = rest.query(sf, f"SELECT Id, ContractNumber, Status, StartDate, EndDate FROM Contract WHERE Legacy_CPQ_Contract__c = '{cid}'")[0]
    order = rest.query(sf, f"SELECT Id, OrderNumber, Status, EffectiveDate, TotalAmount, ContractId FROM Order WHERE ContractId = '{rca['Id']}'")
    items = query_in(sf, "SELECT Id, Product2.ProductCode, Quantity, UnitPrice, PricingTermCount, TotalLineAmount, ServiceDate, EndDate, "
                         "Legacy_CPQ_Order_Item__c FROM OrderItem WHERE OrderId IN {ids}", [o["Id"] for o in order])
    cpq = {r["Id"]: r for r in query_in(sf, "SELECT Id, TotalPrice FROM OrderItem WHERE Id IN {ids}", [i["Legacy_CPQ_Order_Item__c"] for i in items])}
    sources = query_in(sf, "SELECT AssetAction.AssetId FROM AssetActionSource WHERE ReferenceEntityItemId IN {ids}", [i["Id"] for i in items])
    asset_ids = [s["AssetAction"]["AssetId"] for s in sources]
    links = query_in(sf, "SELECT AssetId FROM AssetContractRelationship WHERE ContractId = '" + rca["Id"] + "' AND AssetId IN {ids}", asset_ids)
    rels = query_in(sf, "SELECT Id FROM AssetRelationship WHERE RelatedAssetId IN {ids}", asset_ids)
    print(f"CPQ #{src['ContractNumber']} -> RCA #{rca['ContractNumber']} {rca['Status']} {rca['StartDate']}..{rca['EndDate']} "
          f"marker={'OK' if src['Migrated_To_RCA_Contract__c'] == rca['Id'] else 'MISSING'}")
    for o in order:
        print(f"   order #{o['OrderNumber']} {o['Status']} eff={o['EffectiveDate']} total={o['TotalAmount']}")
    for i in items:
        same = abs(i["TotalLineAmount"] - cpq[i["Legacy_CPQ_Order_Item__c"]]["TotalPrice"]) < 0.005
        print(f"   {'OK ' if same else 'DIFF'} {i['Product2']['ProductCode']:<22} x{i['Quantity']:g} @{i['UnitPrice']:g}"
              f" n={i['PricingTermCount']} rca={i['TotalLineAmount']} cpq={cpq[i['Legacy_CPQ_Order_Item__c']]['TotalPrice']} {i['ServiceDate']}..{i['EndDate']}")
    print(f"   assets={len(asset_ids)} contractLinks={len(links)} bundleRelationships={len(rels)}")

if sys.argv[1:]:
    cid = sys.argv[1]
    d = discover(sf, cid)
    plan, _ = build_plan(d, resolve_catalog(sf, d))
    before = len(rest.query(sf, "SELECT Id FROM Order WHERE Legacy_CPQ_Order__c != null"))
    result = load(sf, plan)
    after = len(rest.query(sf, "SELECT Id FROM Order WHERE Legacy_CPQ_Order__c != null"))
    print(f"RE-RUN load() for {cid}: contract {result.contract_id}, order {result.order_id}, assets {len(result.assets)}; "
          f"migrated orders before={before} after={after} -> {'IDEMPOTENT' if before == after else 'DUPLICATED'}")
