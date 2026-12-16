"""Per-record execution evidence and conservative product readiness reporting."""
from collections import Counter, defaultdict, deque

from app.migration.values import boolean

from .verify import probe_runtime


def _affected(issues, parents, products):
    affected = defaultdict(list)
    for issue in issues:
        for owner in issue.get("owners") or products:
            affected[owner].append(issue)
    queue = deque(sorted(affected))
    while queue:
        failed = queue.popleft()
        for pid in sorted(parents[failed]):
            if pid not in affected:
                affected[pid].append({"code": "DEPENDENCY_FAILED", "message": f"Bundle dependency {failed} failed"})
                queue.append(pid)
    return affected


def _descendants(pid, children, ids):
    seen, queue = set(), list(children[pid])
    while queue:
        current = queue.pop()
        if current not in seen:
            seen.add(current)
            queue.extend(children[current])
    return {ids[f"product:{child}"] for child in seen if f"product:{child}" in ids}


def build_report(sf, loader, actual, differences, refresh_result):
    preview = loader.preview
    product_ids = {p["sourceId"] for p in preview["products"] if p["outcome"] != "Skipped"}
    issues = list(loader.failures.values()) + [{**row, "code": "VERIFICATION_MISMATCH",
                                                "message": f"{row['object']} {row['targetId']} differs from the plan"}
                                               for row in differences]
    affected = _affected(issues, loader.parents, product_ids)
    active_prices = defaultdict(list)
    catalog_links = set()
    for (obj, _), row in actual.items():
        if obj == "PricebookEntry" and boolean(row.get("IsActive")) and row.get("ProductSellingModelId"):
            active_prices[row["Product2Id"]].append(row)
        if obj == "ProductCategoryProduct" and row.get("ProductId"):
            catalog_links.add(row["ProductId"])
    children = defaultdict(set)
    for child, parents in loader.parents.items():
        for parent in parents:
            children[parent].add(child)
    products = []
    mapped_books = {loader.ids.get(book["ref"]) if isinstance(book, dict) else book
                    for book in preview["priceBookTargets"].values()}
    for product in preview["products"]:
        pid = product["sourceId"]
        target = loader.ids.get(f"product:{pid}")
        pending = set(product["pendingDependencies"])
        pending.update(f"UNVERIFIED:{code}" for code in product["unverifiedChecks"])
        runtime = None
        if product["outcome"] == "Skipped":
            outcome = "Skipped"
        elif pid in affected:
            outcome = "Partial" if target else "Failed"
        else:
            outcome = "Reused" if product["outcome"] == "Reuse" else "Migrated"
            if not target:
                outcome = "Failed"
                affected[pid].append({"code": "TARGET_MISSING", "message": "No target ID was confirmed"})
            else:
                if refresh_result["status"] != "Completed":
                    pending.add("CATALOG_REFRESH_PENDING")
                prices = [row for row in active_prices[target] if row["Pricebook2Id"] in mapped_books]
                if not prices:
                    pending.add("ACTIVE_TARGET_PRICE_MISSING")
                if target not in catalog_links:
                    pending.add("COMPONENT_ONLY" if boolean(product["source"]["product"].get("SBQQ__Component__c"))
                                else "CATALOG_LINK_UNVERIFIED")
                if not pending and prices:
                    price = min(prices, key=lambda row: (row.get("CurrencyIsoCode") or "", row["Pricebook2Id"], row["Id"]))
                    try:
                        runtime = probe_runtime(sf, target, price["Pricebook2Id"], price["ProductSellingModelId"],
                                                price.get("CurrencyIsoCode"), loader.ids.get("catalog"),
                                                _descendants(pid, children, loader.ids), price["UnitPrice"], price["Id"])
                    except Exception as exc:
                        runtime = {"passed": False, "message": str(exc)[:500]}
                    if not runtime["passed"]:
                        pending.add("PRODUCT_DISCOVERY_UNVERIFIED")
        products.append({
            "sourceId": pid, "targetId": target, "outcome": outcome, "issues": affected.get(pid, []),
            "pendingDependencies": sorted(pending), "runtimeCheck": runtime,
            "runtimeReady": bool(runtime and runtime["passed"]),
        })
    records = []
    for change in loader.changes.values():
        row = loader.ledger.get(change)
        records.append({
            "key": change["key"], "object": change["object"], "sourceObject": change["source_object"],
            "sourceId": change["source_id"], "owners": change["owners"], "plannedAction": change["action"],
            "targetId": loader.ids.get(change["key"]), "ledgerId": row["Id"] if row else None,
            "result": row["Action__c"] if row else "Failed" if change["key"] in loader.failures else "Not applied",
            "error": loader.failures.get(change["key"]),
        })
    counts = Counter(row["outcome"] for row in products)
    return {
        "planHash": preview["planHash"], "bulkJobIds": sorted(loader.bulk_jobs), "refresh": refresh_result,
        "products": products, "records": records, "verificationDifferences": differences, "issues": issues,
        "summary": {"outcomes": dict(counts), "runtimeReady": sum(p["runtimeReady"] for p in products),
                    "blockedOrPartial": counts["Failed"] + counts["Partial"]},
    }
