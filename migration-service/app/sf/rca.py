"""RCA Place Sales Transaction: the one API used to reprice a migrated quote (Phase 14 D-75, Phase 15).
Header-only graph (Quote, method PATCH) -> config (skipped) -> pricing procedure -> tax -> save."""
import time
from dataclasses import dataclass, field

import httpx

from app.sf.auth import SalesforceClient

PLACE_PATH = "connect/rev/sales-transaction/actions/place"


@dataclass
class PlaceResult:
    ok: bool
    errors: list[str] = field(default_factory=list)
    ms: int = 0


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


def parse_response(status_code: int, body) -> PlaceResult:
    """Success needs HTTP 2xx AND isSuccess: a failed reprice comes back as 200 + errorResponse (D-76)."""
    if isinstance(body, list):                                   # e.g. 400 [{"errorCode","message"}]
        return PlaceResult(False, [f"{e.get('errorCode')}: {e.get('message')}" for e in body if isinstance(e, dict)]
                           or [f"HTTP {status_code}"])
    if not isinstance(body, dict):
        return PlaceResult(False, [f"HTTP {status_code}: {str(body)[:500]}"])
    errors = [f"{e.get('errorCode')}: {e.get('message')}" for e in body.get("errorResponse") or []]
    ok = 200 <= status_code < 300 and bool(body.get("isSuccess"))
    if not ok and not errors:
        errors = [f"HTTP {status_code}, isSuccess={body.get('isSuccess')}"]
    return PlaceResult(ok, errors)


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
