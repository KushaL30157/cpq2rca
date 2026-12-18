"""Phase 30: after the replay, every RCA asset's quantity timeline must equal the CPQ one (D-110).
Expected timeline per entitlement root: the start quantity, then each change from its effective date; a cancellation ends
the asset the day before. Compared with AssetStatePeriod (date part, quantity, last end date). One-time assets: quantity only."""
from datetime import date, timedelta

from app.contracts.discover import Discovery
from app.contracts.lineage import AmendmentEvent
from app.contracts.validate import mdq_series
from app.contracts.soql import query_in
from app.sf.auth import SalesforceClient


def expected_timelines(d: Discovery, events: list[AmendmentEvent]) -> dict[str, dict]:
    """root CPQ line -> {"code", "one_time", "periods": [(start, end|None, qty)]}. Pure."""
    out: dict[str, dict] = {}
    series = mdq_series(d)          # Phase 31: one asset per MDQ series, one period per segment
    # Phase 42 (D-184): each segment keeps its own timeline, so a change of that segment splits only its year; the
    # series' timeline is the segments' timelines joined in order (built at the end).
    segment_periods = {ln["Id"]: [[ln["ServiceDate"], ln.get("EndDate"), ln["Quantity"]]] for segs in series.values() for ln in segs}
    for segs in series.values():
        out[segs[0]["Id"]] = {"code": (segs[0].get("Product2") or {}).get("ProductCode"), "one_time": False, "periods": []}
    for line in d.lines_of(d.original_order["Id"]):
        if line["Id"] in segment_periods:
            continue
        one_time = not line.get("SBQQ__Subscription__c")
        out[line["Id"]] = {"code": (line.get("Product2") or {}).get("ProductCode"), "one_time": one_time,
                           "periods": [[line["ServiceDate"], None if one_time else line.get("EndDate"), line["Quantity"]]]}
    for event in events:
        for ch in event.changes:
            if ch.kind == "add":
                out[ch.root] = {"code": ch.code, "one_time": ch.one_time,
                                "periods": [[ch.service, None if ch.one_time else ch.end, ch.delta]]}
                continue
            periods = segment_periods[ch.root] if ch.root in segment_periods else out[ch.root]["periods"]
            last = periods[-1]
            day_before = (date.fromisoformat(ch.service) - timedelta(days=1)).isoformat()
            if ch.kind == "cancel":
                if ch.service <= last[0]:
                    periods.pop()
                else:
                    last[1] = day_before
                continue
            new_qty = last[2] + ch.delta
            if ch.service <= last[0]:            # same-day change (Phase 30a G4): RCA merges it into the period
                last[2] = new_qty
            else:
                end = last[1]
                last[1] = day_before
                periods.append([ch.service, end, new_qty])
    for segs in series.values():
        out[segs[0]["Id"]]["periods"] = [p for ln in segs for p in segment_periods[ln["Id"]]]
    return out


def reconcile(sf: SalesforceClient, expected: dict[str, dict], assets: dict[str, str]) -> list[str]:
    """Returns mismatch descriptions (empty = the RCA timelines equal CPQ)."""
    rows = query_in(sf, "SELECT AssetId, StartDate, EndDate, Quantity FROM AssetStatePeriod WHERE AssetId IN {ids} ORDER BY StartDate",
                    assets.values())
    by_asset: dict[str, list] = {}
    for r in rows:
        by_asset.setdefault(r["AssetId"], []).append([r["StartDate"][:10], (r.get("EndDate") or "")[:10] or None, r["Quantity"]])
    problems = []
    for root, exp in expected.items():
        asset = assets.get(root)
        if not asset:
            problems.append(f"{exp['code']}: no RCA asset")
            continue
        got = by_asset.get(asset, [])
        want = exp["periods"]
        if exp["one_time"]:
            got_qty = got[-1][2] if got else None
            if got_qty != want[-1][2]:
                problems.append(f"{exp['code']}: quantity CPQ {want[-1][2]:g} vs RCA {got_qty}")
            continue
        got_cmp = _collapse([(s, e, q) for s, e, q in got])
        want_cmp = _collapse([(s, e, q) for s, e, q in want])
        if got_cmp != want_cmp:
            problems.append(f"{exp['code']}: CPQ {_fmt(want_cmp)} vs RCA {_fmt(got_cmp)}")
    return problems


def _collapse(periods: list[tuple]) -> list[tuple]:
    """Adjacent periods with the same quantity are one period (RCA may or may not split a ramp year with an unchanged
    quantity, e.g. M02 10 / 10 / 10 at different prices; a ramped-bundle parent is repeated per year)."""
    out: list[list] = []
    for s, e, q in periods:
        if out and out[-1][2] == q and out[-1][1] and (date.fromisoformat(out[-1][1]) + timedelta(days=1)).isoformat() == s:
            out[-1][1] = e
        else:
            out.append([s, e, q])
    return [tuple(p) for p in out]


def _fmt(periods) -> str:
    return " | ".join(f"{s}..{e or ''}={q:g}" for s, e, q in periods)
