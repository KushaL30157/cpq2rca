"""Read back planned records, compare values and reconcile static bundle structure."""
from collections import defaultdict

from app.contracts.soql import query_in
from app.migration.values import boolean, number

from .load import resolve, target_rows

NUMERIC = {
    "UnitPrice", "Quantity", "MinQuantity", "MaxQuantity", "PricingTerm", "Sequence",
    "MinBundleComponents", "MaxBundleComponents", "SortOrder",
}
IGNORED = {"Id", "attributes", "LastModifiedDate", "SystemModstamp"}


def equivalent(name, expected, actual):
    if expected is None or actual is None:
        return expected in (None, "") and actual in (None, "")
    if isinstance(actual, bool) or isinstance(expected, bool):
        return str(expected).lower() in {"true", "false"} and boolean(expected) == boolean(actual)
    if name in NUMERIC or isinstance(actual, (int, float)):
        return number(expected) == number(actual)
    return (expected if expected != "" else None) == (actual if actual != "" else None)


def reconcile(sf, loader):
    expected = defaultdict(dict)
    owners = defaultdict(set)
    keys = defaultdict(list)
    faults = []
    for row in loader.changes.values():
        target_id = loader.ids.get(row["key"])
        if not target_id or row["action"] == "skip":
            continue
        lookup = (row["object"], target_id)
        values = (row["before"] or {}) if row["action"] == "reuse" else resolve(row["fields"], loader.ids)
        expected[lookup].update({k: v for k, v in values.items() if k not in IGNORED})
        owners[lookup].update(row["owners"])
        keys[lookup].append(row["key"])
    actual = {}
    objects = defaultdict(set)
    for obj, target_id in expected:
        objects[obj].add(target_id)
    for obj, ids in objects.items():
        fields = {k for target_id in ids for k in expected[obj, target_id]}
        for record in target_rows(sf, obj, ids, fields):
            actual[obj, record["Id"]] = record
    for lookup, values in expected.items():
        obj, target_id = lookup
        record = actual.get(lookup)
        differences = [
            {"field": k, "expected": v, "actual": record.get(k)} for k, v in values.items()
            if not equivalent(k, v, record.get(k))
        ] if record else [{"field": "Id", "expected": target_id, "actual": None}]
        if differences:
            faults.append({"object": obj, "targetId": target_id, "keys": keys[lookup],
                           "owners": sorted(owners[lookup]), "differences": differences})

    reconcile_bundles(sf, loader, actual, faults)
    return actual, faults


def reconcile_bundles(sf, loader, actual, faults):
    bundles = {}
    for product in loader.preview["products"]:
        pid = product["sourceId"]
        target = loader.ids.get(f"product:{pid}")
        if target and product["structure"] == "bundle" and pid not in loader.failed_products:
            bundles[target] = product
    if not bundles:
        return
    for obj, source, fields in (
        ("ProductComponentGroup", "existingGroups",
         "Id, ParentProductId, Name, Sequence, Code, MinBundleComponents, MaxBundleComponents"),
        ("ProductRelatedComponent", "existingComponents",
         "Id, ParentProductId, ChildProductId, ProductComponentGroupId, ProductRelationshipTypeId, QuantityScaleMethod, "
         "Quantity, MinQuantity, MaxQuantity, IsQuantityEditable, IsComponentRequired, IsDefaultComponent, "
         "DoesBundlePriceIncludeChild, Sequence"),
    ):
        found = defaultdict(dict)
        for row in query_in(sf, f"SELECT {fields} FROM {obj} WHERE ParentProductId IN {{ids}}", bundles):
            found[row["ParentProductId"]][row["Id"]] = row
        for target, product in sorted(bundles.items()):
            if product["outcome"] == "Reuse":
                expected = {row["Id"]: row for row in product["source"].get(source, [])}
            else:
                expected = {rid: row for (kind, rid), row in actual.items()
                            if kind == obj and row.get("ParentProductId") == target}
            got = found[target]
            differences = []
            if expected.keys() != got.keys():
                differences.append({"field": "bundleRecords", "expected": sorted(expected), "actual": sorted(got)})
            for record_id in expected.keys() & got.keys():
                for name, value in expected[record_id].items():
                    if name not in IGNORED and name in got[record_id] and not equivalent(name, value, got[record_id][name]):
                        differences.append({"field": name, "recordId": record_id, "expected": value,
                                            "actual": got[record_id][name]})
            if differences:
                faults.append({"object": obj, "targetId": target, "keys": [], "owners": [product["sourceId"]],
                               "differences": differences})


def probe_runtime(sf, product_id, book_id, model_id, currency, catalog_id, descendants, expected_price, entry_id=None):
    body = {"priceBookId": book_id, "enablePricing": True, "enableQualification": True}
    for key, value in (("currencyCode", currency), ("catalogId", catalog_id), ("productSellingModelId", model_id)):
        if value:
            body[key] = value
    response = sf.request("POST", f"connect/cpq/products/{product_id}", json=body)
    if response.status_code != 200:
        return {"passed": False, "message": f"Product Discovery returned HTTP {response.status_code}"}
    data = response.json()

    def traverse(node):
        if isinstance(node, dict):
            yield node
            for child in node.values():
                yield from traverse(child)
        elif isinstance(node, list):
            for child in node:
                yield from traverse(child)

    # Accept only actual product nodes and a root-level price. IDs echoed in a
    # request context or an HTTP 200 containing business errors aren't proof.
    nodes = list(traverse(data))
    products = {p.get("id") or p.get("productId"): p for p in nodes
                if "prices" in p or "productComponentGroups" in p or "productCode" in p}
    root = data.get("result") or products.get(product_id)
    if not isinstance(root, dict) or (root.get("id") or root.get("productId")) != product_id:
        return {"passed": False, "message": "Product Discovery did not confirm the root product"}
    amounts = [number(row.get(name)) for row in traverse(root.get("prices", []))
               if (not entry_id or row.get("priceBookEntryId") == entry_id)
               for name in ("price", "unitPrice", "listPrice", "priceAmount") if name in row]
    has_errors = any(row.get("isSuccess") is False or row.get("success") is False or row.get("errors")
                     for row in nodes)
    qualified = (root.get("qualificationContext") or {}).get("isQualified") is True
    if has_errors or not qualified or not descendants <= products.keys() or number(expected_price) not in amounts:
        return {"passed": False, "message": "Product Discovery did not confirm the expected bundle and list price"}
    return {"passed": True}
