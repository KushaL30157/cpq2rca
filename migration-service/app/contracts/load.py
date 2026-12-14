"""Write a ContractPlan into RCA with the Phase 24 recipe (D-128/D-129/D-131). Every step is idempotent: records are found
again by their unique legacy keys (Legacy_CPQ_Contract__c / Legacy_CPQ_Order__c / Legacy_CPQ_Order_Item__c), so a retry
continues where the last attempt stopped and never duplicates. Nothing is deleted.

  1 target Contract (Draft) + RLM usage  ->  2 activate Contract  ->  3 Draft Order + usage + OrderAction(Add)
  4 lines + bundle relationships  ->  5 Force pricing once; every line must equal CPQ  ->  6 activate Order
  7 wait for the org flow to assetize; correlate one asset per line  ->  8 marker on the source CPQ contract

Phase 39 (D-158), CONTRACT_REUSE_SOURCE: step 1 creates nothing; the CPQ contract itself gets the RLM usage, is activated
if it isn't yet, and carries the RCA orders; the marker is RCA_Managed__c. Proven live in the 39b spike (TC-02).
"""
import logging
import time
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Callable

from app.contracts import codes
from app.contracts.plan import AmendmentPlan, ContractPlan
from app.contracts.soql import lit, query_in
from app.sf import rest
from app.sf.auth import SalesforceClient

log = logging.getLogger("migration.contracts")
USAGE = "RevenueLifecycleManagement"
PLACE_PATH = "connect/rev/sales-transaction/actions/place"
PRICED = {"CompletedWithTax", "CompletedWithPricing"}
PRICING_FAILED = {"PriceCalculationFailed", "TaxCalculationFailed", "SaveFailedOrIncomplete", "PstBaseStepFailed"}


class LoadError(RuntimeError):
    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


@dataclass
class LoadResult:
    contract_id: str
    order_id: str
    assets: dict[str, str] = field(default_factory=dict)      # CPQ line Id -> RCA asset Id
    reused: bool = False                                       # Phase 39: the CPQ contract itself is the RCA contract


@dataclass
class Timing:
    pricing_s: float = 120
    assets_s: float = 180
    poll_s: float = 3


def contract_target(sf: SalesforceClient, source_contract: str, reuse_setting: bool) -> tuple[dict | None, bool]:
    """Phase 39 (D-158): which contract the RCA orders go on, and whether it is the CPQ contract itself.
    A retry continues in the mode of its first attempt, whatever the switch says now:
      a separate RCA contract keyed by Legacy_CPQ_Contract__c exists   -> that contract (new-contract mode, D-112)
      the CPQ contract is RCA_Managed__c, or already has RCA orders    -> the CPQ contract (reuse mode)
      otherwise                                                        -> the switch decides
    Returns (existing contract row {Id, Status} or None when a new one is to be created, reused)."""
    separate = _find_one(sf, "Contract", "Id, Status", "Legacy_CPQ_Contract__c", source_contract)
    if separate:
        return separate, False
    source = rest.query(sf, f"SELECT Id, Status, RCA_Managed__c FROM Contract WHERE Id = '{lit(source_contract)}'")[0]
    started_in_place = source.get("RCA_Managed__c") or rest.query(
        sf, f"SELECT Id FROM Order WHERE ContractId = '{lit(source_contract)}' AND Legacy_CPQ_Order__c != null LIMIT 1")
    if started_in_place or reuse_setting:
        return source, True
    return None, False


def load(sf: SalesforceClient, plan: ContractPlan, stage: Callable[[str], None] = lambda s: None,
         timing: Timing = Timing(), mark_source: bool = True, reuse: bool = False) -> LoadResult:
    """reuse (Phase 39): the CONTRACT_REUSE_SOURCE switch; contract_target decides for a retry."""
    source_contract = plan.contract["Legacy_CPQ_Contract__c"]
    stage("Contract")
    contract, reused = contract_target(sf, source_contract, reuse)
    # reuse: no Contract insert; the CPQ contract gets the RCA usage and is activated in place if needed (spike Q3, Q6)
    contract_id = contract["Id"] if contract else _create(sf, "Contract", plan.contract)
    _ensure_usage(sf, contract_id)
    if not contract or contract["Status"] != "Activated":
        _patch(sf, "Contract", contract_id, {"Status": "Activated"}, codes.ACTIVATION_FAILED)

    stage("Order")
    order = _find_one(sf, "Order", "Id, Status, CalculationStatus", "Legacy_CPQ_Order__c", plan.order["Legacy_CPQ_Order__c"])
    order_id = order["Id"] if order else _create(sf, "Order", {**plan.order, "ContractId": contract_id})
    if not order or order["Status"] != "Activated":
        if order:   # resume: the plan may carry a header value an earlier attempt lacked (e.g. the default bill-to, D-138)
            _patch(sf, "Order", order_id, {"BillToContactId": plan.order.get("BillToContactId")}, codes.SF_WRITE_REJECTED)
        _ensure_usage(sf, order_id)
        action = rest.query(sf, f"SELECT Id FROM OrderAction WHERE OrderId = '{lit(order_id)}' AND Type = 'Add'")
        action_id = action[0]["Id"] if action else _create(sf, "OrderAction", {"OrderId": order_id, "Type": "Add"})
        items = _ensure_lines(sf, plan, order_id, action_id)
        _ensure_relationships(sf, plan, items)
        stage("Pricing")
        _price(sf, order_id, timing)
        _check_prices(sf, plan, items)
        stage("Activation")
        _patch(sf, "Order", order_id, {"Status": "Activated"}, codes.ACTIVATION_FAILED)
    else:
        items = _existing_lines(sf, order_id, plan)

    stage("Assets")
    assets = _wait_for_assets(sf, plan, items, timing)
    if mark_source:
        mark(sf, source_contract, contract_id, stage)
    return LoadResult(contract_id, order_id, assets, reused)


def mark(sf: SalesforceClient, source_contract: str, contract_id: str, stage: Callable[[str], None] = lambda s: None) -> None:
    """Last step, once everything matches. A separate RCA contract: Migrated_To_RCA_Contract__c on the CPQ contract (D-117).
    Migrated in place (contract_id is the CPQ contract): RCA_Managed__c, which also moves it to the RCA record type (D-160)."""
    stage("Marker")
    if contract_id == source_contract:
        _patch(sf, "Contract", source_contract, {"RCA_Managed__c": True}, codes.SF_WRITE_REJECTED)
    else:
        _patch(sf, "Contract", source_contract, {"Migrated_To_RCA_Contract__c": contract_id}, codes.SF_WRITE_REJECTED)


# ---------- Phase 30: amendment / cancellation / net-new replay ----------

ACTION_TYPE = {"amend": "Amend", "cancel": "Cancel", "nochange": "No Change", "add": "Add"}
PIN_FIELDS = ("CPQ_Net_Total__c", "CPQ_Net_Total_Per_Unit__c")      # Phase 33 / D-148 (plan.pin_fields)


@dataclass
class AmendmentResult:
    order_id: str
    new_assets: dict[str, str] = field(default_factory=dict)     # CPQ line Id of an added product -> new RCA asset
    variances: list[dict] = field(default_factory=list)          # [{code, cpq, rca, diff}] lines whose RCA amount differs


def load_amendment(sf: SalesforceClient, plan: AmendmentPlan, contract_id: str, assets: dict[str, str],
                   tolerance_pct: float, timing: Timing = Timing(), pin_cpq_total: bool = False) -> AmendmentResult:
    """One CPQ amendment order -> one backdated RCA change order (Phase 30a gates G1-G5), resumable by legacy keys.
    assets: entitlement root CPQ line -> RCA asset (from the initial sale and earlier amendments).
    pin_cpq_total (Phase 33): the plan lines carry CPQ_Net_Total__c, so every line must equal CPQ to the cent."""
    key = plan.order["Legacy_CPQ_Order__c"]
    order = _find_one(sf, "Order", "Id, Status", "Legacy_CPQ_Order__c", key)
    order_id = order["Id"] if order else _create(sf, "Order", {**plan.order, "ContractId": contract_id})
    if not order or order["Status"] != "Activated":
        _ensure_usage(sf, order_id)
        items = _ensure_change_lines(sf, plan, order_id, assets)
        _ensure_relationships(sf, plan, items)                    # same shape as the initial sale (parent -> child)
        patched = _ensure_pinned_totals(sf, plan, items) if pin_cpq_total else False
        _price(sf, order_id, timing, force=patched)
        variances = _check_tolerance(sf, plan, items, tolerance_pct, exact=pin_cpq_total)
        _patch(sf, "Order", order_id, {"Status": "Activated"}, codes.ACTIVATION_FAILED)
    else:
        items = _change_lines(sf, order_id)
        variances = _check_tolerance(sf, plan, items, None)
    new_assets = _wait_for_changes(sf, plan, items, assets, timing)
    return AmendmentResult(order_id, new_assets, variances)


def _change_lines(sf: SalesforceClient, order_id: str) -> dict[str, str]:
    """Plan source key -> order line Id. Legacy-keyed lines map by key; 'No Change' bundle parents by their source asset."""
    rows = rest.query(sf, "SELECT Id, Legacy_CPQ_Order_Item__c, OrderAction.Type, OrderAction.SourceAssetId FROM OrderItem "
                          f"WHERE OrderId = '{lit(order_id)}'")
    out = {}
    for r in rows:
        if r.get("Legacy_CPQ_Order_Item__c"):
            out[r["Legacy_CPQ_Order_Item__c"]] = r["Id"]
        elif (r.get("OrderAction") or {}).get("Type") == "No Change":
            out[f"asset:{r['OrderAction']['SourceAssetId']}"] = r["Id"]
    return out


def _ensure_change_lines(sf: SalesforceClient, plan: AmendmentPlan, order_id: str, assets: dict[str, str]) -> dict[str, str]:
    existing = _change_lines(sf, order_id)
    actions = rest.query(sf, f"SELECT Id, Type, SourceAssetId FROM OrderAction WHERE OrderId = '{lit(order_id)}'")
    by_asset = {(a["Type"], a.get("SourceAssetId")): a["Id"] for a in actions}
    items: dict[str, str] = {}
    to_create, sources = [], []
    for ln in plan.lines:
        asset = None if ln["kind"] == "add" else assets.get(ln["root"])
        if ln["kind"] != "add" and not asset:
            raise LoadError(codes.LINEAGE_CONFLICT, f"{ln['code']}: no migrated RCA asset for entitlement {ln['root']}")
        found = existing.get(f"asset:{asset}" if ln["kind"] == "nochange" else ln["source"])
        if found:
            items[ln["source"]] = found
            continue
        action_type = ACTION_TYPE[ln["kind"]]
        action = by_asset.get((action_type, asset))
        if not action:
            body = {"OrderId": order_id, "Type": action_type}
            if asset:
                body["SourceAssetId"] = asset
            action = by_asset[(action_type, asset)] = _create(sf, "OrderAction", body)
        record = {**ln["record"], "OrderId": order_id, "OrderActionId": action}
        if ln["kind"] == "nochange":
            record.pop("Legacy_CPQ_Order_Item__c", None)
        to_create.append(record)
        sources.append(ln["source"])
    for start in range(0, len(to_create), rest.BATCH):
        ids = _create_many(sf, "OrderItem", to_create[start:start + rest.BATCH])
        items.update(dict(zip(sources[start:start + rest.BATCH], ids)))
    return items


def _ensure_pinned_totals(sf: SalesforceClient, plan: AmendmentPlan, items: dict[str, str]) -> bool:
    """Phase 33: lines created by this run already carry CPQ_Net_Total__c. A Draft order left by an earlier attempt may
    not: patch any line whose value differs. True = something was patched, so the order must be priced again."""
    wanted = {items[ln["source"]]: {f: ln["record"][f] for f in PIN_FIELDS if f in ln["record"]}
              for ln in plan.lines if any(f in ln["record"] for f in PIN_FIELDS)}
    if not wanted:
        return False
    rows = query_in(sf, f"SELECT Id, {', '.join(PIN_FIELDS)} FROM OrderItem WHERE Id IN {{ids}}", wanted.keys())
    patched = False
    for r in rows:
        stale = {f: v for f, v in wanted[r["Id"]].items()
                 if r.get(f) is None or abs(Decimal(str(r[f])) - Decimal(str(v))) > Decimal("1E-9")}
        if stale:
            _patch(sf, "OrderItem", r["Id"], stale, codes.SF_WRITE_REJECTED)
            patched = True
    return patched


def _check_tolerance(sf: SalesforceClient, plan: AmendmentPlan, items: dict[str, str], tolerance_pct: float | None,
                     exact: bool = False) -> list[dict]:
    """D-135: RCA prorates by day, CPQ by month. Record every difference; block (order stays Draft) beyond the tolerance.
    exact (Phase 33, CPQ total pinned): the tolerance is one cent. tolerance_pct None = only record (already activated)."""
    rows = {r["Id"]: r for r in query_in(sf, "SELECT Id, TotalLineAmount FROM OrderItem WHERE Id IN {ids}", items.values())}
    variances, too_far = [], []
    for ln in plan.lines:
        if ln["expectedTotal"] is None:
            continue
        rca = Decimal(str(rows[items[ln["source"]]].get("TotalLineAmount") or 0)).quantize(Decimal("0.01"))
        cpq = ln["expectedTotal"].quantize(Decimal("0.01"))
        diff = rca - cpq
        if diff:
            variances.append({"code": ln["code"], "kind": ln["kind"], "cpq": str(cpq), "rca": str(rca), "diff": str(diff)})
        if tolerance_pct is None:
            continue
        allowed = Decimal("0.01") if exact else max(abs(cpq) * Decimal(str(tolerance_pct)) / 100, Decimal("0.01"))
        if abs(diff) > allowed:
            too_far.append(f"{ln['code']} ({ln['kind']}): CPQ {cpq} vs RCA {rca}")
    if too_far:
        rule = "the CPQ total is pinned, so it must match to the cent" if exact else f"beyond {tolerance_pct}% tolerance"
        raise LoadError(codes.PRICE_MISMATCH, "; ".join(too_far) + f" ({rule}; order left in Draft)")
    return variances


def _wait_for_changes(sf: SalesforceClient, plan: AmendmentPlan, items: dict[str, str], assets: dict[str, str],
                      timing: Timing) -> dict[str, str]:
    """Waits until every amend / cancel / add line has its asset action. Cancellations reference the line's
    OrderItemDetail, not the line (Phase 30a G3)."""
    watched = {ln["source"]: items[ln["source"]] for ln in plan.lines if ln["kind"] != "nochange"}
    deadline = time.monotonic() + timing.assets_s
    while True:
        details = query_in(sf, "SELECT Id, OrderItemId FROM OrderItemDetail WHERE OrderItemId IN {ids}", watched.values())
        refs = {d["Id"]: d["OrderItemId"] for d in details}
        sources = query_in(sf, "SELECT ReferenceEntityItemId, AssetAction.AssetId, AssetAction.Type FROM AssetActionSource "
                               "WHERE ReferenceEntityItemId IN {ids}", list(watched.values()) + list(refs))
        seen: dict[str, set[str]] = {}
        for s in sources:
            item = refs.get(s["ReferenceEntityItemId"], s["ReferenceEntityItemId"])
            seen.setdefault(item, set()).add((s.get("AssetAction") or {}).get("AssetId"))
        if all(item in seen for item in watched.values()):
            break
        if time.monotonic() > deadline:
            raise LoadError(codes.ASSETIZATION_TIMEOUT, f"{len(seen)} of {len(watched)} change lines assetized after "
                            f"{timing.assets_s:.0f} s; the order is activated - retry to resume")
        time.sleep(timing.poll_s)
    new_assets = {}
    for ln in plan.lines:
        if ln["kind"] == "nochange":
            continue
        found = seen[items[ln["source"]]]
        if ln["kind"] == "add":
            if len(found) != 1:
                raise LoadError(codes.ASSET_CORRELATION_AMBIGUOUS, f"{ln['code']}: {len(found)} generated assets")
            new_assets[ln["root"]] = next(iter(found))
        elif assets.get(ln["root"]) not in found:
            raise LoadError(codes.ASSET_CORRELATION_AMBIGUOUS, f"{ln['code']}: the change landed on {found}, not on {assets.get(ln['root'])}")
    return new_assets


# ---------- steps ----------

def _ensure_usage(sf: SalesforceClient, record_id: str) -> None:
    if not rest.query(sf, f"SELECT Id FROM AppUsageAssignment WHERE RecordId = '{lit(record_id)}' AND AppUsageType = '{USAGE}'"):
        _create(sf, "AppUsageAssignment", {"RecordId": record_id, "AppUsageType": USAGE})


def _existing_lines(sf: SalesforceClient, order_id: str, plan: ContractPlan | None = None) -> dict[str, str]:
    """Plan source -> order line Id. Lines are found by their legacy key, or (ramp copies beyond year 1, Phase 31) by
    "ramp:<RampIdentifier>:<SegmentName>"."""
    rows = rest.query(sf, "SELECT Id, Legacy_CPQ_Order_Item__c, RampIdentifier, SegmentName FROM OrderItem "
                          f"WHERE OrderId = '{lit(order_id)}'")
    found = {}
    for r in rows:
        if r.get("Legacy_CPQ_Order_Item__c"):
            found[r["Legacy_CPQ_Order_Item__c"]] = r["Id"]
        if r.get("RampIdentifier"):
            found[f"ramp:{r['RampIdentifier']}:{r.get('SegmentName')}"] = r["Id"]
    if plan is None:
        return found
    return {ln["source"]: found[ln.get("key") or ln["source"]] for ln in plan.lines if (ln.get("key") or ln["source"]) in found}


def _ensure_lines(sf: SalesforceClient, plan: ContractPlan, order_id: str, action_id: str) -> dict[str, str]:
    items = _existing_lines(sf, order_id, plan)
    missing = [ln for ln in plan.lines if ln["source"] not in items]
    for start in range(0, len(missing), rest.BATCH):
        chunk = missing[start:start + rest.BATCH]
        ids = _create_many(sf, "OrderItem", [{**ln["record"], "OrderId": order_id, "OrderActionId": action_id} for ln in chunk])
        items.update({ln["source"]: i for ln, i in zip(chunk, ids)})
    return items


def _ensure_relationships(sf: SalesforceClient, plan: ContractPlan, items: dict[str, str]) -> None:
    if not plan.relationships:
        return
    existing = query_in(sf, "SELECT AssociatedOrderItemId FROM OrderItemRelationship WHERE AssociatedOrderItemId IN {ids}", items.values())
    done = {r["AssociatedOrderItemId"] for r in existing}
    rows = [{**r["record"], "MainOrderItemId": items[r["parent"]], "AssociatedOrderItemId": items[r["child"]],
             "RootOrderItemId": items[r["root"]]} for r in plan.relationships if items[r["child"]] not in done]
    if rows:
        _create_many(sf, "OrderItemRelationship", rows)


def _price(sf: SalesforceClient, order_id: str, timing: Timing, force: bool = False) -> None:
    """Place Sales Transaction once, pricingPref=Force, header-only Order PATCH (D-128). Activation needs the
    system-managed CalculationStatus; Force keeps the written CPQ prices. force = price again even if already priced
    (a pricing input was patched after an earlier attempt priced the order)."""
    status = rest.query(sf, f"SELECT CalculationStatus FROM Order WHERE Id = '{lit(order_id)}'")[0]["CalculationStatus"]
    if force or status not in PRICED:
        body = {"pricingPref": "Force", "catalogRatesPref": "Skip",
                "configurationPref": {"configurationMethod": "Skip", "configurationOptions": {
                    "validateProductCatalog": False, "validateAmendRenewCancel": False,
                    "executeConfigurationRules": False, "addDefaultConfiguration": False}},
                "graph": {"graphId": "contractMigration", "records": [
                    {"referenceId": "refOrder", "record": {"attributes": {"type": "Order", "method": "PATCH", "id": order_id}}}]}}
        r = sf.request("POST", PLACE_PATH, json=body)
        result = r.json() if r.content else {}
        if r.status_code >= 300 or not (isinstance(result, dict) and result.get("isSuccess")):
            raise LoadError(codes.PRICING_FAILED, f"Place Sales Transaction HTTP {r.status_code}: {str(result)[:500]}")
    deadline = time.monotonic() + timing.pricing_s
    while True:
        status = rest.query(sf, f"SELECT CalculationStatus FROM Order WHERE Id = '{lit(order_id)}'")[0]["CalculationStatus"]
        if status in PRICED:
            return
        if status in PRICING_FAILED:
            raise LoadError(codes.PRICING_FAILED, f"Order pricing ended with {status}")
        if time.monotonic() > deadline:
            raise LoadError(codes.PRICING_FAILED, f"Order pricing still {status} after {timing.pricing_s:.0f} s")
        time.sleep(timing.poll_s)


def _check_prices(sf: SalesforceClient, plan: ContractPlan, items: dict[str, str]) -> None:
    rows = {r["Id"]: r for r in query_in(sf, "SELECT Id, TotalLineAmount, Quantity FROM OrderItem WHERE Id IN {ids}", items.values())}
    diffs = []
    for ln in plan.lines:
        got = rows[items[ln["source"]]].get("TotalLineAmount")
        if got is None or Decimal(str(got)).quantize(Decimal("0.01")) != ln["expectedTotal"].quantize(Decimal("0.01")):
            diffs.append(f"{ln['code']}: CPQ {ln['expectedTotal']} vs RCA {got}")
    if diffs:
        raise LoadError(codes.PRICE_MISMATCH, "; ".join(diffs) + " (order left in Draft)")


def _wait_for_assets(sf: SalesforceClient, plan: ContractPlan, items: dict[str, str], timing: Timing) -> dict[str, str]:
    deadline = time.monotonic() + timing.assets_s
    while True:
        sources = query_in(sf, "SELECT ReferenceEntityItemId, AssetAction.AssetId FROM AssetActionSource "
                               "WHERE ReferenceEntityItemId IN {ids}", items.values())
        by_item: dict[str, set[str]] = {}
        for s in sources:
            by_item.setdefault(s["ReferenceEntityItemId"], set()).add((s.get("AssetAction") or {}).get("AssetId"))
        if len(by_item) == len(items):
            break
        if time.monotonic() > deadline:
            raise LoadError(codes.ASSETIZATION_TIMEOUT, f"{len(by_item)} of {len(items)} lines assetized after "
                            f"{timing.assets_s:.0f} s; the order is activated - retry to resume")
        time.sleep(timing.poll_s)
    assets = {}
    for ln in plan.lines:
        found = by_item.get(items[ln["source"]], set())
        if len(found) != 1:
            raise LoadError(codes.ASSET_CORRELATION_AMBIGUOUS, f"{ln['code']}: {len(found)} generated assets")
        assets[ln["source"]] = next(iter(found))
    return assets


# ---------- REST helpers ----------

def _find_one(sf: SalesforceClient, obj: str, fields: str, key_field: str, key: str) -> dict | None:
    rows = rest.query(sf, f"SELECT {fields} FROM {obj} WHERE {key_field} = '{lit(key)}'")
    return rows[0] if rows else None


def _create(sf: SalesforceClient, obj: str, record: dict) -> str:
    return _create_many(sf, obj, [record])[0]


def _create_many(sf: SalesforceClient, obj: str, records: list[dict]) -> list[str]:
    payload = [{"attributes": {"type": obj}, **{k: v for k, v in r.items() if v is not None}} for r in records]
    r = sf.request("POST", "composite/sobjects", json={"allOrNone": True, "records": payload})
    body = r.json() if r.content else []
    if r.status_code >= 300 or not isinstance(body, list) or any(not row.get("success") for row in body):
        raise LoadError(codes.SF_WRITE_REJECTED, f"{obj} create failed: {_errors(body)}")
    log.info("created %d %s", len(body), obj)
    return [row["id"] for row in body]


def _patch(sf: SalesforceClient, obj: str, record_id: str, fields: dict, code: str) -> None:
    r = sf.request("PATCH", f"sobjects/{obj}/{record_id}", json=fields)
    if r.status_code >= 300:
        raise LoadError(code, f"{obj} {record_id} update {fields} failed: {_errors(r.json() if r.content else r.text)}")


def _errors(body) -> str:
    out = []
    rows = body if isinstance(body, list) else [body]
    for row in rows:
        if isinstance(row, dict):
            for e in row.get("errors", []) or ([row] if row.get("message") else []):
                out.append(f"{e.get('statusCode') or e.get('errorCode')}: {e.get('message')}")
    return "; ".join(out)[:1500] or str(body)[:1500]
