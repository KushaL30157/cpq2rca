"""Check the retained CPQ fixture and optionally prove the native RCA bundle ramp."""
import argparse
import sys
import time
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "migration-service"))

from app.migration.extract import soql_in
from app.migration.reprice import fetch_trackers
from app.sf import rca, rest
from app.sf.auth import SalesforceClient

SOURCE_TAG = "MIGTEST Phase 20 ANNUAL-BUNDLE"
PROBE_NAME = "MIGTEST Phase 20 native annual bundle proof"


def read_source(sf):
    quote, = rest.query(sf, "SELECT Id, Name, SBQQ__Uncalculated__c, SBQQ__NetAmount__c, SBQQ__Opportunity2__c, "
                       f"SBQQ__PricebookId__c, CurrencyIsoCode FROM SBQQ__Quote__c WHERE SBQQ__BillingName__c = '{SOURCE_TAG}'")
    lines = rest.query(sf, "SELECT Id, SBQQ__Bundle__c, SBQQ__RequiredBy__c, SBQQ__Product__c, SBQQ__Product__r.ProductCode, "
                       "SBQQ__ProductOption__c, SBQQ__Bundled__c, SBQQ__SegmentKey__c, SBQQ__SegmentIndex__c, "
                       "SBQQ__EffectiveStartDate__c, SBQQ__EffectiveEndDate__c, SBQQ__Quantity__c, SBQQ__NetTotal__c "
                       f"FROM SBQQ__QuoteLine__c WHERE SBQQ__Quote__c IN {soql_in([quote['Id']])}")
    print("CPQ", quote["Name"], quote["Id"], "subtotal", quote["SBQQ__NetAmount__c"])
    for line in lines:
        print({key: value for key, value in line.items() if key != "attributes"})
    if quote["SBQQ__Uncalculated__c"] or any(line["SBQQ__NetTotal__c"] is None for line in lines):
        raise ValueError("Wait for the CPQ calculation")
    parent, = [line for line in lines if line["SBQQ__Bundle__c"]]
    children = [line for line in lines if line["SBQQ__RequiredBy__c"] == parent["Id"] and line["SBQQ__ProductOption__c"]]
    segments = sorted((line for line in children if line["SBQQ__SegmentKey__c"]), key=lambda line: line["SBQQ__SegmentIndex__c"])
    if len(lines) != 4 or len(children) != 3 or [line["SBQQ__SegmentIndex__c"] for line in segments] != [1, 2]:
        raise ValueError("The saved CPQ bundle does not contain the expected topology")
    return quote


def complete(sf, result, operation):
    if not result.ok:
        raise ValueError(f"{operation}: {result.error_text()}")
    if result.tracker_id:
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            tracker = fetch_trackers(sf, [result.tracker_id]).get(result.tracker_id, {})
            if tracker.get("Status") == "Completed":
                return
            if tracker.get("Status") in {"CompletedWithFailures", "Failure"}:
                raise ValueError(f"{operation}: {tracker['Status']}")
            time.sleep(5)
        raise ValueError(f"{operation}: tracker {result.tracker_id} still in progress")


def read_segments(sf, quote_id):
    where = f"QuoteId IN {soql_in([quote_id])}"
    groups = rest.query(sf, "SELECT Id, Type, ParentQuoteLineGroupId, IsRamped, StartDate, EndDate "
                        f"FROM QuoteLineGroup WHERE {where} ORDER BY StartDate")
    lines = rest.query(sf, "SELECT Id, QuoteLineGroupId, Product2Id, Product2.ProductCode, StartDate, EndDate, "
                       f"Quantity, RampIdentifier, SegmentIdentifier, TotalPrice, PricingTermCount FROM QuoteLineItem WHERE {where}")
    links = rest.query(sf, "SELECT MainQuoteLineId, AssociatedQuoteLineId, RootQuoteLineId, "
                       "ProductRelatedComponentId, AssociatedQuantScaleMethod, AssociatedQuoteLinePricing "
                       f"FROM QuoteLineRelationship WHERE MainQuoteLineId IN {soql_in([line['Id'] for line in lines])}") if lines else []
    return groups, lines, links


def verify(sf, quote_id, *, priced):
    groups, lines, links = read_segments(sf, quote_id)
    schedule, = [group for group in groups if group["Type"] == "RampScheduleGroup"]
    segments = [group for group in groups if group["ParentQuoteLineGroupId"] == schedule["Id"]]
    if len(segments) != 2 or len(lines) != 6 or len(links) != 4:
        raise ValueError(f"Wrong saved structure: {groups}, {lines}, {links}")
    expectations = ({"PARENT": (1, "50.00"), "MDQ": (2, "200"), "SIBLING": (1, "60")},
                    {"PARENT": (1, "50.01"), "MDQ": (3, "300"), "SIBLING": (1, "60")})
    for index, (segment, expected) in enumerate(zip(segments, expectations, strict=True), start=1):
        bounds = (f"{2026 + index}-01-01", f"{2026 + index}-12-31")
        segment_lines = {line["Product2"]["ProductCode"].removeprefix("MIG20-RCA-"): line
                         for line in lines if line["QuoteLineGroupId"] == segment["Id"]}
        assert segment["IsRamped"] and (segment["StartDate"], segment["EndDate"]) == bounds, segment
        assert set(segment_lines) == set(expected), segment_lines
        root = segment_lines["PARENT"]["Id"]
        for role, line in segment_lines.items():
            qty, amount = expected[role]
            assert line["RampIdentifier"] and line["SegmentIdentifier"], line
            assert (line["StartDate"], line["EndDate"]) == bounds, line
            if role != "PARENT":
                link, = [link for link in links if link["AssociatedQuoteLineId"] == line["Id"]]
                assert link["MainQuoteLineId"] == link["RootQuoteLineId"] == root, link
            if priced:
                assert line["Quantity"] == qty and Decimal(str(line["TotalPrice"])) == Decimal(amount), line
                assert line["PricingTermCount"] == 1, line
        print("RCA segment", index, [(role, line["Quantity"], line["TotalPrice"]) for role, line in segment_lines.items()])
    if priced:
        quote, = rest.query(sf, f"SELECT Subtotal FROM Quote WHERE Id IN {soql_in([quote_id])}")
        assert Decimal(str(quote["Subtotal"])) == Decimal("720.01"), quote


def run_probe(sf, source):
    existing = rest.query(sf, f"SELECT Id FROM Quote WHERE Name = '{PROBE_NAME}'")
    quote_id = None
    if existing:
        quote, = existing
        quote_id = quote["Id"]
        _, saved_lines, _ = read_segments(sf, quote_id)
        if len(saved_lines) == 6:
            finish_probe(sf, quote_id)
            print("Existing verified RCA proof retained:", quote_id)
            return
        if saved_lines:
            raise ValueError(f"Inspect the existing partial proof before issuing another write: {quote_id}")
    try:
        book = source["SBQQ__PricebookId__c"]
        entries = rest.query(sf, "SELECT Id, Product2Id, Product2.ProductCode FROM PricebookEntry WHERE "
                             f"Pricebook2Id IN {soql_in([book])} AND CurrencyIsoCode = 'USD' AND IsActive = true "
                             "AND ProductSellingModel.Name = 'Term Annual' AND Product2.ProductCode LIKE 'MIG20-RCA-%'")
        pbes = {row["Product2"]["ProductCode"].removeprefix("MIG20-RCA-"): row for row in entries}
        if quote_id:
            groups, _, _ = read_segments(sf, quote_id)
            parent, = [row for row in groups if row["Type"] == "RampScheduleGroup"]
            first, = [row for row in groups if row["ParentQuoteLineGroupId"] == parent["Id"]]
            group = first["Id"]
        else:
            quote_id, = rest.create_records(sf, "Quote", [{"Name": PROBE_NAME, "OpportunityId": source["SBQQ__Opportunity2__c"],
                                                         "Pricebook2Id": book, "CurrencyIsoCode": "USD", "Status": "Draft"}])
            schedule, = rest.create_records(sf, "QuoteLineGroup", [{"QuoteId": quote_id, "Name": "Annual bundle schedule",
                                                                   "Type": "RampScheduleGroup"}])
            group, = rest.create_records(sf, "QuoteLineGroup", [{"QuoteId": quote_id, "Name": "Year 1",
                                                                "ParentQuoteLineGroupId": schedule}])
        rates = {"PARENT": 50, "MDQ": 100, "SIBLING": 60}
        ids = dict(zip(rates, rest.create_records(sf, "QuoteLineItem", [
            {"QuoteId": quote_id, "QuoteLineGroupId": group, "Product2Id": pbes[role]["Product2Id"],
             "PricebookEntryId": pbes[role]["Id"], "Quantity": 2 if role == "MDQ" else 1, "UnitPrice": amount,
             "CPQ_Final_Price__c": amount, "BillingFrequency": "Annual", "PeriodBoundary": "Anniversary",
             "StartDate": "2027-01-01", "EndDate": "2027-12-31", "SubscriptionTerm": 12}
            for role, amount in rates.items()]), strict=True))
        components = rest.query(sf, "SELECT Id, ChildProductId, ProductRelationshipTypeId FROM ProductRelatedComponent "
                                f"WHERE ParentProductId IN {soql_in([pbes['PARENT']['Product2Id']])}")
        by_product = {row["ChildProductId"]: row for row in components}
        rest.create_records(sf, "QuoteLineRelationship", [
            {"MainQuoteLineId": ids["PARENT"], "AssociatedQuoteLineId": ids[role], "RootQuoteLineId": ids["PARENT"],
             "ProductRelatedComponentId": by_product[pbes[role]["Product2Id"]]["Id"],
             "ProductRelationshipTypeId": by_product[pbes[role]["Product2Id"]]["ProductRelationshipTypeId"],
             "AssociatedQuantScaleMethod": "Constant", "AssociatedQuoteLinePricing": "NotIncludedInBundlePrice"}
            for role in ("MDQ", "SIBLING")])
        complete(sf, rca.start_group_ramp(sf, quote_id, group, "2027-01-01", "2027-12-31"), "Start group ramp")
        complete(sf, rca.clone_group_segment(sf, quote_id, group), "Clone bundle segment")
        finish_probe(sf, quote_id)
        print("Verified RCA proof retained:", quote_id)
    except Exception:
        if quote_id:
            print("Incomplete RCA proof:", quote_id)
        raise


def finish_probe(sf, quote_id):
    verify(sf, quote_id, priced=False)
    _, lines, _ = read_segments(sf, quote_id)
    by_role = {line["Product2"]["ProductCode"]: line["Id"] for line in lines if line["StartDate"] == "2028-01-01"}
    results = rest.patch_records(sf, "QuoteLineItem", [
        {"Id": by_role["MIG20-RCA-MDQ"], "Quantity": 3},
        {"Id": by_role["MIG20-RCA-PARENT"], "UnitPrice": 50.01, "CPQ_Final_Price__c": 50.01},
    ])
    assert len(results) == 2 and all(row["success"] for row in results), results
    complete(sf, rca.place_sales_transaction(sf, quote_id), "Reprice")
    verify(sf, quote_id, priced=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--probe", action="store_true", help="Create the isolated RCA proof quote")
    args = parser.parse_args()
    sf = SalesforceClient()
    if sf.auth.token().org_id[:15] != "00DdN000012SXAg":
        parser.error("Phase 20 fixtures are restricted to cpq2rca")
    source = read_source(sf)
    if args.probe:
        run_probe(sf, source)


if __name__ == "__main__":
    main()
