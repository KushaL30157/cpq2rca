"""RCA Place Sales Transaction: the one API used to reprice a migrated quote (Phase 14 D-75, Phase 15/16).
Header-only graph (Quote, method PATCH) -> config (skipped) -> pricing procedure -> tax -> save.

The response alone decides the result (Phase 16, D-89):
- sync success : HTTP 2xx, isSuccess true, errorResponse empty, no tracker reference
- async        : the same, plus a reference to an AsyncOperationTracker (key prefix 16P) -> poll the tracker
- failure      : anything else (isSuccess false, errors, HTTP 4xx/5xx, timeout, network error). No retry."""
import re
import time
from dataclasses import dataclass, field

import httpx

from app.sf.auth import SalesforceClient

PLACE_PATH = "connect/rev/sales-transaction/actions/place"
CLONE_PATH = "connect/rev/sales-transaction/actions/clone"
RAMP_PATH = "connect/revenue-management/sales-transaction-contexts"
TRACKER_PREFIX = "16P"                     # AsyncOperationTracker key prefix in this org
_TRACKER_URL = re.compile(r"/sobjects/AsyncOperationTracker/([a-zA-Z0-9]{15}(?:[a-zA-Z0-9]{3})?)")
_TRACKER_ID = re.compile(rf"^{TRACKER_PREFIX}[a-zA-Z0-9]{{12}}(?:[a-zA-Z0-9]{{3}})?$")


@dataclass
class PlaceResult:
    ok: bool
    errors: list[str] = field(default_factory=list)
    ms: int = 0
    http_status: int | None = None
    tracker_id: str | None = None          # set only when Salesforce processes the reprice asynchronously

    @property
    def is_async(self) -> bool:
        return self.ok and bool(self.tracker_id)

    def error_text(self) -> str:
        prefix = f"HTTP {self.http_status}: " if self.http_status else ""
        return prefix + ("; ".join(self.errors) or "unknown error")


def place_body(quote_id: str, pricing_pref: str = "Force", config_method: str = "Skip") -> dict:
    """Request body as tested in Phase 14 T14-2 (header-only graph reprices the whole quote)."""
    run_config = config_method != "Skip"
    return {
        "pricingPref": pricing_pref,
        "catalogRatesPref": "Skip",
        "configurationPref": {
            "configurationMethod": config_method,
            "configurationOptions": {"validateProductCatalog": run_config, "validateAmendRenewCancel": run_config,
                                     "executeConfigurationRules": run_config, "addDefaultConfiguration": run_config},
        },
        "graph": {"graphId": "reprice", "records": [
            {"referenceId": "refQuote", "record": {"attributes": {"type": "Quote", "method": "PATCH", "id": quote_id}}}]},
    }


def find_tracker(body) -> str | None:
    """An AsyncOperationTracker reference anywhere in the response: a .../sobjects/AsyncOperationTracker/<Id> URL
    (e.g. under statusURL / trackerUrl) or a bare 16P Id. No async response has been seen in cpq2rca yet (Phase 16
    A16-1: even 1000 lines ran synchronously), so the key is not hard-coded."""
    if isinstance(body, dict):
        values = body.values()
    elif isinstance(body, list):
        values = body
    else:
        values = [body]
    for v in values:
        if isinstance(v, (dict, list)):
            found = find_tracker(v)
            if found:
                return found
        elif isinstance(v, str):
            m = _TRACKER_URL.search(v)
            if m:
                return m.group(1)
            if _TRACKER_ID.match(v):
                return v
    return None


def parse_response(status_code: int, body) -> PlaceResult:
    if isinstance(body, list):                                   # e.g. 400 [{"errorCode","message"}]
        errors = [f"{e.get('errorCode')}: {e.get('message')}" for e in body if isinstance(e, dict)]
        return PlaceResult(False, errors or ["no error details"], http_status=status_code)
    if not isinstance(body, dict):
        return PlaceResult(False, [str(body)[:500] or "empty response"], http_status=status_code)
    errors = [f"{e.get('errorCode')}: {e.get('message')}" for e in body.get("errorResponse") or []]
    ok = 200 <= status_code < 300 and body.get("isSuccess") is True and not errors
    if not ok:
        return PlaceResult(False, errors or [f"isSuccess={body.get('isSuccess')}"], http_status=status_code)
    return PlaceResult(True, http_status=status_code, tracker_id=find_tracker(body))


def place_sales_transaction(sf: SalesforceClient, quote_id: str, pricing_pref: str = "Force",
                            config_method: str = "Skip", timeout_s: float = 60) -> PlaceResult:
    start = time.perf_counter()
    try:
        r = sf.request("POST", PLACE_PATH, json=place_body(quote_id, pricing_pref, config_method), timeout=timeout_s)
        try:
            body = r.json()
        except ValueError:
            body = r.text
        result = parse_response(r.status_code, body)
    except httpx.TimeoutException:
        result = PlaceResult(False, [f"TIMEOUT: no response within {timeout_s:.0f} s"])
    except httpx.HTTPError as e:
        result = PlaceResult(False, [f"{type(e).__name__}: {e}"])
    result.ms = round((time.perf_counter() - start) * 1000)
    return result


def _context_action(sf: SalesforceClient, method: str, resource: str, action: str, **kwargs) -> str:
    response = sf.request(method, f"{RAMP_PATH}/{resource}/actions/{action}", **kwargs)
    if 400 <= response.status_code < 500:
        raise ValueError(f"{action} rejected with HTTP {response.status_code}")
    response.raise_for_status()
    body = response.json()
    if not body.get("success") or not body.get("transactionContextId"):
        errors = _native_errors(body)
        raise ValueError(f"{action}: {', '.join(errors) or 'No successful transaction context returned'}")
    return body["transactionContextId"]


def _native_errors(body: dict) -> list[str]:
    return [str(row.get("message") or row.get("errorMessage") or row.get("errorCode") or "Unknown error")[:300]
            for row in body.get("errors") or [] if isinstance(row, dict)]


def _structured_place(sf: SalesforceClient, body: dict) -> PlaceResult:
    response = sf.request("POST", PLACE_PATH, json=body)
    result = response.json()
    if 200 <= response.status_code < 300 and (not isinstance(result, dict) or "isSuccess" not in result):
        raise RuntimeError("Place did not acknowledge the structured write")
    return parse_response(response.status_code, result)


def create_line_ramp(sf: SalesforceClient, quote_id: str, line_id: str, term: int) -> str:
    return _context_action(sf, "POST", line_id, "ramp-deal-create", json={
        "transactionId": quote_id, "transactionLineId": line_id, "subscriptionTerm": term,
        "subscriptionTermUnit": "MONTHS", "segmentType": "YEARLY",
    })


def view_line_ramp(sf: SalesforceClient, quote_id: str, line_id: str) -> str:
    return _context_action(sf, "GET", line_id, "ramp-deal-view",
                           params={"transactionId": quote_id, "transactionLineId": line_id})


def update_line_ramp(sf: SalesforceClient, context_id: str, quote_id: str,
                     quantities: dict[str, str]) -> str:
    return _context_action(sf, "POST", context_id, "ramp-deal-update", json={
        "addedNodes": [], "deletedNodes": [],
        "updatedNodes": [{"contextNodePath": [context_id, quote_id, line_id], "contextNode": {"Quantity": float(qty)}}
                         for line_id, qty in quantities.items()],
    })


def save_ramp_context(sf: SalesforceClient, quote_id: str, context_id: str) -> PlaceResult:
    body = place_body(quote_id, pricing_pref="Skip")
    body["contextDetails"] = {"contextId": context_id, "scope": "Session"}
    return _structured_place(sf, body)


def start_group_ramp(sf: SalesforceClient, quote_id: str, group_id: str, start: str, end: str) -> PlaceResult:
    body = place_body(quote_id, pricing_pref="Skip")
    body["groupRampAction"] = "EditGroup"
    body["graph"]["records"].append({"referenceId": "refGroup", "record": {
        "attributes": {"type": "QuoteLineGroup", "method": "PATCH", "id": group_id},
        "IsRamped": True, "SegmentType": "Yearly", "StartDate": start, "EndDate": end,
    }})
    return _structured_place(sf, body)


def clone_group_segment(sf: SalesforceClient, quote_id: str, group_id: str) -> PlaceResult:
    response = sf.request("POST", CLONE_PATH, json={
        "salesTransactionId": quote_id, "recordIds": [group_id], "options": {"lineScope": "AllLines"},
    })
    body = response.json()
    if response.status_code >= 400:
        return parse_response(response.status_code, body)
    if not isinstance(body, dict) or "success" not in body:
        raise RuntimeError("Clone did not acknowledge the structured write")
    errors = _native_errors(body)
    if body["success"] is not True or errors:
        return PlaceResult(False, errors or ["Clone reported failure"], http_status=response.status_code)
    tracker_id = find_tracker(body)
    if body.get("requestId") and not tracker_id:
        raise RuntimeError("Clone returned an unrecognized async request identifier")
    return PlaceResult(True, http_status=response.status_code, tracker_id=tracker_id)
