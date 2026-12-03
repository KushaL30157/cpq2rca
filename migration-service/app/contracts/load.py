"""Write a ContractPlan into RCA with the Phase 24 recipe (D-128/D-129/D-131). Every step is idempotent: records are found
again by their unique legacy keys (Legacy_CPQ_Contract__c / Legacy_CPQ_Order__c / Legacy_CPQ_Order_Item__c), so a retry
continues where the last attempt stopped and never duplicates. Nothing is deleted.

  1 target Contract (Draft) + RLM usage  ->  2 activate Contract  ->  3 Draft Order + usage + OrderAction(Add)
  4 lines + bundle relationships  ->  5 Force pricing once; every line must equal CPQ  ->  6 activate Order
  7 wait for the org flow to assetize; correlate one asset per line  ->  8 marker on the source CPQ contract
"""
import logging
import time
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Callable

from app.contracts import codes
from app.contracts.plan import ContractPlan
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


@dataclass
class Timing:
    pricing_s: float = 120
    assets_s: float = 180
    poll_s: float = 3


def load(sf: SalesforceClient, plan: ContractPlan, stage: Callable[[str], None] = lambda s: None,
         timing: Timing = Timing()) -> LoadResult:
    source_contract = plan.contract["Legacy_CPQ_Contract__c"]
    stage("Contract")
    contract = _find_one(sf, "Contract", "Id, Status", "Legacy_CPQ_Contract__c", source_contract)
    contract_id = contract["Id"] if contract else _create(sf, "Contract", plan.contract)
    _ensure_usage(sf, contract_id)
    if not contract or contract["Status"] != "Activated":
        _patch(sf, "Contract", contract_id, {"Status": "Activated"}, codes.ACTIVATION_FAILED)

    stage("Order")
    order = _find_one(sf, "Order", "Id, Status, CalculationStatus", "Legacy_CPQ_Order__c", plan.order["Legacy_CPQ_Order__c"])
    order_id = order["Id"] if order else _create(sf, "Order", {**plan.order, "ContractId": contract_id})
    if not order or order["Status"] != "Activated":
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
        items = _existing_lines(sf, order_id)

    stage("Assets")
    assets = _wait_for_assets(sf, plan, items, timing)
    stage("Marker")
    _patch(sf, "Contract", source_contract, {"Migrated_To_RCA_Contract__c": contract_id}, codes.SF_WRITE_REJECTED)
    return LoadResult(contract_id, order_id, assets)


# ---------- steps ----------

def _ensure_usage(sf: SalesforceClient, record_id: str) -> None:
    if not rest.query(sf, f"SELECT Id FROM AppUsageAssignment WHERE RecordId = '{lit(record_id)}' AND AppUsageType = '{USAGE}'"):
        _create(sf, "AppUsageAssignment", {"RecordId": record_id, "AppUsageType": USAGE})


def _existing_lines(sf: SalesforceClient, order_id: str) -> dict[str, str]:
    rows = rest.query(sf, f"SELECT Id, Legacy_CPQ_Order_Item__c FROM OrderItem WHERE OrderId = '{lit(order_id)}'")
    return {r["Legacy_CPQ_Order_Item__c"]: r["Id"] for r in rows if r.get("Legacy_CPQ_Order_Item__c")}


def _ensure_lines(sf: SalesforceClient, plan: ContractPlan, order_id: str, action_id: str) -> dict[str, str]:
    items = _existing_lines(sf, order_id)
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


def _price(sf: SalesforceClient, order_id: str, timing: Timing) -> None:
    """Place Sales Transaction once, pricingPref=Force, header-only Order PATCH (D-128). Activation needs the
    system-managed CalculationStatus; Force keeps the written CPQ prices."""
    status = rest.query(sf, f"SELECT CalculationStatus FROM Order WHERE Id = '{lit(order_id)}'")[0]["CalculationStatus"]
    if status not in PRICED:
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
