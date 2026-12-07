"""transform_quote: the RCA quote header and line rows shared by transform_phase19 and the Phase 34 amendment path.
(The basic validate_quote path was removed in D-150; quote validation is validate_phase19, see test_phase19.py.)"""
from app.migration.transform import transform_quote
from app.migration.validate import QuoteCheck, ResolvedLine
from quote_fixtures import CPQ_ONE, CPQ_SUB, PBE_ONE, PBE_SUB, RCA_ONE, RCA_SUB, STD_PB, line, quote


def test_header_and_lines_follow_the_spec():
    q1 = quote("a0zQ1000000000001A", "Q-00006")
    sub = line("a0vQ1L1", q1["Id"], CPQ_SUB, "P-CPQ-SUB", "Renewable", "5", "90", "450", discount="10")
    one = line("a0vQ1L2", q1["Id"], CPQ_ONE, "P-CPQ-ONE", "One-time", "1", "500", "500")
    check = QuoteCheck(pricebook_id=STD_PB, lines=[ResolvedLine(sub, RCA_SUB, PBE_SUB, "TermDefined"),
                                                   ResolvedLine(one, RCA_ONE, PBE_ONE, "OneTime")])
    header, rows = transform_quote(q1, check, job_id="a1NJOB000000001AAA")
    assert header["Name"] == "Quote for MIGTEST Account - Q-00006"
    assert header["Legacy_Quote__c"] == q1["Id"] and header["Pricebook2Id"] == STD_PB and header["CurrencyIsoCode"] == "USD"
    assert header["IsMigrated__c"] == "false" and header["Migration_Job__c"] == "a1NJOB000000001AAA"
    assert header["Payment_Term__c"] == "Net 30" and header["Email"] == "migtest.contact@example.com"
    assert "Adjustment__c" not in header                       # 450 - 90*5 = 0 -> not set
    r_sub, r_one = rows
    assert r_sub["Legacy_Quote_Line__c"] == "a0vQ1L1" and r_sub["Product2Id"] == RCA_SUB and r_sub["PricebookEntryId"] == PBE_SUB
    assert r_sub["Quantity"] == "5" and r_sub["UnitPrice"] == "90" and r_sub["EndDate"] == "2027-11-30"   # EndDate derived (D-53)
    assert r_one["PricebookEntryId"] == PBE_ONE and r_one["UnitPrice"] == "500" and "EndDate" not in r_one
    assert "ProductSellingModelId" not in r_sub and "Discount" not in r_sub           # D-2, D-6
