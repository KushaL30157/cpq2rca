"""Compare pre-tax amounts from a completed Phase 19 reprice with the saved baseline."""
import json
import time
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP

import httpx

from app.migration.extract import soql_in
from app.migration.quote_plan import BUNDLE_SNAPSHOT_VERSION, PriceBaseline, SNAPSHOT_VERSION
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
    if data["version"] not in (SNAPSHOT_VERSION, BUNDLE_SNAPSHOT_VERSION):
        raise ValueError("Unsupported price baseline version")
    baseline = PriceBaseline.from_dict(data["price"])
    if data["version"] == BUNDLE_SNAPSHOT_VERSION:
        if (not isinstance(baseline.lineage, dict) or set(baseline.lineage) != set(baseline.line_totals)
                or any(not isinstance(row, dict)
                       or any(not isinstance(row.get(field), str) or not row[field]
                              for field in ("source", "start", "end", "target"))
                       for row in baseline.lineage.values())):
            raise ValueError("Incomplete bundle ramp line lineage")
        if len({row["target"] for row in baseline.lineage.values()}) != len(baseline.lineage):
            raise ValueError("Duplicate bundle ramp target identity")
    elif baseline.lineage:
        raise ValueError("Unexpected lineage in version 2 baseline")
    return baseline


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
    if baseline.lineage:
        by_target = {row["target"]: key for key, row in baseline.lineage.items()}
        actual = {by_target.get(row["Id"]): number(row["TotalPrice"]) for row in lines}
    else:
        actual = {row.get("Legacy_Quote_Line__c"): number(row["TotalPrice"]) for row in lines}
    if len(actual) != len(lines) or set(actual) != set(baseline.line_totals):
        errors.append("RCA line identities differ from the migration baseline")
    source_expected, source_actual = {}, {}
    for key in sorted(set(actual) & set(baseline.line_totals)):
        expected = baseline.line_totals[key].quantize(quantum, rounding=ROUND_HALF_UP)
        observed = actual[key].quantize(quantum, rounding=ROUND_HALF_UP)
        label = key
        if baseline.lineage:
            lineage = baseline.lineage[key]
            source = lineage["source"]
            label = f"{source}, {lineage['start']} through {lineage['end']}"
            source_expected[source] = source_expected.get(source, 0) + expected
            source_actual[source] = source_actual.get(source, 0) + observed
        if observed != expected:
            errors.append(f"Line {label}: expected {expected}, observed {observed}")
    if baseline.lineage and set(actual) == set(baseline.line_totals):
        for source, expected in sorted(source_expected.items()):
            if source_actual[source] != expected:
                errors.append(f"Source line {source} total: expected {expected}, observed {source_actual[source]}")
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
                line_key = "Id" if baseline.lineage else "Legacy_Quote_Line__c"
                lines = rest.query(sf, f"SELECT {line_key}, TotalPrice FROM QuoteLineItem WHERE QuoteId IN {clause}")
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
