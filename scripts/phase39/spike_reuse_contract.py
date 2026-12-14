"""Phase 39b spike (docs/phases/Phase-39-Reuse-CPQ-Contract-Design.md section 8): migrate ONE CPQ contract in place (reuse the CPQ contract, no new RCA contract).

    python scripts/phase39/spike_reuse_contract.py snapshot <ContractNumber> <file.json>   read-only: contract fields, related counts
    python scripts/phase39/spike_reuse_contract.py run <ContractNumber>                     writes to cpq2rca: RCA orders on the CPQ contract
    python scripts/phase39/spike_reuse_contract.py probe <ContractNumber>                   writes: Description on the contract, ContractId on one CPQ order
    python scripts/phase39/spike_reuse_contract.py diff <before.json> <after.json>

Uses the service's own discover/validate/plan/load helpers; only the Contract step differs (no insert, the CPQ contract
is the target). No Migration_Job__c, no marker.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "migration-service"
sys.path.insert(0, str(ROOT))
import os
os.chdir(ROOT)

from app.contracts import codes, load as L                               # noqa: E402
from app.contracts.discover import discover                              # noqa: E402
from app.contracts.lineage import build_events                           # noqa: E402
from app.contracts.plan import build_amendment_plans, build_plan, resolve_catalog  # noqa: E402
from app.contracts.reconcile import expected_timelines, reconcile        # noqa: E402
from app.contracts.validate import validate                              # noqa: E402
from app.core.config import get_settings                                 # noqa: E402
from app.sf import rest                                                  # noqa: E402
from app.sf.auth import SalesforceClient                                 # noqa: E402

ACC = "MIGTEST Showcase"


def contract_by_number(sf, number):
    return rest.query(sf, f"SELECT Id, AccountId FROM Contract WHERE ContractNumber = '{number}'")[0]


def snapshot(sf, number):
    c = contract_by_number(sf, number)
    cid, acc = c["Id"], c["AccountId"]
    fields = [f["name"] for f in sf.request("GET", "sobjects/Contract/describe").json()["fields"]
              if f["type"] not in ("address", "location")]
    row = rest.query(sf, f"SELECT {', '.join(fields)} FROM Contract WHERE Id = '{cid}'")[0]
    row.pop("attributes", None)
    count = lambda soql: rest.query(sf, soql.replace("SELECT", "SELECT COUNT(Id) n", 1).replace("SELECT COUNT(Id) n Id", "SELECT COUNT(Id) n"))[0]["n"]
    counts = {
        "Opportunity(account)": count(f"SELECT Id FROM Opportunity WHERE AccountId = '{acc}'"),
        "SBQQ__Quote__c(account)": count(f"SELECT Id FROM SBQQ__Quote__c WHERE SBQQ__Account__c = '{acc}'"),
        "SBQQ__Subscription__c(contract)": count(f"SELECT Id FROM SBQQ__Subscription__c WHERE SBQQ__Contract__c = '{cid}'"),
        "SBQQ__Subscription__c(account)": count(f"SELECT Id FROM SBQQ__Subscription__c WHERE SBQQ__Account__c = '{acc}'"),
        "Asset(account)": count(f"SELECT Id FROM Asset WHERE AccountId = '{acc}'"),
        "Order(account)": count(f"SELECT Id FROM Order WHERE AccountId = '{acc}'"),
        "Order(contract)": count(f"SELECT Id FROM Order WHERE ContractId = '{cid}'"),
        "Contract(account)": count(f"SELECT Id FROM Contract WHERE AccountId = '{acc}'"),
        "OrderItem SBQQ__Contract__c(contract)": count(f"SELECT Id FROM OrderItem WHERE SBQQ__Contract__c = '{cid}'"),
        "AssetContractRelationship(contract)": count(f"SELECT Id FROM AssetContractRelationship WHERE ContractId = '{cid}'"),
        "AppUsageAssignment(contract)": count(f"SELECT Id FROM AppUsageAssignment WHERE RecordId = '{cid}'"),
    }
    cpq_orders = rest.query(sf, "SELECT Id, OrderNumber, Status, ContractId, SBQQ__Contracted__c, SystemModstamp FROM Order "
                                f"WHERE SBQQ__Quote__r.SBQQ__MasterContract__c = '{cid}' OR SBQQ__Quote__c = '{row['SBQQ__Quote__c']}'")
    for o in cpq_orders:
        o.pop("attributes", None)
    # 39d: every field of the CPQ quotes and their opportunities, to see whether Order.OpportunityId on RCA orders
    # makes CPQ or org automation change them
    quotes = full(sf, "SBQQ__Quote__c", f"SBQQ__MasterContract__c = '{cid}' OR Id = '{row['SBQQ__Quote__c']}'")
    opps = full(sf, "Opportunity", "Id IN (" + ",".join(f"'{q['SBQQ__Opportunity2__c']}'" for q in quotes
                                                     if q.get("SBQQ__Opportunity2__c")) + ")") if quotes else []
    return {"contract": row, "counts": counts, "cpqOrders": cpq_orders, "quotes": quotes, "opportunities": opps}


def full(sf, obj, where):
    fields = [f["name"] for f in sf.request("GET", f"sobjects/{obj}/describe").json()["fields"]
              if f["type"] not in ("address", "location")]
    rows = rest.query(sf, f"SELECT {', '.join(fields)} FROM {obj} WHERE {where}")
    for r in rows:
        r.pop("attributes", None)
    return rows


def run(sf, number):
    cid = contract_by_number(sf, number)["Id"]
    s = get_settings()
    d = discover(sf, cid, {})
    blockers = validate(d)
    if blockers:
        raise SystemExit(f"blocked: {blockers}")
    events, lineage_blockers, ignored = build_events(d)
    cat = resolve_catalog(sf, d)
    plan, blockers = build_plan(d, cat, None, s.contract_default_bill_to_contact_id or None)
    blockers += lineage_blockers
    amendment_plans, more = build_amendment_plans(d, events, cat, plan, None, pin_cpq_total=s.contract_pin_cpq_total)
    if blockers or more:
        raise SystemExit(f"blocked: {blockers + more}")
    print(f"plan ok: 1 order with {len(plan.lines)} line(s), {len(amendment_plans)} amendment(s), ignored {ignored}", flush=True)

    # --- the only difference from load(): the CPQ contract is the target (no insert) ---
    contract = rest.query(sf, f"SELECT Id, Status FROM Contract WHERE Id = '{cid}'")[0]
    print("step Contract: usage on the CPQ contract", flush=True)
    L._ensure_usage(sf, cid)
    if contract["Status"] != "Activated":
        print(f"step Contract: activating the CPQ contract (was {contract['Status']})", flush=True)
        L._patch(sf, "Contract", cid, {"Status": "Activated"}, codes.ACTIVATION_FAILED)
    timing = L.Timing()
    order = L._find_one(sf, "Order", "Id, Status, CalculationStatus", "Legacy_CPQ_Order__c", plan.order["Legacy_CPQ_Order__c"])
    order_id = order["Id"] if order else L._create(sf, "Order", {**plan.order, "ContractId": cid})
    if not order or order["Status"] != "Activated":
        L._ensure_usage(sf, order_id)
        action = rest.query(sf, f"SELECT Id FROM OrderAction WHERE OrderId = '{order_id}' AND Type = 'Add'")
        action_id = action[0]["Id"] if action else L._create(sf, "OrderAction", {"OrderId": order_id, "Type": "Add"})
        items = L._ensure_lines(sf, plan, order_id, action_id)
        L._ensure_relationships(sf, plan, items)
        print("step Order: pricing", flush=True)
        L._price(sf, order_id, timing)
        L._check_prices(sf, plan, items)
        print("step Order: activating", flush=True)
        L._patch(sf, "Order", order_id, {"Status": "Activated"}, codes.ACTIVATION_FAILED)
    else:
        items = L._existing_lines(sf, order_id, plan)
    assets = L._wait_for_assets(sf, plan, items, timing)
    print(f"step Assets: {len(set(assets.values()))} asset(s) for order {order_id}", flush=True)
    all_assets = dict(assets)
    for k, ap in enumerate(amendment_plans, start=1):
        print(f"step Amendment {k}/{len(amendment_plans)}", flush=True)
        done = L.load_amendment(sf, ap, cid, all_assets, s.contract_amount_tolerance_pct, pin_cpq_total=s.contract_pin_cpq_total)
        all_assets.update(done.new_assets)
        print(f"  order {done.order_id} variances {done.variances}", flush=True)
    problems = reconcile(sf, expected_timelines(d, events), all_assets)
    print("reconcile:", problems or "OK", flush=True)


def probe(sf, number):
    """Q4 (part) and Q5: an update on the activated CPQ contract; ContractId on one activated CPQ order."""
    snap = snapshot(sf, number)
    cid = snap["contract"]["Id"]
    try:
        L._patch(sf, "Contract", cid, {"Description": "Phase 39b spike: migrated in place (reuse)"}, codes.SF_WRITE_REJECTED)
        print("Q4 update of the activated CPQ contract: accepted", flush=True)
    except Exception as e:  # noqa: BLE001
        print("Q4 update of the activated CPQ contract: REFUSED", e, flush=True)
    original = next(o for o in snap["cpqOrders"] if o["SBQQ__Contracted__c"])
    try:
        L._patch(sf, "Order", original["Id"], {"ContractId": cid}, codes.SF_WRITE_REJECTED)
        print(f"Q5 ContractId on activated CPQ order {original['OrderNumber']}: accepted", flush=True)
    except Exception as e:  # noqa: BLE001
        print(f"Q5 ContractId on activated CPQ order {original['OrderNumber']}: REFUSED", e, flush=True)


def diff(a, b):
    A, B = json.loads(Path(a).read_text()), json.loads(Path(b).read_text())
    skip = {"LastModifiedDate", "SystemModstamp", "LastViewedDate", "LastReferencedDate"}
    print("contract fields changed:")
    for k in sorted(set(A["contract"]) | set(B["contract"])):
        if k not in skip and A["contract"].get(k) != B["contract"].get(k):
            print(f"  {k}: {A['contract'].get(k)!r} -> {B['contract'].get(k)!r}")
    print("contract LastModified:", A["contract"].get("LastModifiedDate"), "->", B["contract"].get("LastModifiedDate"))
    print("counts:")
    for k in A["counts"]:
        flag = "" if A["counts"][k] == B["counts"][k] else "   <-- changed"
        print(f"  {k}: {A['counts'][k]} -> {B['counts'][k]}{flag}")
    print("CPQ orders:")
    bo = {o["Id"]: o for o in B["cpqOrders"]}
    for o in A["cpqOrders"]:
        n = bo.get(o["Id"], {})
        ch = {k: (o[k], n.get(k)) for k in o if o[k] != n.get(k)}
        print(f"  {o['OrderNumber']}: {ch or 'unchanged'}")
    for key in ("quotes", "opportunities"):
        if key not in A:
            continue
        print(f"{key}:")
        bn = {r["Id"]: r for r in B.get(key, [])}
        for r in A[key]:
            n = bn.get(r["Id"], {})
            ch = {k: (r[k], n.get(k)) for k in r if k not in skip and r[k] != n.get(k)}
            print(f"  {r.get('Name')}: {ch or 'unchanged'}")


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "diff":
        diff(sys.argv[2], sys.argv[3])
    else:
        sf = SalesforceClient()
        if cmd == "snapshot":
            Path(sys.argv[3]).write_text(json.dumps(snapshot(sf, sys.argv[2]), indent=1, default=str))
            print("written", sys.argv[3])
        elif cmd == "run":
            run(sf, sys.argv[2])
        elif cmd == "probe":
            probe(sf, sys.argv[2])
