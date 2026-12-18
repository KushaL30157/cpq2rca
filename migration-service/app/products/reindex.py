"""Optional RCA decision-table, pricing data and product index refresh."""
import re
import time

from app.contracts.soql import query_in

TABLE_FIELDS = "Id, DeveloperName, LastSyncDate, RefreshStatus, RefreshFailureReason, UsageType"
USAGE = {"DefaultPricing", "PricingDiscovery", "ProductQualification", "ProductCategoryQualification",
         "CatalogQualification"}
IN_PROGRESS = {"Initiated", "InProgress"}


def _tables(sf, names):
    return query_in(sf, f"SELECT {TABLE_FIELDS} FROM DecisionTable WHERE DeveloperName IN {{ids}} "
                        "AND Status = 'Active'", names)


def _snapshot(sf, snapshot_id):
    response = sf.request("GET", "connect/pcm/index/snapshots")
    response.raise_for_status()
    body = response.json()
    if body.get("errors"):
        raise RuntimeError(f"Catalog index discovery rejected: {body['errors']}")
    rows = [row for row in body.get("snapshots", []) if row["id"][:15] == snapshot_id[:15]
            and row["activationStatus"] == "ACTIVE"]
    if len(rows) != 1:
        raise RuntimeError("Configured active product catalog snapshot was not found")
    return rows[0]


def _indexes(snapshot):
    return [index for index in snapshot["snapshotIndexes"] if index["indexType"] == "PRODUCT"]


def _watermark(index):
    return max([index.get("completedDate") or ""] + [log.get("completionTime") or ""
               for log in index.get("indexLogs", []) if log.get("indexBuildStatus") == "COMPLETED"])


def _wait(check, deadline):
    while True:
        result = check()
        if result is not None:
            return result
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        time.sleep(min(remaining, 3))


def refresh(sf, settings):
    result = {"status": "Pending", "decisionTables": [], "priceSync": "Pending", "index": "Pending"}
    if not settings.product_refresh_enabled:
        return {**result, "message": "Refresh pricing and qualification decision tables and rebuild the product index"}
    names = sorted(set(settings.product_decision_tables))
    snapshot_id = settings.product_index_snapshot_id
    origin, recipe = settings.product_pricing_sync_origin, settings.product_pricing_recipe_id
    if not names or not re.fullmatch(r"[A-Za-z0-9]{15}(?:[A-Za-z0-9]{3})?", snapshot_id):
        return {**result, "message": "Configure the decision table names and an active snapshot ID"}
    if bool(origin) != bool(recipe) or (origin and (not re.fullmatch(r"[A-Za-z0-9_-]+", origin)
                                                     or not re.fullmatch(r"[A-Za-z0-9]{15}(?:[A-Za-z0-9]{3})?", recipe))):
        return {**result, "message": "Configure both a supported pricing sync origin and a pricing recipe ID"}
    try:
        baseline = _tables(sf, names)
        if (len(baseline) != len(names) or {r["DeveloperName"] for r in baseline} != set(names)
                or any(r["UsageType"] not in USAGE for r in baseline)):
            return {**result, "message": "Use unique active decision tables with pricing or qualification usage"}
        if any(r["RefreshStatus"] in IN_PROGRESS for r in baseline):
            return {**result, "message": "A configured decision-table refresh is already running"}
        indexes = _indexes(_snapshot(sf, snapshot_id))
        if not indexes or any(row["lastBuildStatus"] == "IN_PROGRESS" for row in indexes):
            return {**result, "message": "No idle product index is available on the configured snapshot"}
        before = max(_watermark(index) for index in indexes)
        table_stamps = {r["DeveloperName"]: r["LastSyncDate"] or "" for r in baseline}
        response = sf.request("POST", "actions/standard/refreshDecisionTable", json={"inputs": [
            {"decisionTableApiName": name, "isDecisionTableIncremental": False} for name in names
        ]})
        response.raise_for_status()
        calls = response.json()
        if len(calls) != len(names) or any(
            not row.get("isSuccess") or (row.get("outputValues") or {}).get("status") != "Queued" for row in calls
        ):
            return {**result, "message": "Salesforce did not queue every decision-table refresh"}
        deadline = time.monotonic() + settings.product_refresh_timeout_s

        def decision_progress():
            rows = _tables(sf, names)
            result["decisionTables"] = [{"name": r["DeveloperName"], "status": r["RefreshStatus"],
                                         "lastSync": r["LastSyncDate"], "detail": r["RefreshFailureReason"]}
                                        for r in rows]
            if any(r["RefreshStatus"] in {"Failed", "CompletedWithWarnings"} for r in rows):
                return False
            if len(rows) == len(names) and all(
                r["RefreshStatus"] == "Completed" and (r["LastSyncDate"] or "") > table_stamps[r["DeveloperName"]]
                for r in rows
            ):
                return True
            return None

        if not _wait(decision_progress, deadline):
            return {**result, "message": "Decision-table refresh failed or completion is pending"}
        result["priceSync"] = "Decision tables refreshed"
        if origin:
            response = sf.request("GET", f"connect/core-pricing/sync/{origin}", params={"pricingRecipeId": recipe})
            response.raise_for_status()
            if response.json().get("success") is not True:
                return {**result, "priceSync": "Failed", "message": "Pricing recipe sync did not confirm success"}
            result["priceSync"] = "Completed"
        response = sf.request("POST", "connect/pcm/index/deploy", json={
            "buildType": "FULL", "snapshot": [{"id": snapshot_id, "activationType": "IMMEDIATE"}],
        })
        response.raise_for_status()
        if response.json().get("errors"):
            return {**result, "message": "Product index rebuild was rejected"}

        def index_progress():
            indexes = _indexes(_snapshot(sf, snapshot_id))
            if any(index["lastBuildStatus"] == "FAILED" for index in indexes):
                return False
            active = [i for i in indexes if i["lastBuildStatus"] == "COMPLETED" and _watermark(i) > before]
            if active and not any(i["lastBuildStatus"] == "IN_PROGRESS" for i in indexes):
                result["index"] = "Completed"
                return True
            return None

        if not _wait(index_progress, time.monotonic() + settings.product_refresh_timeout_s):
            return {**result, "message": "Product index build failed or completion is pending"}
        return {**result, "status": "Completed"}
    except Exception as exc:
        # Refresh is operational follow-up. Catalog reconciliation remains independent.
        return {**result, "message": f"Refresh could not be confirmed: {exc}"[:1000]}
