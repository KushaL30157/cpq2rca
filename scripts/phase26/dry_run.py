r"""Phase 26 READ-ONLY dry run: discovery + validation + plan for every Phase 23 fixture contract, as the integration user.
    migration-service\.venv\Scripts\python.exe scripts\phase26\dry_run.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "migration-service"))
from app.contracts.discover import discover  # noqa: E402
from app.contracts.lineage import build_events  # noqa: E402
from app.contracts.plan import build_amendment_plans, build_plan, resolve_catalog  # noqa: E402
from app.contracts.reconcile import expected_timelines  # noqa: E402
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
        blockers, plan, aplans, events = validate(d), None, [], []
        if not blockers:
            cat = resolve_catalog(sf, d)
            plan, blockers = build_plan(d, cat)
            events, lineage_blockers, ignored = build_events(d)
            blockers += lineage_blockers
            if plan and not blockers:
                aplans, blockers = build_amendment_plans(d, events, cat, plan)
        if blockers:
            verdict = "BLOCKED " + "; ".join(f"{code}: {msg[:90]}" for code, msg in blockers)
        else:
            verdict = "READY " + ", ".join(f"{ln['code']} x{ln['record']['Quantity']:g} @{ln['record']['UnitPrice']:g}"
                                           f"{'/' + str(ln['record']['PricingTermCount']) if 'PricingTermCount' in ln['record'] else ''}"
                                           for ln in plan.lines) + (f" +{len(plan.relationships)} rel" if plan.relationships else "")
    except Exception as e:  # noqa: BLE001
        verdict = f"ERROR {type(e).__name__}: {str(e)[:300]}"
    print(f"#{c['ContractNumber']} {label:<15} {verdict}", flush=True)
    for ap in aplans:
        print(f"      amendment #{ap.cpq_order['OrderNumber']} {ap.order['EffectiveDate']}: " + ", ".join(
            f"{ln['kind']} {ln['code']} {ln['record']['Quantity']:+g} @{ln['record']['UnitPrice']:g} (CPQ {ln['expectedTotal']})"
            for ln in ap.lines) + (f" +{len(ap.relationships)} rel" if ap.relationships else ""), flush=True)
    if aplans:
        for root, t in expected_timelines(d, events).items():
            print(f"      timeline {t['code']}: " + " | ".join(f"{s0}..{e or ''}={q:g}" for s0, e, q in t["periods"]), flush=True)
