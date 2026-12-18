"""Phase 43b catalog spike. Run with migration-service's Python environment.

The default command describes the org and probes API availability. Use --write
for disposable catalog data. The script prints a unique run marker before the
first write. If interrupted, use --cleanup with that exact marker once its
Bulk API jobs have reached a terminal state.
"""

import argparse
import json
import re
import sys
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "migration-service"))

from app.core.config import get_settings  # noqa: E402
from app.sf import rest  # noqa: E402
from app.sf.auth import SalesforceClient  # noqa: E402
from app.sf.bulk import BulkClient  # noqa: E402


FIELDS = {
    "Product2": "Name ProductCode Type IsActive ConfigureDuringSale IsSoldOnlyWithOtherProds",
    "ProductSellingModelOption": "Product2Id ProductSellingModelId IsDefault ProrationPolicyId",
    "ProductComponentGroup": "Name Code ParentProductId Sequence MinBundleComponents MaxBundleComponents",
    "ProductRelatedComponent": (
        "ParentProductId ChildProductId ProductRelationshipTypeId ProductComponentGroupId "
        "Quantity MinQuantity MaxQuantity QuantityScaleMethod Sequence "
        "IsComponentRequired IsDefaultComponent DoesBundlePriceIncludeChild IsQuantityEditable"
    ),
    "ProductCategoryProduct": "ProductId ProductCategoryId",
    "PricebookEntry": "Product2Id Pricebook2Id ProductSellingModelId CurrencyIsoCode UnitPrice IsActive UseStandardPrice",
}


def report(**evidence):
    print(json.dumps(evidence, sort_keys=True), flush=True)


def only(sf, soql):
    rows = rest.query(sf, soql)
    if len(rows) != 1:
        raise RuntimeError(f"Expected one match, got {len(rows)}: {soql}")
    return rows[0]


def describe(sf):
    for obj, names in FIELDS.items():
        description = rest.describe(sf, obj)
        fields = {f["name"]: f for f in description["fields"]} if description else {}
        absent = set(names.split()) - fields.keys()
        if absent:
            raise RuntimeError(f"{obj} missing fields: {sorted(absent)}")
        report(object=obj, fields={
            name: {key: fields[name][key] for key in ("createable", "updateable", "nillable")}
            for name in names.split()
        })
    for path in ("actions/standard/refreshDecisionTable", "connect/pcm/index/snapshots"):
        response = sf.request("GET", path)
        report(api_probe=path, status=response.status_code)


def insert(sf, obj, rows, *, bulk=True):
    if bulk:
        try:
            result = BulkClient(sf).ingest(
                obj, "insert", rows, on_started=lambda job_id: report(object=obj, bulk_job=job_id)
            )
        except RuntimeError as error:
            # An explicit job-creation rejection guarantees there is no ingest to replay.
            message = str(error)
            if "POST " not in message or "/jobs/ingest:" not in message or not any(
                code in message for code in ("InvalidEntity", "INVALID_TYPE", "not supported")
            ):
                raise
            report(object=obj, bulk_unsupported=message)
        else:
            if result.failed or result.unprocessed or len(result.successful) != len(rows):
                raise RuntimeError(f"{obj} ingest {result.job_id}: {result.failed}, {result.unprocessed}")
            report(object=obj, transport="bulk", created=len(rows))
            return [row["sf__Id"] for row in result.successful]
    ids = rest.create_records(sf, obj, rows)
    report(object=obj, transport="collections", created=len(ids))
    return ids


def patch(sf, obj, rows):
    results = rest.patch_records(sf, obj, rows)
    if len(results) != len(rows) or any(not result["success"] for result in results):
        raise RuntimeError(f"{obj} update failed: {results}")


def check_pricebook(sf, book, standard, product, model, currency):
    fields = {"Product2Id": product, "ProductSellingModelId": model, "CurrencyIsoCode": currency,
              "UnitPrice": 25, "IsActive": True}
    custom = {"Pricebook2Id": book, **fields}
    response = sf.request("POST", "sobjects/PricebookEntry", json=custom)
    report(custom_without_standard=response.status_code, result=response.json())
    if response.status_code != 201:
        if response.status_code != 400 or not any(
            row.get("errorCode") == "STANDARD_PRICE_NOT_DEFINED" for row in response.json()
        ):
            raise RuntimeError("Unexpected custom price book entry response")
        insert(sf, "PricebookEntry", [{"Pricebook2Id": standard, **fields}])
        entry = insert(sf, "PricebookEntry", [custom])[0]
    else:
        entry = response.json()["id"]
    saved = only(sf, f"SELECT ProductSellingModelId, UnitPrice FROM PricebookEntry WHERE Id = '{entry}'")
    if saved["ProductSellingModelId"] != model or saved["UnitPrice"] != fields["UnitPrice"]:
        raise RuntimeError("Custom price book entry differs from the planned model or price")


def run(sf, tag, *, proven_inserts):
    standard = only(sf, "SELECT Id, IsActive FROM Pricebook2 WHERE IsStandard = true")
    if not standard["IsActive"]:
        raise RuntimeError("Standard Price Book must be active")
    model = only(sf, "SELECT Id FROM ProductSellingModel WHERE SellingModelType = 'OneTime' AND Status = 'Active'")["Id"]
    relation = only(sf, "SELECT Id FROM ProductRelationshipType WHERE MainProductRoleCat = 'Bundle' "
                        "AND AssociatedProductRoleCat = 'BundleComponent'")["Id"]
    currency = only(sf, "SELECT IsoCode FROM CurrencyType WHERE IsCorporate = true")["IsoCode"]
    codes = {role: f"{tag}-{role}" for role in ("ROOT", "MID", "LEAF", "SHARED", "SECOND")}
    bundles = ("ROOT", "MID", "LEAF", "SECOND")
    insert(sf, "Product2", [
        {"Name": code, "ProductCode": code, "IsActive": True, "Type": "Bundle" if role in bundles else None}
        for role, code in codes.items()
    ], bulk=proven_inserts)
    products = {row["ProductCode"]: row["Id"] for row in rest.query(
        sf, f"SELECT Id, ProductCode FROM Product2 WHERE ProductCode LIKE '{tag}-%'"
    )}
    if set(products) != set(codes.values()):
        raise RuntimeError("Spike Product2 records did not reconcile")
    ids = {role: products[code] for role, code in codes.items()}
    insert(sf, "ProductSellingModelOption", [
        {"Product2Id": pid, "ProductSellingModelId": model, "IsDefault": True} for pid in ids.values()
    ], bulk=proven_inserts)
    insert(sf, "ProductComponentGroup", [
        {"Name": codes[role], "Code": codes[role], "ParentProductId": ids[role], "Sequence": 1,
         "MinBundleComponents": 1, "MaxBundleComponents": 1}
        for role in bundles
    ], bulk=proven_inserts)
    groups = rest.query(sf, f"SELECT Id, ParentProductId, MinBundleComponents, MaxBundleComponents "
                            f"FROM ProductComponentGroup WHERE Code LIKE '{tag}-%'")
    if len(groups) != len(bundles) or any(
        row["MinBundleComponents"] != 1 or row["MaxBundleComponents"] != 1 for row in groups
    ):
        raise RuntimeError("Component group cardinality did not reconcile")
    by_parent = {row["ParentProductId"]: row["Id"] for row in groups}
    edges = [(ids[parent], ids[child]) for parent, child in
             (("ROOT", "MID"), ("MID", "LEAF"), ("LEAF", "SHARED"), ("SECOND", "SHARED"))]
    insert(sf, "ProductRelatedComponent", [
        {"ParentProductId": parent, "ChildProductId": child, "ProductRelationshipTypeId": relation,
         "ProductComponentGroupId": by_parent[parent], "Quantity": 1,
         "QuantityScaleMethod": "Proportional", "Sequence": 1, "IsComponentRequired": True,
         "IsDefaultComponent": True, "DoesBundlePriceIncludeChild": False}
        for parent, child in edges
    ])
    # Convert the top-level bundle before converting its children.
    for role in bundles:
        patch(sf, "Product2", [{"Id": ids[role], "ConfigureDuringSale": "Allowed"}])
    component_filter = f"ParentProduct.ProductCode LIKE '{tag}-%'"
    components = rest.query(
        sf, f"SELECT Id, ParentProductId, ChildProductId FROM ProductRelatedComponent WHERE {component_filter}"
    )
    if sorted(edges) != sorted((row["ParentProductId"], row["ChildProductId"]) for row in components):
        raise RuntimeError("Nested and shared child edges did not reconcile")
    patch(sf, "ProductRelatedComponent", [
        {"Id": row["Id"], "IsQuantityEditable": True, "MinQuantity": 1, "MaxQuantity": 3} for row in components
    ])
    verified = rest.query(sf, f"SELECT IsQuantityEditable, MinQuantity, MaxQuantity "
                              f"FROM ProductRelatedComponent WHERE {component_filter}")
    if len(verified) != len(edges) or any(
        not row["IsQuantityEditable"] or row["MinQuantity"] != 1 or row["MaxQuantity"] != 3 for row in verified
    ):
        raise RuntimeError("Component quantity bounds did not reconcile")
    report(nested_levels=3, shared_child_parent_count=2, editable_components=len(components))

    catalog = insert(sf, "ProductCatalog", [{"Name": tag, "CatalogType": "Sales"}])[0]
    category = insert(sf, "ProductCategory", [{"Name": tag, "CatalogId": catalog, "IsNavigational": True}])[0]
    insert(sf, "ProductCategoryProduct", [{"ProductId": ids["ROOT"], "ProductCategoryId": category}])
    book = insert(sf, "Pricebook2", [{"Name": tag, "IsActive": True}])[0]
    check_pricebook(sf, book, standard["Id"], ids["ROOT"], model, currency)
    insert(sf, "PricebookEntry", [
        {"Pricebook2Id": standard["Id"], "Product2Id": ids[role], "ProductSellingModelId": model,
         "CurrencyIsoCode": currency, "UnitPrice": 10, "IsActive": True}
        for role in ids if role != "ROOT"
    ])
    runtime_details(sf, ids, standard["Id"], catalog, currency)


def runtime_details(sf, ids, standard, catalog, currency):
    response = sf.request("GET", f"connect/pcm/products/{ids['ROOT']}")
    response.raise_for_status()
    body = response.json()
    # Require the descendant IDs to be visible to the catalog API as well as to SOQL.
    encoded = json.dumps(body)
    present = {role: pid in encoded for role, pid in ids.items() if role != "SECOND"}
    report(product_details_status=response.status_code, visible_in_bundle=present)
    if not all(present.values()):
        raise RuntimeError("Product Details did not return the expected bundle descendants")
    response = sf.request("POST", f"connect/cpq/products/{ids['ROOT']}", json={
        "priceBookId": standard, "catalogId": catalog, "currencyCode": currency,
        "enablePricing": False, "enableQualification": False,
    })
    report(discovery_status=response.status_code, response=response.text[:1000] if response.is_error else None)
    response.raise_for_status()
    bundle = json.dumps(response.json())
    present = {role: pid in bundle for role, pid in ids.items() if role != "SECOND"}
    report(discovery_bundle=present)
    if not all(present.values()):
        raise RuntimeError("Product Discovery did not return the expected bundle descendants")


def cleanup(sf, tag):
    products = f"ProductCode LIKE '{tag}-%'"
    owned = {row["Id"] for row in rest.query(sf, f"SELECT Id FROM Product2 WHERE {products}")}
    product_ids = ",".join(f"'{pid}'" for pid in sorted(owned)) or "null"
    obj_filters = [
        ("ProductCategoryProduct", f"ProductId IN ({product_ids}) AND ProductCategory.Name = '{tag}'"),
        ("PricebookEntry", f"Product2Id IN ({product_ids})"),
        ("ProductRelatedComponent", f"ParentProductId IN ({product_ids}) AND ChildProductId IN ({product_ids})"),
        ("ProductComponentGroup", f"ParentProductId IN ({product_ids}) AND Code LIKE '{tag}-%'"),
        ("ProductSellingModelOption", f"Product2Id IN ({product_ids})"),
        ("ProductCategory", f"Name = '{tag}' AND Catalog.Name = '{tag}'"),
        ("ProductCatalog", f"Name = '{tag}'"),
        ("Pricebook2", f"Name = '{tag}' AND IsStandard = false"),
        ("Product2", products),
    ]
    for obj, condition in obj_filters:
        fields = "Id, Pricebook2.IsStandard" if obj == "PricebookEntry" else "Id"
        rows = rest.query(sf, f"SELECT {fields} FROM {obj} WHERE {condition}")
        if obj == "PricebookEntry":
            rows.sort(key=lambda row: row["Pricebook2"]["IsStandard"])
        for row in rows:
            response = sf.request("DELETE", f"sobjects/{obj}/{row['Id']}")
            if response.status_code != 204:
                raise RuntimeError(f"Cleanup {obj} {row['Id']}: {response.status_code} {response.text}")
        if rest.query(sf, f"SELECT Id FROM {obj} WHERE {condition} LIMIT 1"):
            raise RuntimeError(f"Cleanup verification failed for {obj}, run {tag}")
        if rows:
            report(cleanup_object=obj, deleted=len(rows))
    report(cleanup_complete=tag)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true", help="create and clean up disposable RCA records")
    mode.add_argument("--cleanup", metavar="RUN_MARKER", help="clean up one interrupted spike")
    parser.add_argument("--skip-proven-bulk", action="store_true",
                        help="use Collections for Product2, ProductSellingModelOption and ProductComponentGroup")
    args = parser.parse_args()
    if args.cleanup and not re.fullmatch(r"MIGP-SPIKE-[A-F0-9]{10}", args.cleanup):
        parser.error("--cleanup requires the exact MIGP-SPIKE run marker")
    sf = SalesforceClient()
    with sf.http:
        org = sf.auth.token().org_id
        expected = get_settings().expected_org_id
        if not expected or not org or org[:15] != expected[:15]:
            raise RuntimeError(f"Unexpected org: {org}")
        report(org=org)
        if args.cleanup:
            cleanup(sf, args.cleanup)
            return
        describe(sf)
        if args.write:
            tag = f"MIGP-SPIKE-{uuid4().hex[:10].upper()}"
            report(run_marker=tag)
            try:
                run(sf, tag, proven_inserts=not args.skip_proven_bulk)
            finally:
                cleanup(sf, tag)


if __name__ == "__main__":
    main()
