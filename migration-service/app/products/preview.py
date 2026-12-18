"""Build the preview artifact and the deterministic execution fingerprint."""
from collections import Counter, defaultdict
from dataclasses import asdict
from hashlib import sha256
import json

from app.core.config import Settings, get_settings
from app.mappings.apply import for_run
from app.migration.extract import CapabilityCache
from app.sf.auth import SalesforceClient
from app.sf.bulk import BulkClient

from .config import ProductConfig
from .discover import discover
from .plan import Plan, snapshot

SCHEMA_VERSION = 2


def canonical_json(value) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _source_snapshot(value):
    # Sorting independent rows returned by SOQL makes their order irrelevant.
    return {k: sorted(v, key=lambda row: row["Id"]) if isinstance(v, list) else v for k, v in value.items()}


def make_preview(plan: Plan) -> dict:
    config = plan.config.model_dump(mode="json")
    config["product_ids"].sort()
    config["structures"].sort()
    config["price_books"].sort(key=lambda mapping: mapping["source_id"])
    records = []
    for change in sorted(plan.changes.values(), key=lambda row: (row.stage, row.key)):
        row = asdict(change)
        row["owners"] = sorted(change.owners)
        if change.owners and change.owners <= plan.failed:
            row["planned_action"] = row["action"]
            row["action"] = "skip"
            row["reason"] = "Owning products are blocked"
        records.append(row)

    issues = sorted(set(plan.issues))
    by_product = defaultdict(list)
    for issue in issues:
        if issue.product_id:
            by_product[issue.product_id].append(issue.code)
    products = []
    for pid, details in sorted(plan.source_details.items()):
        if pid in plan.failed:
            outcome = "Blocked"
        elif pid in plan.selection.skipped:
            outcome = "Skipped"
        elif pid in plan.existing:
            outcome = "Reuse"
        else:
            outcome = "Create"
        pending = plan.pending.get(pid, set())
        products.append({
            "sourceId": pid, "structure": plan.selection.kinds.get(pid),
            "selected": pid in plan.data.selected, "autoIncluded": pid in plan.selection.dependent,
            "targetId": plan.existing.get(pid, {}).get("Id"),
            "outcome": outcome, "issueCodes": sorted(set(by_product[pid])),
            "source": _source_snapshot(details), "runtimeReady": False,
            "pendingDependencies": sorted(pending), "unverifiedChecks": sorted(plan.data.unverified),
        })
    action_counts = defaultdict(Counter)
    for row in records:
        action_counts[row["object"]][row["action"]] += 1
    summary = {
        "selectedProducts": len(plan.data.selected), "includedProducts": len(plan.selection.included),
        "dependentProducts": len(plan.selection.dependent),
        "standaloneProducts": sum(plan.selection.kinds.get(pid) == "standalone" for pid in plan.selection.included),
        "bundleProducts": sum(plan.selection.kinds.get(pid) == "bundle" for pid in plan.selection.included),
        "productFeatures": sum(len(plan.data.features.get(pid, ())) for pid in plan.selection.included),
        "productOptions": sum(len(plan.data.options.get(pid, ())) for pid in plan.selection.included),
        "sellingModels": len({r["target_id"] or r["key"] for r in records if r["object"] == "ProductSellingModel"}),
        "priceBooks": len({r["target_id"] or r["key"] for r in records if r["object"] == "Pricebook2"}),
        "priceBookEntries": sum(len(row["source"].get("priceEntries", ())) for row in products),
        "actions": {obj: dict(counts) for obj, counts in sorted(action_counts.items())},
        "warnings": sum(i.severity == "warning" for i in issues),
        "blockers": sum(i.severity == "blocker" for i in issues),
        "pendingProducts": sum(bool(row["pendingDependencies"] or row["unverifiedChecks"]) for row in products),
    }
    payload = {
        "schemaVersion": SCHEMA_VERSION, "configuration": config, "products": products, "records": records,
        "priceBookTargets": plan.price_book_targets,
        "sourcePriceBooks": sorted(
            (snapshot(row) for row in plan.data.rows("Pricebook2") if row["IsStandard"] or
             row["Id"][:15] in {m.source_id[:15] for m in plan.config.price_books}), key=lambda row: row["Id"]
        ),
        "issues": [asdict(i) for i in issues], "summary": summary,
        "canExecute": not summary["blockers"] and any(row["outcome"] in ("Create", "Reuse") for row in products),
    }
    return {**payload, "planHash": fingerprint(payload), "bulkQueryJobIds": plan.data.query_jobs}


def fingerprint(preview: dict) -> str:
    return sha256(canonical_json({
        key: value for key, value in preview.items() if key not in {"planHash", "bulkQueryJobIds"}
    })).hexdigest()


def build_preview(sf: SalesforceClient, config: ProductConfig, settings: Settings | None = None) -> dict:
    settings = settings or get_settings()
    caps = CapabilityCache(sf)
    mappings = for_run(caps, "product", settings)
    data = discover(caps, config, mappings, BulkClient(sf))
    return make_preview(Plan(caps, data, config, mappings).complete(settings.product_proration_policy_name))
