"""Phase 10: basic expected-outcome tests for validate + transform, using Q1-Q5-shaped data from the Phase 4 seed (D-50).
All values are strings, as they arrive from Bulk API CSV."""
import json

from app.migration import codes
from app.migration.catalog import Catalog
from app.migration.transform import snapshot, transform_quote
from app.migration.validate import validate_quote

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


def test_q1_valid_quote_transforms_per_spec():
    q1 = quote("a0zQ1000000000001A", "Q-00006")
    lines = [line("a0vQ1L1", q1["Id"], CPQ_SUB, "P-CPQ-SUB", "Renewable", "5", "90", "450", discount="10"),
             line("a0vQ1L2", q1["Id"], CPQ_ONE, "P-CPQ-ONE", "One-time", "1", "500", "500")]
    check = validate_quote(q1, lines, catalog())
    assert check.ok, check.error_message()

    header, rows = transform_quote(q1, check, job_id="a1NJOB000000001AAA")
    assert header["Name"] == "Quote for MIGTEST Account - Q-00006"
    assert header["Legacy_Quote__c"] == q1["Id"] and header["Pricebook2Id"] == STD_PB and header["CurrencyIsoCode"] == "USD"
    assert header["IsMigrated__c"] == "false" and header["Migration_Job__c"] == "a1NJOB000000001AAA"
    assert header["Payment_Term__c"] == "Net 30" and header["Email"] == "migtest.contact@example.com"
    assert "Adjustment__c" not in header                       # 450 - 90*5 = 0 -> not set

    sub, one = rows
    assert sub == {"Quote.Legacy_Quote__c": q1["Id"], "Legacy_Quote_Line__c": "a0vQ1L1", "Product2Id": RCA_SUB,
                   "PricebookEntryId": PBE_SUB, "Quantity": "5", "UnitPrice": "90", "CPQ_Final_Price__c": "90",
                   "CPQ_Discount__c": "10", "StartDate": "2026-12-01", "BillingFrequency": "Annual",
                   "PeriodBoundary": "Anniversary", "EndDate": "2027-11-30", "SubscriptionTerm": "12"}   # EndDate derived (D-53)
    assert one["PricebookEntryId"] == PBE_ONE and one["UnitPrice"] == "500" and one["Quantity"] == "1"
    assert "BillingFrequency" not in one and "EndDate" not in one
    assert "ProductSellingModelId" not in sub and "Discount" not in sub           # D-2, D-6
    assert json.loads(snapshot(header, rows))["lines"][0]["EndDate"] == "2027-11-30"


def test_q2_unmapped_product_is_reported_with_its_line():
    q2 = quote("a0zQ2000000000001A", "Q-00007")
    lines = [line("a0vQ2L1", q2["Id"], CPQ_SUB, "P-CPQ-SUB", "Renewable", "1", "100", "100"),
             line("a0vQ2L2", q2["Id"], CPQ_UNM, "P-CPQ-UNMAPPED", "One-time", "2", "200", "400")]
    check = validate_quote(q2, lines, catalog())
    assert check.error_code == codes.PRODUCT_NOT_MAPPED
    assert len(check.errors) == 1 and check.errors[0].line_id == "a0vQ2L2"
    assert "P-CPQ-UNMAPPED" in check.error_message()


def test_q3_ordered_quote_is_rejected():
    q3 = quote("a0zQ3000000000001A", "Q-00008", ordered="true")
    check = validate_quote(q3, [line("a0vQ3L1", q3["Id"], CPQ_ONE, "P-CPQ-ONE", "One-time", "1", "500", "500")], catalog())
    assert check.error_code == codes.ALREADY_ORDERED


def test_q4_multi_segment_quote_is_rejected():
    q4 = quote("a0zQ4000000000001A", "Q-00009")
    lines = [line("a0vQ4L1", q4["Id"], CPQ_SUB, "P-CPQ-SUB", "Renewable", "1", "100", "100", seg="1"),
             line("a0vQ4L2", q4["Id"], CPQ_SUB, "P-CPQ-SUB", "Renewable", "1", "100", "100", seg="2")]
    check = validate_quote(q4, lines, catalog())
    assert check.error_code == codes.MULTI_YEAR and check.errors[0].line_id == "a0vQ4L2"


def test_q5_passes_validation_its_rejection_happens_in_salesforce():
    q5 = quote("a0zQ5000000000001A", "Q-00010")
    lines = [line("a0vQ5L1", q5["Id"], CPQ_SUB, "P-CPQ-SUB", "Renewable", "13", "100", "1300"),
             line("a0vQ5L2", q5["Id"], CPQ_ONE, "P-CPQ-ONE", "One-time", "1", "500", "500")]
    check = validate_quote(q5, lines, catalog())
    assert check.ok
    _, rows = transform_quote(q5, check, "a1NJOB000000005AAA")
    assert rows[0]["Quantity"] == "13"


def test_already_migrated_quote_is_rejected():
    q1 = quote("a0zQ1000000000001A", "Q-00006")
    cat = catalog(migrated=[{"Legacy_Quote__c": q1["Id"], "IsMigrated__c": "true"}])
    check = validate_quote(q1, [line("a0vQ1L2", q1["Id"], CPQ_ONE, "P-CPQ-ONE", "One-time", "1", "500", "500")], cat)
    assert check.error_code == codes.ALREADY_MIGRATED
