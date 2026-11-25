"""EXTRACT (spec 7 step 1): Bulk API 2.0 queries for one chunk. Basic version: queries run one after another (D-58)."""
from app.migration.catalog import Catalog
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


def extract(bulk: BulkClient, cpq_quote_ids: list[str]):
    """Returns (quotes by Id, lines by quote Id, Catalog, [bulk query job ids])."""
    job_ids: list[str] = []

    def q(soql: str) -> list[dict]:
        rows, job_id = bulk.query(soql)
        job_ids.append(job_id)
        return rows

    ids = soql_in(cpq_quote_ids)
    quotes = q(f"SELECT {', '.join(QUOTE_FIELDS)} FROM SBQQ__Quote__c WHERE Id IN {ids}")                       # (a)
    lines = q(f"SELECT {', '.join(LINE_FIELDS)} FROM SBQQ__QuoteLine__c WHERE SBQQ__Quote__c IN {ids}")          # (b)
    rca_quotes = q(f"SELECT Id, Legacy_Quote__c, IsMigrated__c FROM Quote WHERE Legacy_Quote__c IN {ids}")      # (c)

    products, pbes, psmos = [], [], []
    cpq_product_ids = {ln["SBQQ__Product__c"] for ln in lines if ln.get("SBQQ__Product__c")}
    names = {ln["SBQQ__Product__r.Name"] for ln in lines if ln.get("SBQQ__Product__r.Name")}
    if cpq_product_ids:
        products = q("SELECT Id, Name, Legacy_CPQ_Product__c FROM Product2 WHERE IsActive = true AND "         # (d)
                     f"(Legacy_CPQ_Product__c IN {soql_in(cpq_product_ids)} OR Name IN {soql_in(names)})")
        pids = soql_in(p["Id"] for p in products)
        pbes = q("SELECT Id, Product2Id, Pricebook2Id, CurrencyIsoCode, ProductSellingModelId, IsActive "      # (e)
                 f"FROM PricebookEntry WHERE IsActive = true AND Product2Id IN {pids}")
        psmos = q("SELECT Product2Id, ProductSellingModelId, ProductSellingModel.SellingModelType, IsDefault " # (f)
                  f"FROM ProductSellingModelOption WHERE Product2Id IN {pids}")
    std = q("SELECT Id FROM Pricebook2 WHERE IsStandard = true")                                               # (g)

    catalog = Catalog.from_rows(std[0]["Id"], products, psmos, pbes, rca_quotes)
    lines_by_quote: dict[str, list[dict]] = {}
    for ln in lines:
        lines_by_quote.setdefault(ln["SBQQ__Quote__c"], []).append(ln)
    return {r["Id"]: r for r in quotes}, lines_by_quote, catalog, job_ids
