"""Compare pre-tax amounts from a completed Phase 19 reprice with the saved baseline."""
import json
import time
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP

import httpx

from app.migration.extract import soql_in
from app.migration.quote_plan import PriceBaseline, SNAPSHOT_VERSION
from app.migration.values import number
from app.sf import rest


def saved_baseline(snapshot: str | None) -> PriceBaseline | None:
    if not snapshot:
        return None
    try:
        data = json.loads(snapshot)
    except ValueError:
        # Legacy jobs could have a truncated diagnostic snapshot. A Phase 19
        # snapshot begins with price and must be valid to verify the job.
        if snapshot.lstrip().startswith('{"price"'):
            raise ValueError("Invalid Phase 19 snapshot") from None
        return None
    if not isinstance(data, dict) or data.get("version") is None:
        return None
    if data["version"] != SNAPSHOT_VERSION:
        raise ValueError("Unsupported price baseline version")
    return PriceBaseline.from_dict(data["price"])


def price_timestamp(sf, quote_id: str) -> str | None:
    rows = rest.query(sf, f"SELECT LastPricedDate FROM Quote WHERE Id IN {soql_in([quote_id])}")
    if len(rows) != 1 or "LastPricedDate" not in rows[0]:
        raise ValueError("RCA pricing timestamp is unavailable")
    return rows[0]["LastPricedDate"]


def _fresh(timestamp: str | None, previous: str | None) -> bool:
    if not timestamp:
        return False
    return not previous or datetime.fromisoformat(timestamp) > datetime.fromisoformat(previous)


def _compare(baseline: PriceBaseline, quote: dict, lines: list[dict]) -> list[str] | None:
    subtotal = number(quote.get("Subtotal"))
    if subtotal is None or any(number(row.get("TotalPrice")) is None for row in lines):
        return None
    if not lines:
        return None
    quantum = Decimal(1).scaleb(-baseline.scale)
    errors = []
    if quote.get("CurrencyIsoCode") != baseline.currency:
        errors.append(f"Quote currency expected {baseline.currency}, observed {quote.get('CurrencyIsoCode')}")
    actual = {row.get("Legacy_Quote_Line__c"): number(row["TotalPrice"]) for row in lines}
    if len(actual) != len(lines) or set(actual) != set(baseline.line_totals):
        errors.append("RCA line identities differ from the migration baseline")
    for key in sorted(set(actual) & set(baseline.line_totals)):
        expected = baseline.line_totals[key].quantize(quantum, rounding=ROUND_HALF_UP)
        observed = actual[key].quantize(quantum, rounding=ROUND_HALF_UP)
        if observed != expected:
            errors.append(f"Line {key}: expected {expected}, observed {observed}")
    wanted = baseline.subtotal.quantize(quantum, rounding=ROUND_HALF_UP)
    got = subtotal.quantize(quantum, rounding=ROUND_HALF_UP)
    if got != wanted:
        errors.append(f"Quote subtotal: expected {wanted}, observed {got}")
    return errors


def verify_price(sf, quote_id: str, baseline: PriceBaseline, previous: str | None,
                 poll_s: float = 5, timeout_s: float = 60, clock=time.monotonic, sleep=time.sleep) -> str | None:
    deadline = clock() + timeout_s
    clause = soql_in([quote_id])
    last = None
    while True:
        try:
            quotes = rest.query(sf, f"SELECT LastPricedDate, CurrencyIsoCode, Subtotal FROM Quote WHERE Id IN {clause}")
            observed = None
            if len(quotes) == 1 and _fresh(quotes[0].get("LastPricedDate"), previous):
                lines = rest.query(sf, f"SELECT Legacy_Quote_Line__c, TotalPrice FROM QuoteLineItem WHERE QuoteId IN {clause}")
                observed = _compare(baseline, quotes[0], lines)
            if observed == []:
                return None
            if observed and (observed == last or clock() >= deadline):
                return "PRICE_DRIFT: " + " | ".join(observed)
            last = observed
        except (RuntimeError, ValueError, ArithmeticError, httpx.HTTPError) as error:
            return f"PRICE_NOT_VERIFIED: could not verify RCA prices ({type(error).__name__})"
        remaining = deadline - clock()
        if remaining <= 0:
            return "PRICE_NOT_VERIFIED: fresh, complete RCA prices did not become available within the verification window"
        sleep(min(poll_s, remaining))
