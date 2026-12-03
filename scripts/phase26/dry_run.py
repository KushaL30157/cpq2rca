r"""Phase 26 READ-ONLY dry run: discovery + validation + plan for every Phase 23 fixture contract, as the integration user.
    migration-service\.venv\Scripts\python.exe scripts\phase26\dry_run.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "migration-service"))
from app.contracts.discover import discover  # noqa: E402
from app.contracts.plan import build_plan, resolve_catalog  # noqa: E402
from app.contracts.validate import validate  # noqa: E402
from app.sf import rest  # noqa: E402
from app.sf.auth import SalesforceClient  # noqa: E402

sf = SalesforceClient()
rows = rest.query(sf, "SELECT Id, ContractNumber, SBQQ__Quote__r.SBQQ__BillingName__c FROM Contract WHERE Account.Name = 'MIGTEST Phase 23' "
                      "AND SBQQ__Quote__r.SBQQ__BillingName__c LIKE 'MIGTEST P23 K%' ORDER BY ContractNumber")
for c in rows:
    label = c["SBQQ__Quote__r"]["SBQQ__BillingName__c"].replace("MIGTEST P23 ", "")
    try:
        d = discover(sf, c["Id"])
        blockers, plan = validate(d), None
        if not blockers:
            plan, blockers = build_plan(d, resolve_catalog(sf, d))
        if blockers:
            verdict = "BLOCKED " + "; ".join(f"{code}: {msg[:90]}" for code, msg in blockers)
        else:
            verdict = "READY " + ", ".join(f"{ln['code']} x{ln['record']['Quantity']:g} @{ln['record']['UnitPrice']:g}"
                                           f"{'/' + str(ln['record']['PricingTermCount']) if 'PricingTermCount' in ln['record'] else ''}"
                                           for ln in plan.lines) + (f" +{len(plan.relationships)} rel" if plan.relationships else "")
    except Exception as e:  # noqa: BLE001
        verdict = f"ERROR {type(e).__name__}: {str(e)[:300]}"
    print(f"#{c['ContractNumber']} {label:<15} {verdict}", flush=True)
