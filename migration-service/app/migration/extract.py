"""Bulk extraction for the legacy and Phase 19 quote pipelines."""
from dataclasses import dataclass, field

from app.core.config import Settings
from app.migration.catalog import Catalog
from app.sf import rest
from app.sf.auth import SalesforceClient
from app.sf.bulk import BulkClient

QUOTE_FIELDS = [
    "Id", "Name", "SBQQ__Type__c", "SBQQ__Ordered__c", "SBQQ__Status__c", "SBQQ__Account__r.Name",
    "SBQQ__Opportunity2__c", "SBQQ__Opportunity2__r.Pricebook2Id", "SBQQ__PricebookId__c",
    "SBQQ__StartDate__c", "SBQQ__ExpirationDate__c", "SBQQ__SubscriptionTerm__c",
    "SBQQ__PrimaryContact__c", "SBQQ__PrimaryContact__r.Email", "SBQQ__PrimaryContact__r.Phone", "SBQQ__PrimaryContact__r.Fax",
    "SBQQ__PaymentTerms__c", "CurrencyIsoCode",
] + [f"SBQQ__{side}{part}__c" for side in ("Billing", "Shipping") for part in ("Name", "Street", "City", "State", "PostalCode", "Country")]

LINE_FIELDS = [
    "Id", "SBQQ__Quote__c", "SBQQ__Product__c", "SBQQ__Product__r.Name", "SBQQ__Product__r.SBQQ__SubscriptionType__c",
    "SBQQ__Quantity__c", "SBQQ__EffectiveQuantity__c", "SBQQ__NetPrice__c", "SBQQ__NetTotal__c", "SBQQ__RegularPrice__c",
    "SBQQ__Discount__c", "SBQQ__SegmentIndex__c", "SBQQ__RequiredBy__c", "SBQQ__Bundle__c",
    "SBQQ__StartDate__c", "SBQQ__EndDate__c", "SBQQ__EffectiveStartDate__c", "SBQQ__EffectiveEndDate__c", "SBQQ__SubscriptionTerm__c",
]


def soql_in(values) -> str:
    """('a','b') for SOQL; escapes backslashes and single quotes."""
    escaped = ["'" + str(v).replace("\\", "\\\\").replace("'", "\\'") + "'" for v in sorted(set(values))]
    return "(" + ",".join(escaped) + ")"

PHASE19_QUOTE_FIELDS = [
    "SBQQ__LineItemsGrouped__c", "SBQQ__Uncalculated__c", "SBQQ__NetAmount__c", "SBQQ__EndDate__c",
    "SBQQ__BillingFrequency__c",
]
PHASE19_LINE_FIELDS = [
    "SBQQ__Group__c", "SBQQ__SegmentKey__c", "SBQQ__SegmentLabel__c", "SBQQ__Dimension__c",
    "SBQQ__ProductOption__c", "SBQQ__DynamicOptionId__c", "SBQQ__Bundled__c", "SBQQ__OptionType__c",
    "SBQQ__Optional__c", "SBQQ__SubscriptionPricing__c", "SBQQ__SubscriptionType__c",
    "SBQQ__EffectiveSubscriptionTerm__c", "SBQQ__BillingFrequency__c", "SBQQ__ProrateMultiplier__c",
]
GROUP_FIELDS = [
    "Id", "Name", "SBQQ__Quote__c", "SBQQ__StartDate__c", "SBQQ__EndDate__c",
    "SBQQ__SubscriptionTerm__c", "SBQQ__AdditionalDiscountRate__c", "SBQQ__Optional__c",
    "SBQQ__SeparateContract__c",
]
CONFIG_FIELDS = ["Id", "SBQQ__Product__c", "SBQQ__TargetField__c", "SBQQ__ApplyToProductOptions__c"]


class CapabilityCache:
    def __init__(self, client: SalesforceClient):
        self.client = client
        self.describes: dict[str, dict | None] = {}
        self.fields: dict[str, dict[str, dict]] = {}

    def object(self, name: str) -> dict | None:
        if name not in self.describes:
            self.describes[name] = rest.describe(self.client, name)
        return self.describes[name]

    def field(self, name: str, api_name: str) -> dict:
        if name not in self.fields:
            self.fields[name] = {row["name"]: row for row in (self.object(name) or {}).get("fields", [])}
        return self.fields[name].get(api_name, {})

    def readable(self, name: str, fields: list[str]) -> bool:
        return bool((self.object(name) or {}).get("queryable")) and all(self.field(name, f) for f in fields)

    def writable(self, name: str, fields: list[str], operation: str = "createable") -> bool:
        return bool((self.object(name) or {}).get(operation)) and all(
            self.field(name, f).get(operation) for f in fields
        )


@dataclass
class ExtractedChunk:
    quotes: dict[str, dict]
    lines: dict[str, list[dict]]
    catalog: Catalog
    query_jobs: list[str]
    capabilities: CapabilityCache | None = None
    groups: dict[str, list[dict]] = field(default_factory=dict)
    configurations: dict[str, list[dict]] = field(default_factory=dict)
    source_products: dict[str, dict] = field(default_factory=dict)
    unavailable_related: set[str] = field(default_factory=set)


def extract(bulk: BulkClient, cpq_quote_ids: list[str], capabilities: CapabilityCache | None = None,
            settings: Settings | None = None) -> ExtractedChunk:
    job_ids: list[str] = []

    def q(soql: str) -> list[dict]:
        rows, job_id = bulk.query(soql)
        job_ids.append(job_id)
        return rows

    def available(obj: str, fields: list[str]) -> list[str]:
        return [key for key in fields if capabilities and capabilities.field(obj, key)]

    ids = soql_in(cpq_quote_ids)
    quote_fields = QUOTE_FIELDS + available("SBQQ__Quote__c", PHASE19_QUOTE_FIELDS)
    line_fields = LINE_FIELDS + available("SBQQ__QuoteLine__c", PHASE19_LINE_FIELDS)
    mappings = settings.phase19_attribute_mappings if settings else {}
    attribute_fields = {key for values in mappings.values() for key in values}
    line_fields = list(dict.fromkeys(line_fields + available("SBQQ__QuoteLine__c", sorted(attribute_fields))))
    quotes = q(f"SELECT {', '.join(quote_fields)} FROM SBQQ__Quote__c WHERE Id IN {ids}")
    lines = q(f"SELECT {', '.join(line_fields)} FROM SBQQ__QuoteLine__c WHERE SBQQ__Quote__c IN {ids}")
    owner = ", Migration_Job__c" if capabilities else ""
    rca_quotes = q(f"SELECT Id, Legacy_Quote__c, IsMigrated__c{owner} FROM Quote WHERE Legacy_Quote__c IN {ids}")

    products, pbes, psmos = [], [], []
    cpq_product_ids = {ln["SBQQ__Product__c"] for ln in lines if ln.get("SBQQ__Product__c")}
    names = {ln["SBQQ__Product__r.Name"] for ln in lines if ln.get("SBQQ__Product__r.Name")}
    if cpq_product_ids:
        names_clause = f" OR Name IN {soql_in(names)}" if names else ""
        product_fields = ["Id", "Name", "Legacy_CPQ_Product__c"] + available("Product2", ["CanRamp"])
        products = q(f"SELECT {', '.join(product_fields)} FROM Product2 WHERE IsActive = true AND "
                     f"(Legacy_CPQ_Product__c IN {soql_in(cpq_product_ids)}{names_clause})")
    if products:
        pids = soql_in(p["Id"] for p in products)
        pbes = q("SELECT Id, Product2Id, Pricebook2Id, CurrencyIsoCode, ProductSellingModelId, IsActive "
                 f"FROM PricebookEntry WHERE IsActive = true AND Product2Id IN {pids}")
        terms = ""
        if capabilities and capabilities.readable("ProductSellingModel", ["PricingTerm", "PricingTermUnit"]):
            terms = ", ProductSellingModel.PricingTerm, ProductSellingModel.PricingTermUnit"
        if settings and settings.phase21_proration_rules and available("ProductSellingModelOption", ["ProrationPolicyId"]):
            terms += ", ProrationPolicyId"
        psmos = q("SELECT Product2Id, ProductSellingModelId, ProductSellingModel.SellingModelType, IsDefault"
                  f"{terms} FROM ProductSellingModelOption WHERE Product2Id IN {pids}")
    std = q("SELECT Id FROM Pricebook2 WHERE IsStandard = true")
    catalog = Catalog.from_rows(std[0]["Id"], products, psmos, pbes, rca_quotes)
    lines_by_quote: dict[str, list[dict]] = {}
    for line in lines:
        lines_by_quote.setdefault(line["SBQQ__Quote__c"], []).append(line)
    result = ExtractedChunk({row["Id"]: row for row in quotes}, lines_by_quote, catalog, job_ids, capabilities)
    if not capabilities:
        return result

    def related(obj: str, fields: list[str], key: str, keys: set[str]) -> list[dict]:
        if not keys:
            return []
        if capabilities.readable(obj, fields):
            try:
                # Small related queries also work for objects unsupported by Bulk query.
                return rest.query(bulk.sf, f"SELECT {', '.join(fields)} FROM {obj} WHERE {key} IN {soql_in(keys)}")
            except rest.QueryRejected as error:
                if error.code not in (400, 403, 404):
                    raise
        result.unavailable_related.add(obj)
        return []

    catalog.proration_policies = {
        row["Id"]: row for row in related(
            "ProrationPolicy", ["Id", "ProrationPolicyType", "ArePartialPeriodsAllowed"], "Id",
            set(catalog.selling_model_policies.values()))
    }

    grouped = {row["Id"] for row in quotes if str(row.get("SBQQ__LineItemsGrouped__c")).lower() == "true"}
    grouped.update(row["SBQQ__Quote__c"] for row in lines if row.get("SBQQ__Group__c"))
    for row in related("SBQQ__QuoteLineGroup__c", GROUP_FIELDS, "SBQQ__Quote__c", grouped):
        result.groups.setdefault(row["SBQQ__Quote__c"], []).append(row)
    for row in related("SBQQ__ConfigurationAttribute__c", CONFIG_FIELDS, "SBQQ__Product__c", cpq_product_ids):
        result.configurations.setdefault(row["SBQQ__Product__c"], []).append(row)
    source_fields = ["Id"] + available("Product2", ["SBQQ__HasConfigurationAttributes__c", "SBQQ__ConfigurationType__c"])
    result.source_products = {row["Id"]: row for row in related("Product2", source_fields, "Id", cpq_product_ids)}
    if any(row.get("SBQQ__RequiredBy__c") for row in lines):
        component_fields = ["Id", "ParentProductId", "ChildProductId", "ProductRelationshipTypeId", "QuantityScaleMethod"]
        component_fields += available("ProductRelatedComponent", ["Quantity", "DoesBundlePriceIncludeChild"])
        for row in related("ProductRelatedComponent", component_fields, "ParentProductId", {p["Id"] for p in products}):
            catalog.components.setdefault((row["ParentProductId"], row["ChildProductId"]), []).append(row)
    crosswalks = [entry for pid, values in mappings.items() if pid in cpq_product_ids for entry in values.values()]
    catalog.attribute_definitions = {
        row["Id"]: row for row in related("AttributeDefinition", ["Id", "DataType", "PicklistId"], "Id",
                                          {entry.definition_id for entry in crosswalks})
    }
    catalog.attribute_picklists = {
        row["Id"]: row for row in related("AttributePicklistValue", ["Id", "PicklistId"], "Id",
                                          {key for entry in crosswalks for key in entry.picklist_values.values()})
    }
    catalog.currency_scales = {
        row["IsoCode"]: int(row["DecimalPlaces"]) for row in related(
            "CurrencyType", ["IsoCode", "DecimalPlaces"], "IsoCode",
            {row["CurrencyIsoCode"] for row in quotes if row.get("CurrencyIsoCode")})
    }
    return result
