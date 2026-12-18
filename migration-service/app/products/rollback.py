"""Compensate a product batch using its approved plan and durable ownership ledger."""
from collections import defaultdict
import json

from app.contracts.soql import query_in
from app.migration.extract import CapabilityCache

from .ledger import FIELDS, OBJECT, MutationRejected, subrequest
from .load import resolve, target_rows
from .verify import equivalent

REFERENCES = {
    "Product2": (
        ("QuoteLineItem", "Product2Id"), ("OrderItem", "Product2Id"), ("Asset", "Product2Id"),
        ("Product2", "Legacy_CPQ_Product__c"),
        ("OpportunityLineItem", "Product2Id"), ("SBQQ__QuoteLine__c", "SBQQ__Product__c"),
        ("PricebookEntry", "Product2Id"), ("ProductSellingModelOption", "Product2Id"),
        ("ProductComponentGroup", "ParentProductId"), ("ProductRelatedComponent", "ParentProductId"),
        ("ProductRelatedComponent", "ChildProductId"), ("ProductCategoryProduct", "ProductId"),
        ("SBQQ__ProductOption__c", "SBQQ__ConfiguredSKU__c"), ("SBQQ__ProductOption__c", "SBQQ__OptionalSKU__c"),
        ("ProductQualification", "ProductId"), ("ProductQualification", "RootProductId"),
        ("ProductQualification", "ParentProductId"),
    ),
    "PricebookEntry": (("QuoteLineItem", "PricebookEntryId"), ("OrderItem", "PricebookEntryId"),
                       ("OpportunityLineItem", "PricebookEntryId")),
    "Pricebook2": (("PricebookEntry", "Pricebook2Id"), ("Quote", "Pricebook2Id"),
                   ("Opportunity", "Pricebook2Id"), ("Order", "Pricebook2Id"), ("SBQQ__Quote__c", "SBQQ__PriceBook__c")),
    "ProductSellingModel": (("ProductSellingModelOption", "ProductSellingModelId"),
                            ("PricebookEntry", "ProductSellingModelId"), ("ProductRelatedComponent", "ParentSellingModelId"),
                            ("ProductRelatedComponent", "ChildSellingModelId"), ("QuoteLineItem", "ProductSellingModelId"),
                            ("OrderItem", "ProductSellingModelId"), ("Asset", "ProductSellingModelId")),
    "ProductCatalog": (("ProductCategory", "CatalogId"),),
    "ProductCategory": (("ProductCategory", "ParentCategoryId"), ("ProductCategoryProduct", "ProductCategoryId")),
    "ProductComponentGroup": (("ProductComponentGroup", "ParentGroupId"),
                              ("ProductRelatedComponent", "ProductComponentGroupId")),
    "ProductRelatedComponent": (("QuoteLineRelationship", "ProductRelatedComponentId"),
                                 ("OrderItemRelationship", "ProductRelatedComponentId")),
}
MANDATORY_PRODUCT_GUARDS = {("QuoteLineItem", "Product2Id"), ("OrderItem", "Product2Id"), ("Asset", "Product2Id")}


def rollback(sf, ledger, loader):
    """Resume unfinished ingests before compensating confirmed success rows."""
    loader.recover_bulk()
    operations = [(change, ledger.get(change)) for change in loader.changes.values()]
    operations = [(change, row) for change, row in operations if row]
    ids = {change["key"]: row["Target_Id__c"] for change, row in operations if row["Target_Id__c"]}
    created = {row["Target_Id__c"]: (change, row) for change, row in operations if change["action"] == "create"}
    active = {rid for rid, (_, row) in created.items() if row["Action__c"] == "Created"}
    if None in created:
        raise RuntimeError("Created ledger row has no target ID")
    protected = external_references(sf, ledger.batch_id, created, active)
    current, parents = read_rollback_state(sf, operations, ids, created)
    modified = changed_creates(current, operations, ids, active)
    protected.update({rid: "Target fields changed since migration" for rid in modified if rid not in protected})
    removed, retained, errors = [], [], []

    def protect_dependencies():
        # A protected bundle or product keeps its owned supporting rows.
        product_owners = {created[rid][0]["source_id"] for rid in protected if rid in active
                          and created[rid][0]["object"] == "Product2"}
        for rid in active:
            change, _ = created[rid]
            if product_owners.intersection(change["owners"]):
                protected.setdefault(rid, "Supports a product retained by rollback")
        queue = list(protected)
        while queue:
            rid = queue.pop()
            for parent in parents.get(rid, ()):
                if parent not in protected:
                    protected[parent] = "Referenced by a record retained by rollback"
                    queue.append(parent)

    protect_dependencies()
    # Created records follow write dependencies in reverse. An update to a
    # batch-owned object is compensated by removing that object, not by reverting
    # configuration while its dependent components still exist.
    for change, row in sorted(operations, key=lambda pair: (pair[0]["stage"], pair[0]["key"]), reverse=True):
        action, target, obj = row["Action__c"], row["Target_Id__c"], change["object"]
        if action in {"Reused", "Skipped", "Rolled Back"} or (action == "Updated" and target in created):
            continue
        if target in protected:
            retained.append({"key": change["key"], "object": obj, "targetId": target, "reason": protected[target]})
            continue
        try:
            call = None
            if action == "Updated":
                before = json.loads(row["Before_Values__c"])
                values = resolve(change["fields"], ids)
                saved = current.get((obj, target))
                if not saved or any(not equivalent(name, values[name], saved.get(name)) for name in before):
                    raise MutationRejected("Current values differ from this batch's update")
                call = subrequest(sf, "PATCH", f"{obj}/{target}", "target", before)
            elif action == "Created" and (obj, target) in current:
                call = subrequest(sf, "DELETE", f"{obj}/{target}", "target")
            ledger.rolled_back(row, call)
            removed.append({"key": change["key"], "object": obj, "targetId": target, "action": action})
        except MutationRejected as exc:
            errors.append({"key": change["key"], "object": obj, "targetId": target, "message": str(exc)})
            protected[target] = "Salesforce rejected the rollback"
            protect_dependencies()

    for change, row in operations:
        target = row["Target_Id__c"]
        if row["Action__c"] == "Updated" and target in created and created[target][1]["Action__c"] == "Rolled Back":
            ledger.rolled_back(row)
    deleted_by_object = defaultdict(set)
    for obj, target in ((change["object"], row["Target_Id__c"]) for change, row in operations
                        if change["action"] == "create" and row["Action__c"] == "Rolled Back"):
        deleted_by_object[obj].add(target)
    for obj, targets in deleted_by_object.items():
        for row in target_rows(sf, obj, targets, ()):
            errors.append({"key": created[row["Id"]][0]["key"], "object": obj, "targetId": row["Id"],
                           "message": "The record is still visible after deletion"})
    for change, row in operations:
        target, obj = row["Target_Id__c"], change["object"]
        if change["action"] != "update" or row["Action__c"] != "Rolled Back" or target in created:
            continue
        before = json.loads(row["Before_Values__c"])
        saved = target_rows(sf, obj, [target], before)
        if not saved or any(not equivalent(k, v, saved[0].get(k)) for k, v in before.items()):
            errors.append({"key": change["key"], "object": obj, "targetId": target,
                           "message": "Read-back did not confirm the restored field values"})
    return {"removedOrRestored": removed, "retained": retained, "errors": errors,
            "complete": not retained and not errors, "refreshPending": bool(removed)}


def external_references(sf, batch_id, created, active):
    if not active:
        return {}
    protected = {}
    records = query_in(sf, f"SELECT {FIELDS} FROM {OBJECT} WHERE Target_Id__c IN {{ids}}", active)
    for row in records:
        if row["Migration_Batch__c"] != batch_id and row["Action__c"] in {"Reused", "Created", "Updated"}:
            protected[row["Target_Id__c"]] = "Referenced by another migration batch"
    by_object = defaultdict(set)
    for rid in active:
        by_object[created[rid][0]["object"]].add(rid)
    caps = CapabilityCache(sf)
    for obj, ids in by_object.items():
        relationships = set(REFERENCES.get(obj, ()))
        # Include enumerable custom lookups as well as standard transactional guards.
        for relation in (caps.object(obj) or {}).get("childRelationships", []):
            child, field = relation.get("childSObject"), relation.get("field")
            if child and field and child.endswith("__c") and not child.startswith("Migration_"):
                relationships.add((child, field))
        for child, field in sorted(relationships):
            if not caps.readable(child, ["Id", field]):
                if (child, field) in MANDATORY_PRODUCT_GUARDS:
                    protected.update({rid: f"Cannot check usage in {child}" for rid in ids})
                continue
            rows = query_in(sf, f"SELECT Id, {field} FROM {child} WHERE {field} IN {{ids}}", ids)
            for row in rows:
                if row["Id"] not in active:
                    protected[row[field]] = f"Referenced by existing {child} {row['Id']}"
    return protected


def read_rollback_state(sf, operations, ids, created):
    fields, parents = defaultdict(lambda: defaultdict(set)), defaultdict(set)
    for change, row in operations:
        if row["Action__c"] not in {"Created", "Updated"}:
            continue
        obj, rid = change["object"], row["Target_Id__c"]
        resolved = resolve(change["fields"], ids)
        fields[obj][rid].update(resolved.keys() - {"Id"})
        parents[rid].update(v for name, v in resolved.items() if name != "Id" and isinstance(v, str) and v in created)
    current = {}
    for obj, wanted in fields.items():
        columns = set().union(*wanted.values())
        for row in target_rows(sf, obj, wanted, columns):
            current[obj, row["Id"]] = row
    return current, parents


def changed_creates(current, operations, ids, active):
    expected = defaultdict(dict)
    for change, row in sorted(operations, key=lambda pair: (pair[0]["stage"], pair[0]["key"])):
        rid = row["Target_Id__c"]
        if rid in active and row["Action__c"] in {"Created", "Updated"}:
            expected[(change["object"], rid)].update({k: v for k, v in resolve(change["fields"], ids).items() if k != "Id"})
    return {rid for (obj, rid), fields in expected.items() if (obj, rid) in current
            and any(not equivalent(k, v, current[obj, rid].get(k)) for k, v in fields.items())}
