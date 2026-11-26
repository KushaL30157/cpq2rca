"""REPRICE (Phase 15/16): run the RCA pricing procedure on migrated quotes with Place Sales Transaction. Basic version.
- every quote is an independent task; REPRICE_CONCURRENCY calls run in parallel (no Opportunity grouping, D-89)
- the API response decides (D-90): sync success / failure at once; an async response (tracker reference) is polled
  on AsyncOperationTracker until Completed / CompletedWithFailures / Failure, or REPRICE_ASYNC_TIMEOUT_S
- no retry: a failed reprice is re-run later through POST /v1/reprices
- the Quote itself is never re-checked (Salesforce finishes tax a few seconds after a sync success, D-91)
- a reprice never changes the migration job's Status__c (the quote is valid without it; a user can still click Refresh)"""
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Callable

from app.sf.auth import SalesforceClient
from app.sf.rca import PlaceResult, place_sales_transaction
from app.sf.rest import query

log = logging.getLogger("migration.reprice")

PRICED = {"CompletedWithTax", "CompletedWithPricing"}     # used only to skip already-priced quotes (onlyUnpriced)
IN_BATCH = 200                                              # ids per SOQL IN list
TRACKER_DONE_OK = {"Completed"}
TRACKER_DONE_FAILED = {"CompletedWithFailures", "Failure"}


@dataclass(frozen=True)
class RepriceItem:
    job_id: str
    quote_id: str


@dataclass
class RepriceOutcome:
    ok: bool
    error: str | None = None
    tracker_id: str | None = None
    ms: int = 0


Place = Callable[[str], PlaceResult]
Trackers = Callable[[list[str]], dict[str, dict]]        # tracker ids -> {id: {"Status", "Response"}}
OnResult = Callable[[str, RepriceOutcome], None]          # final result of a job
OnAsync = Callable[[str, str], None]                      # (job id, tracker id) when Salesforce went async


def fetch_trackers(sf: SalesforceClient, tracker_ids: list[str]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for i in range(0, len(tracker_ids), IN_BATCH):
        ids = "','".join(tracker_ids[i:i + IN_BATCH])
        for r in query(sf, f"SELECT Id, Status, FinishedAt, FailedJobItems, Response FROM AsyncOperationTracker "
                           f"WHERE Id IN ('{ids}')"):
            out[r["Id"]] = r
            out[r["Id"][:15]] = r                           # match 15- and 18-char ids
    return out


def reprice_items(items: list[RepriceItem], place: Place, trackers: Trackers | None = None, concurrency: int = 5,
                  poll_s: float = 5, async_timeout_s: float = 600, on_result: OnResult | None = None,
                  on_async: OnAsync | None = None, clock: Callable[[], float] = time.monotonic,
                  sleep: Callable[[float], None] = time.sleep) -> dict[str, RepriceOutcome]:
    """Core loop with injected I/O, so it can be tested offline. Returns the final outcome per job id."""
    out: dict[str, RepriceOutcome] = {}
    pending: dict[str, str] = {}                            # job id -> tracker id (async)
    lock = threading.Lock()

    def finish(job_id: str, outcome: RepriceOutcome) -> None:
        with lock:
            out[job_id] = outcome
        if on_result:
            on_result(job_id, outcome)

    def run_one(it: RepriceItem) -> None:
        res = place(it.quote_id)
        if res.is_async:
            with lock:
                pending[it.job_id] = res.tracker_id
            if on_async:
                on_async(it.job_id, res.tracker_id)
        elif res.ok:
            finish(it.job_id, RepriceOutcome(True, ms=res.ms))
        else:
            log.warning("reprice call failed: job %s quote %s in %d ms: %s", it.job_id, it.quote_id, res.ms,
                        res.error_text())
            finish(it.job_id, RepriceOutcome(False, res.error_text(), ms=res.ms))

    if not items:
        return out
    with ThreadPoolExecutor(max_workers=max(1, concurrency)) as pool:
        list(pool.map(run_one, items))

    # ---- async: poll the trackers together until they finish or the timeout ----
    if pending:
        log.info("reprice: %d quote(s) processed asynchronously; polling their trackers", len(pending))
        deadline = clock() + async_timeout_s
        last: dict[str, str | None] = {}
        while pending:
            try:
                rows = trackers(list(set(pending.values()))) if trackers else {}
            except Exception as e:                          # no retry: report and stop polling
                for job_id, trk in list(pending.items()):
                    finish(job_id, RepriceOutcome(False, f"TRACKER_READ_FAILED {trk}: {type(e).__name__}: {e}", trk))
                pending.clear()
                break
            for job_id, trk in list(pending.items()):
                row = rows.get(trk) or rows.get(trk[:15])
                if row is None:
                    finish(job_id, RepriceOutcome(False, f"TRACKER_NOT_FOUND: {trk} is not readable", trk))
                    del pending[job_id]
                    continue
                st = row.get("Status")
                last[job_id] = st
                if st in TRACKER_DONE_OK:
                    finish(job_id, RepriceOutcome(True, tracker_id=trk))
                    del pending[job_id]
                elif st in TRACKER_DONE_FAILED:
                    finish(job_id, RepriceOutcome(False, f"Tracker {trk} {st}: {(row.get('Response') or '')[:2000]}", trk))
                    del pending[job_id]
            if not pending:
                break
            if clock() >= deadline:
                for job_id, trk in pending.items():
                    finish(job_id, RepriceOutcome(False, f"ASYNC_TIMEOUT: tracker {trk} still {last.get(job_id)} "
                                                         f"after {async_timeout_s:.0f} s", trk))
                pending.clear()
                break
            sleep(poll_s)
    return out


def reprice_quotes(sf: SalesforceClient, items: list[RepriceItem], concurrency: int = 5, timeout_s: float = 60,
                   pricing_pref: str = "Force", config_method: str = "Skip", poll_s: float = 5,
                   async_timeout_s: float = 600, on_result: OnResult | None = None,
                   on_async: OnAsync | None = None) -> dict[str, RepriceOutcome]:
    sf.auth.token()                                         # log in once before the threads start
    start = time.perf_counter()
    out = reprice_items(
        items,
        place=lambda qid: place_sales_transaction(sf, qid, pricing_pref, config_method, timeout_s),
        trackers=lambda ids: fetch_trackers(sf, ids),
        concurrency=concurrency, poll_s=poll_s, async_timeout_s=async_timeout_s,
        on_result=on_result, on_async=on_async)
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
