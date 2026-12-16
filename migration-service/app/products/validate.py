"""Structural, commercial and target-schema validation for a product preview."""
from collections import defaultdict, deque
from dataclasses import dataclass

from app.mappings.rules import picklist_values
from app.migration.values import boolean, number, text

from .discover import CHILD, PARENT, PRODUCT_FLAGS


@dataclass(frozen=True, order=True)
class Issue:
    severity: str
    code: str
    message: str
    product_id: str = ""
    record_id: str = ""


def pending_dependencies(data, selection):
    pending = defaultdict(set, {pid: set(notes) for pid, notes in data.pending.items() if pid in selection.included})
    for pid in sorted(selection.included):
        product = data.products.get(pid, {})
        for field, code in PRODUCT_FLAGS.items():
            if product.get(field) and product[field] not in ("false", "False"):
                pending[pid].add(code)
        if "Percent Of Total" in (product.get("SBQQ__SubscriptionPricing__c"), product.get("SBQQ__PricingMethod__c")):
            pending[pid].add("PERCENT_OF_TOTAL")
        if product.get("SBQQ__ChargeType__c") == "Usage":
            pending[pid].add("USAGE_PRICING")
        for feature in data.features.get(pid, []):
            if feature.get("SBQQ__OptionSelectionMethod__c") == "Dynamic":
                pending[pid].add(f"DYNAMIC_FEATURE_AND_FILTER:{feature['Id']}")
            if feature.get("SBQQ__DiscountSchedule__c"):
                pending[pid].add(f"DISCOUNT_SCHEDULE:{feature['Id']}")
        for option in data.options.get(pid, []):
            if option.get("SBQQ__DiscountSchedule__c"):
                pending[pid].add(f"DISCOUNT_SCHEDULE:{option['Id']}")
            if any(number(option.get(f)) not in (None, 0) for f in
                   ("SBQQ__UnitPrice__c", "SBQQ__Discount__c", "SBQQ__DiscountAmount__c")):
                pending[pid].add(f"OPTION_PRICE_OVERRIDE:{option['Id']}")
            if not quantity_editable(option) and (boolean(option.get("SBQQ__QuantityEditable__c")) or any(
                number(option.get(f)) is not None for f in ("SBQQ__MinQuantity__c", "SBQQ__MaxQuantity__c")
            )):
                pending[pid].add(f"FIXED_COMPONENT_QUANTITY_RESTRICTIONS:{option['Id']}")
    # A bundle inherits each child's pending behavior, even when a child is shared.
    queue = deque(pid for pid, notes in pending.items() if notes)
    while queue:
        child = queue.popleft()
        for parent in selection.parents.get(child, ()):
            old = len(pending[parent])
            pending[parent].update(pending[child])
            if len(pending[parent]) != old:
                queue.append(parent)
    return pending


def validate_structure(data, selection, cycles) -> list[Issue]:
    issues = []

    def issue(code, message, pid, source="", *, severity="blocker"):
        issues.append(Issue(severity, code, message, pid, source))

    for cycle in cycles:
        for pid in set(cycle):
            issue("BUNDLE_CYCLE", "Bundle cycle: " + " -> ".join(cycle), pid)
    for pid in sorted(selection.skipped):
        issue("STRUCTURE_NOT_SELECTED", "The product's structure is outside the selected scope", pid, severity="skip")

    for pid in sorted(selection.included):
        product = data.products.get(pid)
        if not product or not boolean(product.get("IsActive")):
            code = "CHILD_PRODUCT_MISSING" if pid in selection.parents else "PARENT_PRODUCT_MISSING"
            issue(code, "Product is missing or inactive", pid)
            continue
        if product.get("Legacy_CPQ_Product__c"):
            issue("INVALID_SOURCE_PRODUCT", "An existing RCA target cannot be a CPQ source", pid)
        ancestors = data.features.get(pid, [])
        features = {row["Id"]: row for row in ancestors}
        options = defaultdict(list)
        for row in data.options.get(pid, []):
            oid, child, feature = row["Id"], row.get(CHILD), row.get("SBQQ__Feature__c")
            if row.get(PARENT) != pid:
                issue("PARENT_PRODUCT_MISSING", "Option references a different parent", pid, oid)
            if not child:
                issue("CHILD_PRODUCT_MISSING", "Option has no child product", pid, oid)
            if feature and feature not in features:
                issue("INVALID_FEATURE", "Option's feature is missing or belongs to another bundle", pid, oid)
            options[feature].append(row)
            if (product.get("SBQQ__ConfigurationType__c") not in {"Allowed", "Required"}
                    and not boolean(row.get("SBQQ__Selected__c"))):
                issue("STATIC_OPTION_NOT_SUPPORTED", "RCA static bundles require every component to be selected by default",
                      pid, oid)
            validate_option(issue, pid, row)
        for fid, feature in features.items():
            if feature.get(PARENT) != pid:
                issue("INVALID_FEATURE", "Feature references a different parent", pid, fid)
                continue
            method = feature.get("SBQQ__OptionSelectionMethod__c")
            if method and method != "Dynamic":
                issue("SELECTION_METHOD_NOT_MAPPED", f"CPQ selection method {method} is retained in preview only",
                      pid, fid, severity="warning")
            validate_group(issue, pid, feature, options.get(fid, []))
        for fid, members in options.items():
            seen_children = set()
            for row in members:
                child = row.get(CHILD)
                if child and child in seen_children:
                    issue("DUPLICATE_COMPONENT", "The same child appears twice in one component group", pid, row["Id"])
                seen_children.add(child)
    return issues


def quantity_editable(row: dict) -> bool:
    return row.get("SBQQ__Type__c") == "Component" and boolean(row.get("SBQQ__QuantityEditable__c"))


def validate_option(issue, pid, row):
    oid = row["Id"]
    kind = row.get("SBQQ__Type__c")
    if kind not in {"Component", "Accessory", "Related Product"}:
        issue("UNSUPPORTED_OPTION_TYPE", f"No component relationship mapping for {kind!r}", pid, oid)
    names = ("SBQQ__Quantity__c", "SBQQ__MinQuantity__c", "SBQQ__MaxQuantity__c")
    quantity, lower, upper = (number(row.get(f)) for f in names)
    quantity = 1 if quantity is None else quantity
    if (any(text(row.get(f)) is not None and number(row.get(f)) is None for f in names)
            or quantity < 0 or (lower is not None and (lower < 0 or quantity < lower))
            or (upper is not None and (upper < 0 or quantity > upper))):
        issue("INVALID_QUANTITY", "Default quantity must be nonnegative and within its numeric bounds", pid, oid)
    if not quantity_editable(row) and (lower is not None or upper is not None or boolean(row.get("SBQQ__QuantityEditable__c"))):
        issue("FIXED_QUANTITY", "RCA cannot apply editing or quantity bounds to this fixed component",
              pid, oid, severity="warning")
    if boolean(row.get("SBQQ__Required__c")) and not boolean(row.get("SBQQ__Selected__c")):
        issue("REQUIRED_CONFLICT", "A required component is not selected by default", pid, oid)


def validate_group(issue, pid, feature, members):
    fid = feature["Id"]
    names = ("SBQQ__MinOptionCount__c", "SBQQ__MaxOptionCount__c")
    lower, upper = (number(feature.get(f)) for f in names)
    dynamic = feature.get("SBQQ__OptionSelectionMethod__c") == "Dynamic"
    if (any(text(feature.get(f)) is not None and (number(feature[f]) is None or
            number(feature[f]) < 0 or number(feature[f]) % 1) for f in names)
            or (lower is not None and upper is not None and lower > upper)
            or (not dynamic and lower is not None and lower > len(members))):
        issue("INVALID_CARDINALITY", "Feature cardinality is invalid for its available options", pid, fid)
    if upper is not None and sum(boolean(row.get("SBQQ__Selected__c")) or boolean(row.get("SBQQ__Required__c"))
                                 for row in members) > upper:
        issue("REQUIRED_CONFLICT", "Required or default-selected options exceed the feature maximum", pid, fid)


def validate_write(caps, obj, values, *, update=False):
    """Return rejected field names with reasons. Reference values are resolved by the loader."""
    perm = "updateable" if update else "createable"
    meta = caps.object(obj) or {}
    if not meta.get(perm):
        return [f"{obj} is not {perm}"]
    problems = []
    for name, value in values.items():
        field = caps.field(obj, name)
        if not field.get(perm):
            problems.append(f"{obj}.{name} is not {perm}")
        elif field.get("type") in {"picklist", "multipicklist"} and value is not None:
            available = picklist_values(field)
            if (available or field.get("restrictedPicklist")) and value not in available:
                problems.append(f"{obj}.{name} does not allow {value!r}")
        elif isinstance(value, str) and field.get("length") and len(value) > field["length"]:
            problems.append(f"{obj}.{name} exceeds its maximum length of {field['length']}")
        elif field.get("type") in {"double", "currency", "percent", "int", "long"} and value is not None:
            parsed = number(value)
            scale, precision = field.get("scale") or 0, field.get("precision") or 0
            if (parsed is None or (field["type"] in {"int", "long"} and parsed % 1)
                    or (precision and (parsed.adjusted() >= precision - scale
                                       or parsed.normalize().as_tuple().exponent < -scale))):
                problems.append(f"{obj}.{name} cannot hold {value!r} without rounding or overflow")
    if not update:
        for field in meta.get("fields", []):
            name = field["name"]
            if (field.get(perm) and field.get("nillable") is False and not field.get("defaultedOnCreate")
                    and (name not in values or values[name] is None)):
                problems.append(f"{obj}.{name} requires a value")
    return problems


def propagate_blockers(issues, parents):
    """Add one dependency blocker to each upstream bundle that was otherwise valid."""
    failed = {i.product_id for i in issues if i.severity == "blocker" and i.product_id}
    queue = deque(sorted(failed))
    while queue:
        child = queue.popleft()
        for parent in sorted(parents.get(child, ())):
            if parent not in failed:
                failed.add(parent)
                issues.append(Issue("blocker", "DEPENDENCY_FAILED", f"Bundle dependency {child} is blocked", parent))
                queue.append(parent)
    return failed
