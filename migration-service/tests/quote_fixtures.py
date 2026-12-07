"""Shared CPQ / RCA test data (Phase 4 seed shapes: P-CPQ-SUB, P-CPQ-ONE, P-CPQ-UNMAPPED). All values are strings,
as they arrive from Bulk API CSV."""
from app.migration.catalog import Catalog

STD_PB = "01sdN000006X5QTQA0"
PSM_TERM, PSM_ONE = "0jPdN000000CIVqUAO", "0jPdN000000CIVsUAO"
CPQ_SUB, CPQ_ONE, CPQ_UNM = "01tCPQSUB00000001A", "01tCPQONE00000001A", "01tCPQUNM00000001A"
RCA_SUB, RCA_ONE = "01tRCASUB00000001A", "01tRCAONE00000001A"
PBE_SUB, PBE_ONE = "01uPBESUB00000001A", "01uPBEONE00000001A"


def catalog(migrated=None) -> Catalog:
    products = [{"Id": CPQ_SUB, "Name": "P-CPQ-SUB", "Legacy_CPQ_Product__c": ""},
                {"Id": CPQ_ONE, "Name": "P-CPQ-ONE", "Legacy_CPQ_Product__c": ""},
                {"Id": CPQ_UNM, "Name": "P-CPQ-UNMAPPED", "Legacy_CPQ_Product__c": ""},
                {"Id": RCA_SUB, "Name": "P-RCA-SUB", "Legacy_CPQ_Product__c": CPQ_SUB},
                {"Id": RCA_ONE, "Name": "P-RCA-ONE", "Legacy_CPQ_Product__c": CPQ_ONE}]
    psmos = [{"Product2Id": RCA_SUB, "ProductSellingModelId": PSM_TERM, "ProductSellingModel.SellingModelType": "TermDefined", "IsDefault": "true"},
             {"Product2Id": RCA_ONE, "ProductSellingModelId": PSM_ONE, "ProductSellingModel.SellingModelType": "OneTime", "IsDefault": "true"}]
    pbes = [{"Id": PBE_SUB, "Product2Id": RCA_SUB, "Pricebook2Id": STD_PB, "CurrencyIsoCode": "USD", "ProductSellingModelId": PSM_TERM, "IsActive": "true"},
            {"Id": PBE_ONE, "Product2Id": RCA_ONE, "Pricebook2Id": STD_PB, "CurrencyIsoCode": "USD", "ProductSellingModelId": PSM_ONE, "IsActive": "true"}]
    return Catalog.from_rows(STD_PB, products, psmos, pbes, migrated or [])


def quote(qid, name, ordered="false") -> dict:
    return {"Id": qid, "Name": name, "SBQQ__Type__c": "Quote", "SBQQ__Ordered__c": ordered, "SBQQ__Status__c": "Draft",
            "SBQQ__Account__r.Name": "MIGTEST Account", "SBQQ__Opportunity2__c": "006OPP000000001AAA",
            "SBQQ__Opportunity2__r.Pricebook2Id": STD_PB, "SBQQ__PricebookId__c": STD_PB, "CurrencyIsoCode": "USD",
            "SBQQ__StartDate__c": "2026-12-01", "SBQQ__ExpirationDate__c": "2026-12-31", "SBQQ__SubscriptionTerm__c": "12",
            "SBQQ__PrimaryContact__c": "003CON000000001AAA", "SBQQ__PrimaryContact__r.Email": "migtest.contact@example.com",
            "SBQQ__PrimaryContact__r.Phone": "+91 20 0000 0001", "SBQQ__PrimaryContact__r.Fax": "",
            "SBQQ__PaymentTerms__c": "Net 30", "SBQQ__BillingName__c": "MIGTEST Q", "SBQQ__BillingCity__c": "Pune",
            "SBQQ__ShippingName__c": "MIGTEST Shipping", "SBQQ__ShippingCity__c": "Mumbai"}


def line(lid, qid, product, name, sub_type, qty, net_price, net_total, discount="", seg=""):
    return {"Id": lid, "SBQQ__Quote__c": qid, "SBQQ__Product__c": product, "SBQQ__Product__r.Name": name,
            "SBQQ__Product__r.SBQQ__SubscriptionType__c": sub_type, "SBQQ__Quantity__c": qty, "SBQQ__EffectiveQuantity__c": qty,
            "SBQQ__NetPrice__c": net_price, "SBQQ__NetTotal__c": net_total, "SBQQ__RegularPrice__c": net_price,
            "SBQQ__Discount__c": discount, "SBQQ__SegmentIndex__c": seg, "SBQQ__RequiredBy__c": "", "SBQQ__Bundle__c": "false",
            "SBQQ__StartDate__c": "", "SBQQ__EndDate__c": "", "SBQQ__EffectiveStartDate__c": "2026-12-01",
            "SBQQ__EffectiveEndDate__c": "", "SBQQ__SubscriptionTerm__c": "12" if sub_type == "Renewable" else ""}
