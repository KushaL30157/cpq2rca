"""Read source products, their dependency closure and candidate RCA catalog records."""
from collections import defaultdict
from dataclasses import dataclass, field

from app.contracts.soql import query_in
from app.mappings.apply import MappingSet
from app.migration.extract import CapabilityCache
from app.sf import rest
from app.sf.bulk import BulkClient

from .config import ProductConfig

FEATURE = "SBQQ__ProductFeature__c"
OPTION = "SBQQ__ProductOption__c"
PARENT = "SBQQ__ConfiguredSKU__c"
CHILD = "SBQQ__OptionalSKU__c"
PRODUCT_FIELDS = (
    "Name", "ProductCode", "Description", "Family", "IsActive", "StockKeepingUnit",
    "QuantityUnitOfMeasure", "CurrencyIsoCode",
)
PRODUCT_FLAGS = {
    "SBQQ__HasConfigurationAttributes__c": "CONFIGURATION_ATTRIBUTES",
    "SBQQ__DiscountSchedule__c": "DISCOUNT_SCHEDULE",
    "SBQQ__TermDiscountSchedule__c": "DISCOUNT_SCHEDULE",
    "SBQQ__CostSchedule__c": "DISCOUNT_SCHEDULE",
    "SBQQ__CustomConfigurationPage__c": "CUSTOM_CONFIGURATION",
    "SBQQ__CustomConfigurationRequired__c": "CUSTOM_CONFIGURATION",
    "SBQQ__ExternallyConfigurable__c": "CUSTOM_CONFIGURATION",
}
SOURCE_FIELDS = (
    *PRODUCT_FIELDS, "Legacy_CPQ_Product__c", "SBQQ__ConfigurationType__c", "SBQQ__Component__c",
    "SBQQ__SubscriptionType__c", "SBQQ__SubscriptionPricing__c", "SBQQ__SubscriptionTerm__c",
    "SBQQ__PricingMethod__c", "SBQQ__ChargeType__c", *PRODUCT_FLAGS,
)
FEATURE_FIELDS = ("Name", PARENT, "SBQQ__Number__c", "SBQQ__MinOptionCount__c", "SBQQ__MaxOptionCount__c",
                  "SBQQ__OptionSelectionMethod__c", "SBQQ__DiscountSchedule__c")
OPTION_FIELDS = (
    PARENT, CHILD, "SBQQ__Feature__c", "SBQQ__Number__c", "SBQQ__Quantity__c",
    "SBQQ__MinQuantity__c", "SBQQ__MaxQuantity__c", "SBQQ__Required__c", "SBQQ__Selected__c",
    "SBQQ__QuantityEditable__c", "SBQQ__Type__c", "SBQQ__Bundled__c", "SBQQ__DiscountSchedule__c",
    "SBQQ__UnitPrice__c", "SBQQ__Discount__c", "SBQQ__DiscountAmount__c",
)
ENTRY_FIELDS = ("Product2Id", "Pricebook2Id", "ProductSellingModelId", "CurrencyIsoCode",
                "UnitPrice", "IsActive", "UseStandardPrice")
DEPENDENCIES = (
    ("SBQQ__ConfigurationAttribute__c", "SBQQ__Product__c", "CONFIGURATION_ATTRIBUTES"),
    ("SBQQ__ConfigurationRule__c", "SBQQ__Product__c", "PRODUCT_RULE"),
    ("SBQQ__OptionConstraint__c", PARENT, "OPTION_CONSTRAINT"),
    ("SBQQ__PriceRule__c", "SBQQ__Product__c", "PRICE_RULE"),
    ("SBQQ__Dimension__c", "SBQQ__Product__c", "MDQ_RAMP"),
    ("SBQQ__BlockPrice__c", "SBQQ__Product__c", "BLOCK_PRICE"),
    ("SBQQ__ContractedPrice__c", "SBQQ__Product__c", "CONTRACTED_PRICE"),
    ("ProductQualification", "ProductId", "PRODUCT_QUALIFICATION"),
    ("ProductQualification", "RootProductId", "PRODUCT_QUALIFICATION"),
    ("ProductQualification", "ParentProductId", "PRODUCT_QUALIFICATION"),
)


@dataclass
class Inventory:
    selected: set[str] = field(default_factory=set)
    products: dict[str, dict] = field(default_factory=dict)
    features: dict[str, list[dict]] = field(default_factory=dict)
    options: dict[str, list[dict]] = field(default_factory=dict)
    pending: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))
    unverified: set[str] = field(default_factory=set)
    source_entries: list[dict] = field(default_factory=list)
    targets: dict[str, list[dict]] = field(default_factory=dict)
    query_jobs: list[str] = field(default_factory=list)

    def rows(self, obj: str) -> list[dict]:
        return self.targets.get(obj, [])


def field_list(caps, obj, required, optional=()):
    mandatory = sorted({"Id", *required})
    if not caps.readable(obj, mandatory):
        raise ValueError(f"{obj} is missing readable fields required by product discovery: {', '.join(mandatory)}")
    available = {f for f in optional if caps.field(obj, f)}
    return ", ".join([*mandatory, *sorted(available - set(mandatory))])


def read(caps, obj, required, optional=(), *, key=None, ids=None, where=None):
    fields = field_list(caps, obj, required, optional)
    select = f"SELECT {fields} FROM {obj}"
    if key:
        template = select + f" WHERE {key} IN {{ids}}" + (f" AND {where}" if where else "")
        return query_in(caps.client, template, ids)
    return rest.query(caps.client, select + (f" WHERE {where}" if where else ""))


def group_by(rows, name):
    grouped = defaultdict(list)
    for row in rows:
        grouped[row.get(name)].append(row)
    return dict(grouped)


def discover(caps: CapabilityCache, config: ProductConfig, mappings: MappingSet, bulk: BulkClient) -> Inventory:
    result = Inventory()
    product_fields = field_list(
        caps, "Product2", ("Name", "IsActive", "Legacy_CPQ_Product__c", "SBQQ__SubscriptionType__c",
                           "SBQQ__SubscriptionPricing__c", "SBQQ__SubscriptionTerm__c", "SBQQ__Component__c",
                           "SBQQ__ConfigurationType__c"),
        (*SOURCE_FIELDS, *mappings.source_fields("Product2")),
    )
    source_query = f"SELECT {product_fields} FROM Product2"
    if config.selection == "all":
        rows, job_id = bulk.query(source_query + " WHERE IsActive = true AND SBQQ__SubscriptionType__c != null "
                                                 "AND Legacy_CPQ_Product__c = null")
        result.query_jobs.append(job_id)
        result.selected = {row["Id"] for row in rows}
    else:
        rows = query_in(caps.client, source_query + " WHERE Id IN {ids}", config.product_ids)
        fetched_ids = {row["Id"][:15]: row["Id"] for row in rows}
        result.selected = {fetched_ids.get(pid[:15], pid) for pid in config.product_ids}
    result.products.update((row["Id"], row) for row in rows)

    seen, frontier = set(), set(result.products)
    while frontier:
        seen.update(frontier)
        for obj, required, optional, table in (
            (FEATURE, FEATURE_FIELDS[:-1], FEATURE_FIELDS, result.features),
            (OPTION, OPTION_FIELDS[:-4], OPTION_FIELDS, result.options),
        ):
            table.update(group_by(read(caps, obj, required, optional, key=PARENT, ids=frontier), PARENT))
        children = {option.get(CHILD) for pid in frontier for option in result.options.get(pid, [])}
        unknown = children - result.products.keys() - {None, ""}
        result.products.update(
            (row["Id"], row) for row in query_in(caps.client, source_query + " WHERE Id IN {ids}", unknown)
        )
        frontier = children & result.products.keys() - seen

    discover_dependencies(caps, result)
    discover_targets(caps, config, result)
    return result


def discover_dependencies(caps, result):
    ids = result.products.keys()
    features = {row["Id"]: row[PARENT] for rows in result.features.values() for row in rows}
    for obj, reference, code in (*DEPENDENCIES,
                                 ("SBQQ__ConfigurationRule__c", "SBQQ__ProductFeature__c", "PRODUCT_RULE"),
                                 ("SBQQ__ConfigurationAttribute__c", "SBQQ__Feature__c", "CONFIGURATION_ATTRIBUTES")):
        if not caps.readable(obj, ["Id", reference]):
            result.unverified.add(code)
            continue
        by_feature = reference in {"SBQQ__ProductFeature__c", "SBQQ__Feature__c"}
        for row in read(caps, obj, (reference,), key=reference, ids=features if by_feature else ids):
            pid = features[row[reference]] if by_feature else row[reference]
            result.pending[pid].add(f"{code}:{row['Id']}")
    for obj, code, where in (
        ("SBQQ__CustomScript__c", "CUSTOM_SCRIPT_OR_PLUGIN", None),
        ("SBQQ__ProductRule__c", "QUOTE_PRODUCT_RULE", "SBQQ__Scope__c = 'Quote' AND SBQQ__Active__c = true"),
        ("SBQQ__PriceRule__c", "UNSCOPED_PRICE_RULE", "SBQQ__Product__c = null AND SBQQ__Active__c = true"),
        ("SBQQ__ContractedPrice__c", "FILTERED_CONTRACTED_PRICE", "SBQQ__Product__c = null AND SBQQ__FilterField__c != null"),
    ):
        if not caps.readable(obj, ["Id"]):
            result.unverified.add(code)
            continue
        rows = read(caps, obj, (), where=where)
        for pid in ids:
            result.pending[pid].update(f"{code}:{row['Id']}" for row in rows)


def discover_targets(caps, config, result):
    def load(obj, required, optional=(), **filters):
        rows = read(caps, obj, required, optional, **filters)
        result.targets[obj] = rows
        return rows

    pids = result.products.keys()
    product_extra = (*PRODUCT_FIELDS, "Type", "ConfigureDuringSale", "IsSoldOnlyWithOtherProds",
                     "LastModifiedDate")
    linked = load("Product2", ("Legacy_CPQ_Product__c", "IsActive"), product_extra,
                  key="Legacy_CPQ_Product__c", ids=pids)
    codes = {config.product_code_prefix + row["ProductCode"] for row in result.products.values()
             if row.get("ProductCode")}
    collisions = read(caps, "Product2", ("ProductCode", "Legacy_CPQ_Product__c", "IsActive"),
                      key="ProductCode", ids=codes)
    result.targets["ProductCodeMatches"] = collisions
    target_ids = {row["Id"] for row in linked}
    load("ProductSellingModel", ("Name", "SellingModelType", "PricingTerm", "PricingTermUnit", "Status"))
    load("ProductSellingModelOption", ("Product2Id", "ProductSellingModelId", "IsDefault", "ProrationPolicyId"),
         key="Product2Id", ids=target_ids)
    load("ProrationPolicy", ("Name",))
    if result.options:
        load("ProductRelationshipType", ("MainProductRoleCat", "AssociatedProductRoleCat"))
        load("ProductComponentGroup", ("ParentProductId", "Code"), ("Name", "Sequence", "MinBundleComponents",
             "MaxBundleComponents"), key="ParentProductId", ids=target_ids)
        load("ProductRelatedComponent", ("ParentProductId", "ChildProductId", "ProductComponentGroupId"),
             ("ProductRelationshipTypeId", "QuantityScaleMethod", "Quantity", "MinQuantity", "MaxQuantity",
              "IsQuantityEditable", "IsComponentRequired", "IsDefaultComponent", "DoesBundlePriceIncludeChild",
              "Sequence"), key="ParentProductId", ids=target_ids)
    catalogs = load("ProductCatalog", ("Name", "CatalogType"))
    catalog = config.catalog
    catalog_ids = {c["Id"] for c in catalogs if (catalog.target_id and c["Id"][:15] == catalog.target_id[:15])
                   or (not catalog.target_id and c["Name"].casefold() == (catalog.name or "Migrated Products").casefold())}
    load("ProductCategory", ("Name", "CatalogId", "ParentCategoryId", "IsNavigational"),
         key="CatalogId", ids=catalog_ids)
    load("ProductCategoryProduct", ("ProductId", "ProductCategoryId"), key="ProductId", ids=target_ids)
    load("Pricebook2", ("Name", "IsActive", "IsStandard"), ("Description", "CurrencyIsoCode", "ValidFrom", "ValidTo"))
    if config.include_price_entries:
        entry_fields = tuple(f for f in ENTRY_FIELDS if f != "CurrencyIsoCode")
        load("PricebookEntry", entry_fields, ("CurrencyIsoCode",), key="Product2Id", ids=target_ids)
        result.source_entries = read(caps, "PricebookEntry", entry_fields, ("CurrencyIsoCode",),
                                     key="Product2Id", ids=pids, where="ProductSellingModelId = null")
