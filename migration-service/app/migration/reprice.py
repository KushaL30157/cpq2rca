"""REPRICE (Phase 15): run the RCA pricing procedure on migrated quotes with Place Sales Transaction. Basic version.
- every quote is an independent task; REPRICE_CONCURRENCY calls run in parallel (no Opportunity grouping, D-89)
- afterwards one SOQL check of Quote.CalculationStatus; anything not priced gets one more sequential try, then fails
- a reprice never changes the migration job's Status__c (the quote is valid without it; a user can still click Refresh)"""
import logging
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Callable

from app.sf.auth import SalesforceClient
from app.sf.rca import PlaceResult, place_sales_transaction
from app.sf.rest import query

log = logging.getLogger("migration.reprice")

PRICED = {"CompletedWithTax", "CompletedWithPricing"}
IN_BATCH = 200          # ids per SOQL IN list


@dataclass(frozen=True)
class RepriceItem:
    job_id: str
    quote_id: str


@dataclass
class RepriceOutcome:
    ok: bool
    calculation_status: str | None = None
    error: str | None = None
    attempts: int = 0


Place = Callable[[str], PlaceResult]
Statuses = Callable[[list[str]], dict[str, str | None]]


def fetch_statuses(sf: SalesforceClient, quote_ids: list[str]) -> dict[str, str | None]:
    out: dict[str, str | None] = {}
    for i in range(0, len(quote_ids), IN_BATCH):
        ids = "','".join(quote_ids[i:i + IN_BATCH])
        for r in query(sf, f"SELECT Id, CalculationStatus FROM Quote WHERE Id IN ('{ids}')"):
            out[r["Id"]] = r.get("CalculationStatus")
    return out


OnCall = Callable[[str, PlaceResult], None]


def reprice_items(items: list[RepriceItem], place: Place, statuses: Statuses, concurrency: int = 5,
                  settle_s: float = 5.0, on_call: OnCall | None = None) -> dict[str, RepriceOutcome]:
    """Core loop with injected I/O (place one quote / read statuses), so it can be tested offline. Keyed by job id.
    on_call(job_id, result) is called after every API call (progress reporting); the final outcome is decided by
    the CalculationStatus check afterwards."""
    calls: dict[str, PlaceResult] = {}
    attempts: dict[str, int] = defaultdict(int)

    def run_one(it: RepriceItem) -> None:
        calls[it.job_id] = place(it.quote_id)
        attempts[it.job_id] += 1
        if on_call:
            on_call(it.job_id, calls[it.job_id])

    if not items:
        return {}
    with ThreadPoolExecutor(max_workers=max(1, concurrency)) as pool:
        list(pool.map(run_one, items))

    status = statuses([it.quote_id for it in items])
    pending = [it for it in items if status.get(it.quote_id) not in PRICED]
    if pending and settle_s:
        time.sleep(settle_s)                       # give a slow / async save a moment before trying again
        status.update(statuses([it.quote_id for it in pending]))
        pending = [it for it in pending if status.get(it.quote_id) not in PRICED]
    if pending:
        log.info("reprice: %d quote(s) not priced after the first pass; one sequential re-run", len(pending))
        for it in pending:                         # sequential on purpose: a stuck save is often contention
            run_one(it)
        status.update(statuses([it.quote_id for it in pending]))

    out: dict[str, RepriceOutcome] = {}
    for it in items:
        st, call = status.get(it.quote_id), calls[it.job_id]
        if st in PRICED:
            out[it.job_id] = RepriceOutcome(True, st, None, attempts[it.job_id])
        else:
            detail = "; ".join(call.errors) if call.errors else "API reported success"
            out[it.job_id] = RepriceOutcome(False, st, f"Quote CalculationStatus = {st}. Last call: {detail}",
                                            attempts[it.job_id])
    return out


def reprice_quotes(sf: SalesforceClient, items: list[RepriceItem], concurrency: int = 5, timeout_s: float = 60,
                   pricing_pref: str = "Force", config_method: str = "Skip",
                   on_call: OnCall | None = None) -> dict[str, RepriceOutcome]:
    sf.auth.token()                                # log in once before the threads start
    start = time.perf_counter()
    out = reprice_items(
        items,
        place=lambda qid: place_sales_transaction(sf, qid, pricing_pref, config_method, timeout_s),
        statuses=lambda ids: fetch_statuses(sf, ids),
        concurrency=concurrency, on_call=on_call)
    log.info("reprice done: %d ok, %d failed, %d quotes in %.1f s (concurrency %d)",
             sum(o.ok for o in out.values()), sum(not o.ok for o in out.values()), len(items),
             time.perf_counter() - start, concurrency)
    return out


# ---- in-process guard: one reprice run per key (batch id or job list) at a time ----
_running: set[str] = set()
_lock = threading.Lock()


def try_start(key: str) -> bool:
    with _lock:
        if key in _running:
            return False
        _running.add(key)
        return True


def finish(key: str) -> None:
    with _lock:
        _running.discard(key)
