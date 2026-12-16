"""Build a deterministic, side-effect-free catalog plan for Phase 43 D1."""
from collections import defaultdict
from dataclasses import dataclass, field

from app.mappings.apply import MappingSet
from app.migration.values import boolean, fmt, number

from . import selling, validate
from .classify import classify
from .discover import CHILD, FEATURE, OPTION, PRODUCT_FIELDS, group_by
from .prices import plan_prices


@dataclass
class Change:
    stage: int
    key: str
    object: str
    source_object: str
    source_id: str
    action: str
    fields: dict
    reason: str
    target_id: str | None = None
    before: dict | None = None
    owners: set[str] = field(default_factory=set)


def ref(key):
    """A reference to the target ID of an earlier plan row."""
    return {"ref": key}


def snapshot(row):
    return {k: v for k, v in row.items() if k != "attributes"}


def optional_number(fields, name, raw):
    value = number(raw)
    if value is not None:
        fields[name] = fmt(value)


def id_match(a, b):
    return bool(a and b and a[:15] == b[:15])


class Plan:
    def __init__(self, caps, data, config, mappings: MappingSet):
        self.data, self.config, self.caps, self.mappings = data, config, caps, mappings
        self.selection = classify(data, config)
        self.order, cycles = self.selection.order()
        self.issues = validate.validate_structure(data, self.selection, cycles)
        self.pending = validate.pending_dependencies(data, self.selection)
        self.changes: dict[str, Change] = {}
        self.existing: dict[str, dict] = {}
        self.products: dict[str, dict] = {}
        self.models: dict[str, dict] = {}
        self.source_details = {}
        self.price_book_targets = {}

    def issue(self, code, message, owner="", record="", *, severity="blocker"):
        self.issues.append(validate.Issue(severity, code, message, owner, record))

    def add(self, stage, key, obj, source_obj, source_id, owner, fields=None, *, existing=None,
            action=None, reason=None):
        action = action or ("reuse" if existing else "create")
        reason = reason or ("Compatible target found" if existing else "No matching target")
        change = self.changes.get(key)
        if change:
            if change.fields != (fields or {}) or change.action != action:
                for pid in change.owners | {owner}:
                    self.issue("TARGET_CONFLICT", f"Conflicting values for {obj} {key}", pid, source_id)
        else:
            change = self.changes[key] = Change(stage, key, obj, source_obj, source_id, action,
                                                 fields or {}, reason, existing["Id"] if existing else None,
                                                 snapshot(existing) if existing else None)
        if owner:
            change.owners.add(owner)
        return change

    def relation(self, pid, field_name):
        row = self.products.get(pid)
        return row.get(field_name) if row else None

    def product_rows(self):
        linked = group_by(self.data.rows("Product2"), "Legacy_CPQ_Product__c")
        target_codes = group_by(self.data.rows("ProductCodeMatches"), "ProductCode")
        for pid in sorted(self.selection.skipped):
            self.add(10, f"product:{pid}", "Product2", "Product2", pid, pid, action="skip",
                     reason="Structure not selected")
        invalid = {i.product_id for i in self.issues if i.severity == "blocker"}
        for pid in self.order:
            source = self.data.products.get(pid)
            if not source or pid in invalid:
                continue
            existing = linked.get(pid, [])
            if len(existing) > 1:
                self.issue("AMBIGUOUS_TARGET", "Multiple products link to this CPQ source", pid)
                continue
            key = f"product:{pid}"
            if existing:
                target = self.existing[pid] = existing[0]
                if not boolean(target.get("IsActive")):
                    self.issue("INACTIVE_TARGET", "The linked RCA product is inactive", pid)
                if (pid in self.selection.parents and target.get("Type") in {"Base", "Set"}):
                    self.issue("INVALID_TARGET_COMPONENT", "The linked RCA product cannot be a bundle child", pid)
                self.add(10, key, "Product2", "Product2", pid, pid, existing=target, reason="Preserve linked RCA product")
                self.products[pid] = {"id": target["Id"]}
                continue
            values = {k: source[k] for k in PRODUCT_FIELDS if source.get(k) not in (None, "")}
            values.update(IsActive=boolean(source["IsActive"]), Legacy_CPQ_Product__c=pid)
            if values.get("ProductCode"):
                values["ProductCode"] = self.config.product_code_prefix + values["ProductCode"]
                if any(r["Id"] != pid and boolean(r["IsActive"]) for r in target_codes.get(values["ProductCode"], [])):
                    self.issue("PRODUCT_CODE_COLLISION", "An active product has the same product code", pid, severity="warning")
            if self.selection.kinds[pid] == "bundle":
                values["Type"] = "Bundle"
            if boolean(source.get("SBQQ__Component__c")):
                values["IsSoldOnlyWithOtherProds"] = True
            notes = []
            values.update(self.mappings.values("product", source, skipped=notes))
            for note in notes:
                self.issue("CUSTOM_MAPPING_SKIPPED", note, pid, severity="warning")
            self.add(10, key, "Product2", "Product2", pid, pid, values)
            self.products[pid] = {"id": ref(key)}

    def selling_models(self, policy_name):
        options = group_by(self.data.rows("ProductSellingModelOption"), "Product2Id")
        by_id = {row["Id"]: row for row in self.data.rows("ProductSellingModel")}
        for pid in sorted(self.products):
            if pid in self.existing:
                defaults = [r for r in options.get(self.existing[pid]["Id"], []) if boolean(r["IsDefault"])]
                if len(defaults) == 1 and defaults[0]["ProductSellingModelId"] in by_id:
                    row = by_id[defaults[0]["ProductSellingModelId"]]
                    if row["Status"] == "Active":
                        model_key = f"model-id:{row['Id']}"
                        model_ref = self.add(20, model_key, "ProductSellingModel", "Product2", pid, pid, existing=row)
                        self.models[pid] = {"id": model_ref.target_id}
                        self.add(30, f"model-option:{pid}", "ProductSellingModelOption", "Product2", pid, pid,
                                 existing=defaults[0], reason="Preserve existing default association")
                        continue
                self.pending[pid].add("EXISTING_SELLING_MODEL_UNVERIFIED")
                self.issue("NO_SELLING_MODEL", "Reused product has no unique active default selling model", pid,
                           severity="warning")
                continue
            try:
                model = selling.resolve(self.data.products[pid])
            except ValueError as exc:
                self.issue("NO_SELLING_MODEL", str(exc), pid)
                continue
            candidates = [row for row in by_id.values() if model.matches(row)]
            active = [row for row in candidates if row["Status"] == "Active"]
            if len(active) > 1 or (not active and candidates):
                self.issue("NO_SELLING_MODEL", "Selling model is ambiguous or only inactive matches exist", pid)
                continue
            policy = None
            if model.kind != "OneTime":
                matches = [r for r in self.data.rows("ProrationPolicy") if r["Name"] == policy_name]
                if len(matches) != 1:
                    self.issue("NO_SELLING_MODEL", f"Expected one proration policy named {policy_name!r}", pid)
                    continue
                policy = matches[0]["Id"]
            row = active[0] if active else None
            key = f"model-id:{row['Id']}" if row else f"model:{model.key}"
            self.add(20, key, "ProductSellingModel", "Product2", pid, pid, {} if row else model.fields(), existing=row)
            model_id = row["Id"] if row else ref(key)
            self.models[pid] = {"id": model_id}
            values = {"Product2Id": self.relation(pid, "id"), "ProductSellingModelId": model_id, "IsDefault": True}
            if policy:
                values["ProrationPolicyId"] = policy
            self.add(30, f"model-option:{pid}", "ProductSellingModelOption", "Product2", pid, pid, values)

    def bundle_rows(self):
        relationships = [r for r in self.data.rows("ProductRelationshipType")
                         if (r["MainProductRoleCat"], r["AssociatedProductRoleCat"]) == ("Bundle", "BundleComponent")]
        for rank, pid in enumerate(self.order):
            if pid not in self.products or self.selection.kinds[pid] != "bundle":
                continue
            features = self.data.features.get(pid, [])
            options = self.data.options.get(pid, [])
            if pid in self.existing:
                parent = self.existing[pid]["Id"]
                self.reuse_bundle(pid, parent, features, options)
                continue
            if options and len(relationships) != 1:
                self.issue("RELATIONSHIP_TYPE_MISSING", "Expected one Bundle to BundleComponent relationship", pid)
                continue
            if options:
                self.add(40, f"relationship:{relationships[0]['Id']}", "ProductRelationshipType", "Product2",
                         pid, pid, existing=relationships[0])
            self.new_bundle(pid, features, options, relationships[0]["Id"] if options else None, rank)

    def reuse_bundle(self, pid, parent, features, options):
        groups = [snapshot(r) for r in self.data.rows("ProductComponentGroup") if r["ParentProductId"] == parent]
        components = [snapshot(r) for r in self.data.rows("ProductRelatedComponent") if r["ParentProductId"] == parent]
        self.source_details[pid].update(existingGroups=groups, existingComponents=components)
        matches = {}
        changed = len(components) != len(options)
        grouped = group_by(options, "SBQQ__Feature__c")
        by_child = group_by(components, "ChildProductId")
        for feature in features:
            fid = feature["Id"]
            if feature.get("SBQQ__OptionSelectionMethod__c") == "Dynamic" and not grouped.get(fid):
                self.add(50, f"group:{fid}", "ProductComponentGroup", FEATURE, fid, pid, action="skip",
                         reason="Dynamic behavior is pending")
                continue
            native = [r for r in groups if r["Code"] == f"CPQ-{fid}"] or [
                r for r in groups if r.get("Name") == feature["Name"]]
            if len(native) != 1:
                changed = True
                continue
            group = native[0]
            matches[fid] = group["Id"]
            self.add(50, f"group:{fid}", "ProductComponentGroup", FEATURE, fid, pid, existing=group)
            changed |= any(number(feature.get(source)) != number(group.get(dest)) for source, dest in (
                ("SBQQ__MinOptionCount__c", "MinBundleComponents"), ("SBQQ__MaxOptionCount__c", "MaxBundleComponents")
            ))
        if grouped.get(None):
            possible = {r.get("ProductComponentGroupId") for option in grouped[None] if option.get(CHILD) in self.existing
                        for r in by_child.get(self.existing[option[CHILD]]["Id"], [])}
            default = [row for row in groups if row["Id"] in possible and row["Id"] not in matches.values()]
            if len(possible) == len(default) == 1:
                matches[None] = default[0]["Id"]
                self.add(50, f"group:{pid}:default", "ProductComponentGroup", "Product2", pid, pid, existing=default[0])
        for option in options:
            child = self.existing.get(option.get(CHILD))
            candidates = by_child.get(child["Id"], []) if child else []
            feature_id = option.get("SBQQ__Feature__c")
            if feature_id in matches:
                candidates = [row for row in candidates if row.get("ProductComponentGroupId") == matches[feature_id]]
            elif feature_id:
                candidates = []
            if len(candidates) != 1:
                changed = True
                continue
            component = candidates[0]
            self.add(60, f"component:{option['Id']}", "ProductRelatedComponent", OPTION, option["Id"], pid,
                     existing=component, reason="Preserve matching existing bundle component")
            qty = number(option.get("SBQQ__Quantity__c"))
            changed |= (number(component.get("Quantity")) != (1 if qty is None else qty)
                        or component.get("QuantityScaleMethod") != (
                            "Proportional" if option.get("SBQQ__Type__c") == "Component" else "Constant"))
            changed |= any(boolean(option.get(source)) != boolean(component.get(dest)) for source, dest in (
                ("SBQQ__Required__c", "IsComponentRequired"), ("SBQQ__Selected__c", "IsDefaultComponent"),
                ("SBQQ__Bundled__c", "DoesBundlePriceIncludeChild")
            ))
        if changed:
            self.pending[pid].add("EXISTING_BUNDLE_STRUCTURE_DIFFERS")
            self.issue("EXISTING_BUNDLE_STRUCTURE_DIFFERS", "Reused bundle keeps its existing components",
                       pid, severity="warning")

    def new_bundle(self, pid, features, options, relationship_id, rank):
        by_feature = group_by(options, "SBQQ__Feature__c")
        parent_id = self.relation(pid, "id")
        source = self.data.products[pid]
        configurable = source.get("SBQQ__ConfigurationType__c") in {"Allowed", "Required"}
        groups = {}
        group_limits = []
        for feature in features:
            fid = feature["Id"]
            dynamic = feature.get("SBQQ__OptionSelectionMethod__c") == "Dynamic"
            if dynamic and not by_feature.get(fid):
                self.add(50, f"group:{fid}", "ProductComponentGroup", FEATURE, fid, pid, action="skip",
                         reason="Dynamic behavior is pending")
                continue
            fields = {"Name": feature["Name"], "Code": f"CPQ-{fid}", "ParentProductId": parent_id}
            optional_number(fields, "Sequence", feature.get("SBQQ__Number__c"))
            limits = {}
            if not dynamic:
                optional_number(limits, "MinBundleComponents", feature.get("SBQQ__MinOptionCount__c"))
                optional_number(limits, "MaxBundleComponents", feature.get("SBQQ__MaxOptionCount__c"))
            key = f"group:{fid}"
            temporarily_selected = any(not boolean(row.get("SBQQ__Selected__c")) for row in by_feature.get(fid, []))
            if configurable and temporarily_selected and limits:
                group_limits.append((fid, key, limits))
            else:
                fields.update(limits)
            self.add(50, key, "ProductComponentGroup", FEATURE, fid, pid, fields)
            groups[fid] = ref(key)
        if by_feature.get(None) or (not features and options):
            key = f"group:{pid}:default"
            self.add(50, key, "ProductComponentGroup", "Product2", pid, pid,
                     {"Name": "Components", "Code": f"CPQ-{pid}-DEFAULT", "ParentProductId": parent_id, "Sequence": 1})
            groups[None] = ref(key)
        component_updates = []
        loaded_components = []
        for row in options:
            oid = row["Id"]
            child = self.relation(row.get(CHILD), "id")
            group = groups.get(row.get("SBQQ__Feature__c") or None)
            if not child or not group:
                continue
            fields = {"ParentProductId": parent_id, "ChildProductId": child, "ProductComponentGroupId": group,
                      "ProductRelationshipTypeId": relationship_id,
                      "QuantityScaleMethod": "Proportional" if row.get("SBQQ__Type__c") == "Component" else "Constant",
                      "IsComponentRequired": boolean(row.get("SBQQ__Required__c")),
                      # New RCA bundles are static until the parent update in
                      # stage 65. Salesforce requires every static component to
                      # be selected during insertion.
                      "IsDefaultComponent": True,
                      "DoesBundlePriceIncludeChild": boolean(row.get("SBQQ__Bundled__c")),
                      "Quantity": fmt(number(row.get("SBQQ__Quantity__c"))) or "1"}
            optional_number(fields, "Sequence", row.get("SBQQ__Number__c"))
            key = f"component:{oid}"
            self.add(60, key, "ProductRelatedComponent", OPTION, oid, pid, fields)
            loaded_components.append(key)
            if configurable:
                update = {}
                if not boolean(row.get("SBQQ__Selected__c")):
                    update["IsDefaultComponent"] = False
                if validate.quantity_editable(row):
                    update["IsQuantityEditable"] = True
                    optional_number(update, "MinQuantity", row.get("SBQQ__MinQuantity__c"))
                    optional_number(update, "MaxQuantity", row.get("SBQQ__MaxQuantity__c"))
                if update:
                    component_updates.append((oid, key, update))
            elif validate.quantity_editable(row):
                self.pending[pid].add(f"STATIC_BUNDLE_QUANTITY_EDITING:{oid}")
                self.issue("FIXED_QUANTITY", "RCA requires a configurable parent for quantity editing",
                           pid, oid, severity="warning")
        configure_key = f"configure:{rank:010d}:{pid}"
        if loaded_components:
            self.add(65, configure_key, "Product2", "Product2", pid, pid,
                     {"Id": parent_id, "ConfigureDuringSale": "Allowed" if configurable else "NotAllowed"},
                     action="update", reason="Apply configuration after components exist")
        elif configurable:
            self.pending[pid].add("NO_STATIC_COMPONENTS")
        for oid, key, fields in component_updates:
            self.add(68, f"component-settings:{oid}", "ProductRelatedComponent", OPTION, oid, pid,
                     {"Id": ref(key), **fields}, action="update",
                     reason="Apply component defaults and quantity settings after the bundle is configurable")
        for fid, key, limits in group_limits:
            self.add(69, f"group-limits:{fid}", "ProductComponentGroup", FEATURE, fid, pid,
                     {"Id": ref(key), **limits}, action="update",
                     reason="Apply group cardinality after final component defaults")

    def catalog_rows(self):
        if not self.products:
            return
        choice = self.config.catalog
        name = choice.name or "Migrated Products"
        rows = [r for r in self.data.rows("ProductCatalog") if
                (id_match(r["Id"], choice.target_id) if choice.target_id else r["Name"].casefold() == name.casefold())]
        if len(rows) > 1 or (rows and rows[0]["CatalogType"] != "Sales") or (not rows and choice.mode != "create"):
            self.issue("CATALOG_MISSING", "Choose one existing Sales catalog, or create a uniquely named Sales catalog")
            return
        row = rows[0] if rows else None
        links = {(r["ProductId"], r["ProductCategoryId"]): r for r in self.data.rows("ProductCategoryProduct")}
        cats = group_by(self.data.rows("ProductCategory"), "Name")
        for pid in sorted(self.products):
            source = self.data.products[pid]
            if boolean(source.get("SBQQ__Component__c")):
                continue
            self.add(70, "catalog", "ProductCatalog", "Product2", pid, pid,
                     {} if row else {"Name": name, "CatalogType": "Sales"}, existing=row)
            family = source.get("Family") or "Other"
            matches = [c for f, rows in cats.items() if f.casefold() == family.casefold() for c in rows
                       if row and c["CatalogId"] == row["Id"] and not c.get("ParentCategoryId")]
            if len(matches) > 1:
                self.issue("AMBIGUOUS_CATEGORY", f"Multiple categories named {family!r} in the target catalog", pid)
                continue
            category = matches[0] if matches else None
            key = f"category:{family.casefold()}"
            fields = {"Name": family, "CatalogId": row["Id"] if row else ref("catalog"), "IsNavigational": True}
            self.add(71, key, "ProductCategory", "Product2", pid, pid, {} if category else fields, existing=category)
            product_id = self.relation(pid, "id")
            existing = links.get((product_id, category["Id"])) if isinstance(product_id, str) and category else None
            fields = {"ProductId": product_id, "ProductCategoryId": category["Id"] if category else ref(key)}
            self.add(72, f"category-link:{pid}", "ProductCategoryProduct", "Product2", pid, pid,
                     {} if existing else fields, existing=existing)

    def complete(self, policy_name):
        for pid in self.selection.included | self.selection.skipped:
            self.source_details[pid] = {
                "product": snapshot(self.data.products.get(pid, {})),
                "features": [snapshot(r) for r in sorted(self.data.features.get(pid, []), key=lambda r: r["Id"])],
                "options": [snapshot(r) for r in sorted(self.data.options.get(pid, []), key=lambda r: r["Id"])],
            }
        self.product_rows()
        self.selling_models(policy_name)
        self.bundle_rows()
        self.catalog_rows()
        plan_prices(self)
        for note in self.mappings.skipped:
            self.issue("CUSTOM_MAPPING_SKIPPED", note, severity="warning")
        for code in self.data.unverified:
            self.issue("DEPENDENCY_CHECK_UNAVAILABLE", f"Could not inspect dependency type {code}", severity="warning")
        for change in self.changes.values():
            if change.action not in {"create", "update"}:
                continue
            fields = {f: v for f, v in change.fields.items() if f != "Id"}
            for problem in validate.validate_write(self.caps, change.object, fields, update=change.action == "update"):
                for pid in change.owners or {""}:
                    self.issue("FIELD_NOT_WRITABLE", problem, pid, change.source_id)
        self.failed = validate.propagate_blockers(self.issues, self.selection.parents)
        for pid in sorted(self.selection.included):
            if f"product:{pid}" not in self.changes:
                self.add(10, f"product:{pid}", "Product2", "Product2", pid, pid, action="skip",
                         reason="Product is blocked")
        if not self.selection.included and not self.selection.skipped:
            self.issue("NO_PRODUCTS", "No CPQ-managed products were selected")
        # Include dependencies discovered during target resolution in upstream readiness.
        for pid in reversed(self.order):
            for parent in self.selection.parents.get(pid, ()):
                self.pending[parent].update(self.pending[pid])
        return self
