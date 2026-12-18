"""Phase 36 (D-151): the built-in CPQ -> RCA field mapping, as data, for the console's Review Mapping screen.

This module only DESCRIBES the mapping. The mapping itself stays in the code that writes the records:
  quote migration     app/migration/transform.py, load_plan.py, amendment_quote.py
  contract migration  app/contracts/plan.py, load.py
tests/test_mapping_catalog.py runs those builders on the test fixtures and fails if they write a field that is not listed
here (or if a row here is never written), so this description cannot drift from the code.

Kinds:
  Direct     the CPQ value is copied as is
  Derived    computed from one or more CPQ values (the rule is in the description)
  Lookup     an RCA record found from CPQ values (product, price book entry, contract, asset, ...)
  Constant   a fixed value
  Generated  set by the migration itself: keys and the Ids of records it has just created
"""
from dataclasses import dataclass

DIRECT, DERIVED, LOOKUP, CONSTANT, GENERATED = "Direct", "Derived", "Lookup", "Constant", "Generated"

# Paths (which part of a migration writes the row)
STANDARD, LINE_RAMP, GROUP_RAMP, BUNDLE_RAMP, AMENDMENT_QUOTE = (
    "Standard quote", "Line ramp", "Group ramp", "Bundle ramp", "Amendment quote")
INITIAL, MDQ, AMENDMENT_ORDER = "Initial sale", "MDQ ramp", "Amendment order"
QUOTE_PATHS = (STANDARD, AMENDMENT_QUOTE)


@dataclass(frozen=True)
class Row:
    target: str                    # RCA target field API name
    source: str | None             # CPQ source field(s); None when nothing comes from CPQ
    kind: str
    description: str
    paths: tuple[str, ...]


@dataclass(frozen=True)
class ObjectMapping:
    key: str
    label: str
    source_object: str | None      # CPQ object the rows read; None when the records have no single CPQ counterpart
    target_object: str
    rows: tuple[Row, ...]


@dataclass(frozen=True)
class Partition:
    key: str
    label: str
    endpoint: str
    description: str
    objects: tuple[ObjectMapping, ...]


def _r(target, source, kind, description, *paths):
    return Row(target, source, kind, description, tuple(paths))


def _address(cpq_prefix: str, paths: tuple[str, ...], note: str) -> list[Row]:
    rows = []
    for side in ("Billing", "Shipping"):
        for part in ("Name", "Street", "City", "State", "PostalCode", "Country"):
            if cpq_prefix == "SBQQ__":
                source = f"SBQQ__{side}{part}__c"
            elif part == "Name":
                continue
            else:
                source = f"{side}{part}"
            rows.append(_r(f"{side}{part}", source, DIRECT, note, *paths))
    return rows


# ------------------------------------------------------------------ Quote migration (POST /v1/migrations)

QUOTE = ObjectMapping("quote", "Quote", "SBQQ__Quote__c", "Quote", tuple([
    _r("Legacy_Quote__c", "Id", DIRECT, "Upsert key: the CPQ quote Id. It prevents duplicates and finds the RCA quote again "
                                        "on a retry.", *QUOTE_PATHS),
    _r("Name", "Name, SBQQ__Account__r.Name", DERIVED, "The CPQ quote name. An auto-number name (Q-...) becomes "
                                                       "'Quote for <Account> - Q-...'. Cut to 80 characters.", *QUOTE_PATHS),
    _r("OpportunityId", "SBQQ__Opportunity2__c", DIRECT, "The quote's opportunity.", *QUOTE_PATHS),
    _r("Pricebook2Id", "SBQQ__PricebookId__c, SBQQ__Opportunity2__r.Pricebook2Id", LOOKUP,
       "The first of: SBQQ__PricebookId__c (when it is a valid 01s Id), the opportunity's price book, the standard price "
       "book, that has a price book entry for every line.", STANDARD),
    _r("Pricebook2Id", "SBQQ__PricebookId__c", LOOKUP,
       "The price book of the migrated RCA order of the first amended line; else SBQQ__PricebookId__c; else the standard "
       "price book.", AMENDMENT_QUOTE),
    _r("CurrencyIsoCode", "CurrencyIsoCode", DIRECT, "Copied (D-3). Price book entries are matched in this currency.",
       *QUOTE_PATHS),
    _r("Status", "SBQQ__Status__c", DERIVED, "Created as Draft; set to the CPQ status after every line is saved and "
                                             "verified. The status must exist on the RCA Quote.", STANDARD),
    _r("Status", "SBQQ__Status__c", DIRECT, "Copied.", AMENDMENT_QUOTE),
    _r("ExpirationDate", "SBQQ__ExpirationDate__c", DIRECT, "Copied.", *QUOTE_PATHS),
    _r("ContactId", "SBQQ__PrimaryContact__c", DIRECT, "The CPQ primary contact.", *QUOTE_PATHS),
    _r("Email", "SBQQ__PrimaryContact__r.Email", DIRECT, "The primary contact's email.", *QUOTE_PATHS),
    _r("Phone", "SBQQ__PrimaryContact__r.Phone", DIRECT, "The primary contact's phone.", *QUOTE_PATHS),
    _r("Fax", "SBQQ__PrimaryContact__r.Fax", DIRECT, "The primary contact's fax.", *QUOTE_PATHS),
    _r("Payment_Term__c", "SBQQ__PaymentTerms__c", DIRECT, "Copied to a text field (D-5).", *QUOTE_PATHS),
    *_address("SBQQ__", QUOTE_PATHS, "Copied. An org flow overwrites the address with the opportunity account's on create; "
                                     "on a standard quote the migration writes the CPQ value back (D-4)."),
    _r("ContractId", "SBQQ__MasterContract__c", LOOKUP, "The RCA contract migrated from the CPQ master contract "
                                                        "(Contract.Legacy_CPQ_Contract__c), or the master contract itself "
                                                        "when it was migrated in place (RCA_Managed__c, D-158).",
       AMENDMENT_QUOTE),
    _r("IsMigrated__c", None, CONSTANT, "false while the quote is being built; true once every line is saved and verified.",
       *QUOTE_PATHS),
    _r("Migration_Job__c", None, GENERATED, "The migration job that created the quote.", *QUOTE_PATHS),
]))

QUOTE_LINE = ObjectMapping("quote_line", "Quote Line", "SBQQ__QuoteLine__c", "QuoteLineItem", (
    _r("QuoteId", "SBQQ__Quote__c", GENERATED, "The migrated RCA quote (set through its Legacy_Quote__c on the Bulk upsert).",
       STANDARD, BUNDLE_RAMP, AMENDMENT_QUOTE),
    _r("Legacy_Quote_Line__c", "Id", DIRECT, "Upsert key: the CPQ quote line Id. In a bundle ramp only the year-1 copy "
                                             "keeps it.", STANDARD, BUNDLE_RAMP, AMENDMENT_QUOTE),
    _r("Product2Id", "SBQQ__Product__c, SBQQ__Product__r.Name", LOOKUP,
       "The active RCA product whose Legacy_CPQ_Product__c is the CPQ product; else the one active product with the same "
       "name.", STANDARD, AMENDMENT_QUOTE),
    _r("PricebookEntryId", "SBQQ__Product__c", LOOKUP,
       "The active entry for the RCA product, the quote's price book, currency and selling model. The selling model is "
       "the product's option of the CPQ kind (term, evergreen or one-time); the default one if there are several (D-2).",
       STANDARD, AMENDMENT_QUOTE),
    _r("Quantity", "SBQQ__Quantity__c", DIRECT, "Copied.", STANDARD, BUNDLE_RAMP),
    _r("UnitPrice", "SBQQ__NetPrice__c", DERIVED, "The CPQ net price. A subscription longer than 12 months (whole years) "
                                                  "gets the price per year: net total / quantity / years.", STANDARD),
    _r("CPQ_Final_Price__c", "SBQQ__NetTotal__c, SBQQ__Quantity__c", DERIVED,
       "Net total / quantity, rounded to cents. The reprice checks RCA against it.", STANDARD),
    _r("CPQ_Discount__c", "SBQQ__Discount__c", DIRECT, "Kept for the record; the standard Discount field is never "
                                                       "written (D-6).", STANDARD, BUNDLE_RAMP),
    _r("StartDate", "SBQQ__EffectiveStartDate__c, SBQQ__StartDate__c, group / quote SBQQ__StartDate__c", DERIVED,
       "The first date found. A one-time line gets it only when the line has its own date.", STANDARD),
    _r("EndDate", "SBQQ__EffectiveEndDate__c, SBQQ__EndDate__c, group / quote SBQQ__EndDate__c", DERIVED,
       "Subscriptions: the first date found, else start + term - 1 day (D-53). A line ramp's first segment is created "
       "with the last segment's end date.", STANDARD),
    _r("SubscriptionTerm", "SBQQ__EffectiveSubscriptionTerm__c, SBQQ__SubscriptionTerm__c (line, group, quote)", DERIVED,
       "Term subscriptions: whole months between the dates, else the CPQ term (D-54). A native line ramp carries the "
       "whole schedule (12 x years). Not sent for evergreen.", STANDARD),
    _r("BillingFrequency", "SBQQ__BillingFrequency__c (line, else quote)", DERIVED,
       "Subscriptions. Monthly, Quarterly and Annual are copied; Semiannual becomes Semi-Annual. Other values are held.",
       STANDARD),
    _r("PeriodBoundary", None, CONSTANT, "Anniversary, for subscriptions.", STANDARD, BUNDLE_RAMP),
    _r("QuoteLineGroupId", "SBQQ__Group__c", LOOKUP, "The RCA group created from the line's CPQ group.",
       STANDARD, GROUP_RAMP, BUNDLE_RAMP),
    _r("SegmentName", "SBQQ__SegmentLabel__c", DIRECT, "Ramp (MDQ) segment lines only.", LINE_RAMP, GROUP_RAMP),
    _r("UnitPriceUplift", None, CONSTANT, "Cleared (a stored 0 becomes empty) on a line ramp's first segment before RCA "
                                          "builds the ramp. A nonzero uplift holds the quote.", LINE_RAMP),
    # bundle ramp (Phase 20): one copy of every bundle line per year
    _r("StartDate", None, DERIVED, "The year's start date.", BUNDLE_RAMP),
    _r("EndDate", None, DERIVED, "The year's end date.", BUNDLE_RAMP),
    _r("SubscriptionTerm", None, CONSTANT, "12.", BUNDLE_RAMP),
    _r("BillingFrequency", None, CONSTANT, "Annual.", BUNDLE_RAMP),
    _r("UnitPrice", "SBQQ__NetTotal__c", DERIVED, "The year's share of the CPQ total / quantity: equal whole-cent shares, "
                                                  "the remainder in the last year (D-105).", BUNDLE_RAMP),
    _r("CPQ_Final_Price__c", "SBQQ__NetTotal__c", DERIVED, "Same as the year's unit price.", BUNDLE_RAMP),
    _r("Product2Id", "SBQQ__Product__c", LOOKUP, "As on a standard quote.", BUNDLE_RAMP),
    _r("PricebookEntryId", "SBQQ__Product__c", LOOKUP, "As on a standard quote.", BUNDLE_RAMP),
    # amendment quote (Phase 34)
    _r("QuoteActionId", None, GENERATED, "The quote action the line belongs to (see Quote Action).", AMENDMENT_QUOTE),
    _r("Quantity", "SBQQ__EffectiveQuantity__c", DIRECT, "The change (+5, -3, ...).", AMENDMENT_QUOTE),
    _r("StartQuantity", "SBQQ__PriorQuantity__c", DIRECT, "The quantity before the change. Must equal the RCA asset's "
                                                          "quantity.", AMENDMENT_QUOTE),
    _r("UnitPrice", "SBQQ__NetPrice__c, SBQQ__ProrateMultiplier__c", DERIVED,
       "Amend / Cancel: the migrated RCA order line's unit price. Add: net price / prorate multiplier for subscriptions. "
       "Only a starting value: the pricing procedure sets the total from CPQ_Net_Total_Per_Unit__c.", AMENDMENT_QUOTE),
    _r("StartDate", "SBQQ__EffectiveStartDate__c, SBQQ__StartDate__c, quote SBQQ__StartDate__c", DERIVED,
       "The first date found.", AMENDMENT_QUOTE),
    _r("EndDate", "SBQQ__EffectiveEndDate__c, SBQQ__EndDate__c, quote SBQQ__EndDate__c", DERIVED,
       "The first date found, else the RCA asset's end date. Must match the asset's end date.", AMENDMENT_QUOTE),
    _r("BillingFrequency", None, DERIVED, "Amend / Cancel: from the migrated RCA order line. Add: Annual.", AMENDMENT_QUOTE),
    _r("PeriodBoundary", None, DERIVED, "Amend / Cancel: from the migrated RCA order line. Add: Anniversary.",
       AMENDMENT_QUOTE),
    _r("CPQ_Net_Total__c", "SBQQ__NetTotal__c", DIRECT, "Kept for the record (D-144).", AMENDMENT_QUOTE),
    _r("CPQ_Net_Total_Per_Unit__c", "SBQQ__NetTotal__c, SBQQ__EffectiveQuantity__c", DERIVED,
       "Net total / change. Pricing procedure V3 sets the line total to it x quantity, so the line equals CPQ (D-148).",
       AMENDMENT_QUOTE),
    _r("CPQ_Final_Price__c", "SBQQ__NetTotal__c, SBQQ__EffectiveQuantity__c", DERIVED,
       "Net total / change, rounded to cents.", AMENDMENT_QUOTE),
))

QUOTE_LINE_GROUP = ObjectMapping("quote_line_group", "Quote Line Group", "SBQQ__QuoteLineGroup__c", "QuoteLineGroup", (
    _r("QuoteId", None, GENERATED, "The migrated RCA quote.", STANDARD, GROUP_RAMP, BUNDLE_RAMP),
    _r("Name", "Name", DIRECT, "Copied. A bundle ramp's groups are named 'Year n'; the schedule parents are named 'Ramp "
                               "schedule n' / 'Bundle ramp schedule'.", STANDARD, GROUP_RAMP, BUNDLE_RAMP),
    _r("StartDate", "SBQQ__StartDate__c", DIRECT, "Copied. A bundle ramp's groups get the year's dates.",
       STANDARD, GROUP_RAMP, BUNDLE_RAMP),
    _r("EndDate", "SBQQ__EndDate__c", DIRECT, "Copied.", STANDARD, GROUP_RAMP, BUNDLE_RAMP),
    _r("Discount", "SBQQ__AdditionalDiscountRate__c", DIRECT, "The group's additional discount.", STANDARD, GROUP_RAMP),
    _r("Type", None, CONSTANT, "RampScheduleGroup on the schedule parent created for a group ramp or a bundle ramp.",
       GROUP_RAMP, BUNDLE_RAMP),
    _r("ParentQuoteLineGroupId", None, GENERATED, "The first year's group points to its ramp schedule parent; RCA links "
                                                  "the years it creates.", GROUP_RAMP, BUNDLE_RAMP),
    _r("IsRamped, SegmentType, SortOrder", None, CONSTANT,
       "Set through RCA's group ramp call (Place Sales Transaction): ramped, Yearly, 1.", GROUP_RAMP, BUNDLE_RAMP),
))

QUOTE_LINE_RELATIONSHIP = ObjectMapping("quote_line_relationship", "Quote Line Relationship", "SBQQ__QuoteLine__c",
                                        "QuoteLineRelationship", (
    _r("AssociatedQuoteLineId", "Id", GENERATED, "The RCA line of the bundle option.", STANDARD, BUNDLE_RAMP),
    _r("MainQuoteLineId", "SBQQ__RequiredBy__c", LOOKUP, "The RCA line of the option's parent. In a bundle ramp, the "
                                                         "parent's copy of the same year.", STANDARD, BUNDLE_RAMP),
    _r("RootQuoteLineId", "SBQQ__RequiredBy__c", DERIVED, "The RCA line at the top of the SBQQ__RequiredBy__c chain.",
       STANDARD, BUNDLE_RAMP),
    _r("ProductRelatedComponentId", "SBQQ__ProductOption__c", LOOKUP,
       "The one RCA ProductRelatedComponent for (parent product, option product).", STANDARD, BUNDLE_RAMP),
    _r("ProductRelationshipTypeId", None, LOOKUP, "From that component.", STANDARD, BUNDLE_RAMP),
    _r("AssociatedQuantScaleMethod", "SBQQ__OptionType__c", DERIVED,
       "From the component. Must match CPQ: Component = Proportional, Accessory / Related Product = Constant.",
       STANDARD, BUNDLE_RAMP),
    _r("AssociatedQuoteLinePricing", "SBQQ__Bundled__c", DERIVED,
       "IncludedInBundlePrice when the option is bundled, else NotIncludedInBundlePrice.", STANDARD, BUNDLE_RAMP),
))

QUOTE_LINE_ATTRIBUTE = ObjectMapping("quote_line_attribute", "Quote Line Attribute", "SBQQ__ConfigurationAttribute__c",
                                     "QuoteLineItemAttribute", (
    _r("QuoteLineItemId", None, GENERATED, "The RCA quote line.", STANDARD),
    _r("AttributeDefinitionId", "SBQQ__TargetField__c", LOOKUP,
       "The RCA attribute definition configured for the CPQ product and field in QUOTE_ATTRIBUTE_MAPPINGS (service "
       "settings). A product with an attribute and no mapping fails with PRODUCT_NOT_MAPPED.", STANDARD),
    _r("AttributeValue", "The quote line field the attribute writes (e.g. SBQQ__Discount__c)", DIRECT,
       "Text and number attributes.", STANDARD),
    _r("AttributePicklistValueId", "The quote line field the attribute writes", LOOKUP,
       "Picklist attributes: the RCA picklist value mapped in QUOTE_ATTRIBUTE_MAPPINGS.", STANDARD),
))

QUOTE_ACTION = ObjectMapping("quote_action", "Quote Action", "SBQQ__QuoteLine__c", "QuoteAction", (
    _r("QuoteId", None, GENERATED, "The migrated RCA amendment quote.", AMENDMENT_QUOTE),
    _r("Type", "SBQQ__Quantity__c, SBQQ__UpgradedSubscription__c", DERIVED,
       "Amend for a quantity change, Cancel when the new quantity is 0, Add for new products (one Add action for all).",
       AMENDMENT_QUOTE),
    _r("SourceAssetId", "SBQQ__UpgradedSubscription__c", LOOKUP,
       "Amend / Cancel: the RCA asset of the entitlement. CPQ subscription -> its order line -> root of the "
       "SBQQ__RevisedOrderProduct__c chain -> the migrated RCA order line -> its asset.", AMENDMENT_QUOTE),
))

# ------------------------------------------------------------------ Contract migration (POST /v1/contract-migrations)

CONTRACT = ObjectMapping("contract", "Contract", "Contract", "Contract", (
    _r("AccountId", "AccountId", DIRECT, "Copied.", INITIAL),
    _r("Name", "ContractNumber", DERIVED, "'Migrated from CPQ contract #<number>'.", INITIAL),
    _r("StartDate", "StartDate", DIRECT, "Copied.", INITIAL),
    _r("ContractTerm", "ContractTerm", DIRECT, "Copied (months).", INITIAL),
    _r("Status", None, CONSTANT, "Created as Draft, then Activated before its orders (D-129).", INITIAL),
    _r("Legacy_CPQ_Contract__c", "Id", DIRECT, "Key: the CPQ contract Id. One RCA contract per CPQ contract (D-112).",
       INITIAL),
    _r("Description", "Id", DERIVED, "'Created by the CPQ to RCA contract migration from CPQ contract <Id>'.", INITIAL),
    _r("Migrated_To_RCA_Contract__c", None, GENERATED,
       "Written on the SOURCE CPQ contract, last, once everything matches: the new RCA contract (D-117).", INITIAL),
    _r("RCA_Managed__c", None, CONSTANT,
       "In-place mode (CONTRACT_REUSE_SOURCE, D-158): no new contract is created; the CPQ contract itself carries the RCA "
       "orders and assets and gets true, last, once everything matches. It then shows the RCA page (D-160).", INITIAL),
))

ORDER = ObjectMapping("order", "Order", "Order", "Order", (
    _r("AccountId", "Contract.AccountId", DIRECT, "The contract's account.", INITIAL, AMENDMENT_ORDER),
    _r("Name", "OrderNumber", DERIVED, "'Migrated from CPQ order #<number>'.", INITIAL),
    _r("Name", "OrderNumber", DERIVED, "'Migrated from CPQ amendment order #<number>'.", AMENDMENT_ORDER),
    _r("EffectiveDate", "EffectiveDate", DIRECT, "Copied: the order is backdated to the CPQ date (D-110).",
       INITIAL, AMENDMENT_ORDER),
    _r("Status", None, CONSTANT, "Created as Draft; Activated after the price check. RCA creates the assets on "
                                 "activation.", INITIAL, AMENDMENT_ORDER),
    _r("Pricebook2Id", "Pricebook2Id", DIRECT, "Copied.", INITIAL, AMENDMENT_ORDER),
    _r("Legacy_CPQ_Order__c", "Id", DIRECT, "Key: the CPQ order Id.", INITIAL, AMENDMENT_ORDER),
    _r("BillToContactId", "BillToContactId, quote SBQQ__PrimaryContact__c", DERIVED,
       "The CPQ order's bill-to, else the CPQ quote's primary contact, else CONTRACT_DEFAULT_BILL_TO_CONTACT_ID; with "
       "none the contract is blocked (D-138). Amendment orders take the initial sale's.", INITIAL, AMENDMENT_ORDER),
    *_address("", (INITIAL, AMENDMENT_ORDER), "Copied when present. Amendment orders take the initial sale's."),
    _r("ShipToContactId", "ShipToContactId", DIRECT, "Copied when present. Amendment orders take the initial sale's.",
       INITIAL, AMENDMENT_ORDER),
    _r("ContractId", None, GENERATED, "The new RCA contract; in-place mode (D-158), the CPQ contract itself.",
       INITIAL, AMENDMENT_ORDER),
    _r("Migration_Job__c", None, GENERATED, "The migration job.", INITIAL, AMENDMENT_ORDER),
    # Phase 39 (D-159): links back to the CPQ history
    _r("Migrated_From_CPQ_Order__c", "Id", DIRECT, "Lookup to the CPQ order this RCA order was migrated from.",
       INITIAL, AMENDMENT_ORDER),
    _r("Migrated_From_CPQ_Quote__c", "SBQQ__Quote__c", DIRECT, "Lookup to the CPQ quote of that CPQ order.",
       INITIAL, AMENDMENT_ORDER),
    _r("OpportunityId", "SBQQ__Quote__r.SBQQ__Opportunity2__c", LOOKUP,
       "The sales deal: the opportunity of the CPQ quote of that CPQ order (left empty when it has none).",
       INITIAL, AMENDMENT_ORDER),
))

ORDER_ITEM = ObjectMapping("order_item", "Order Product", "OrderItem", "OrderItem", (
    _r("OrderId", None, GENERATED, "The migrated RCA order.", INITIAL, AMENDMENT_ORDER),
    _r("OrderActionId", None, GENERATED, "The order action the line belongs to (see Order Action).",
       INITIAL, AMENDMENT_ORDER),
    _r("Product2Id", "Product2Id", LOOKUP, "The one active RCA product whose Legacy_CPQ_Product__c is the CPQ product.",
       INITIAL, AMENDMENT_ORDER),
    _r("PricebookEntryId", "Product2Id", LOOKUP,
       "The active entry of the product's default selling model in the CPQ order's price book and currency.",
       INITIAL, AMENDMENT_ORDER),
    _r("Legacy_CPQ_Order_Item__c", "Id", DIRECT, "Key: the CPQ order product Id. MDQ ramp copies after year 1 and "
                                                 "'No Change' bundle parents have none.", INITIAL, AMENDMENT_ORDER),
    _r("Quantity", "Quantity", DIRECT, "Copied.", INITIAL),
    _r("ServiceDate", "ServiceDate", DIRECT, "Copied. An MDQ segment gets its own year's start.",
       INITIAL, MDQ, AMENDMENT_ORDER),
    _r("EndDate", "EndDate", DIRECT, "Subscriptions. Copied; an MDQ segment gets its year's end.", INITIAL, MDQ),
    _r("UnitPrice", "UnitPrice", DERIVED,
       "One-time: the CPQ unit price. Subscriptions: the CPQ unit price / the number of RCA pricing terms, so unit x "
       "quantity x terms = the CPQ total (D-128). A term that is not whole terms is blocked.", INITIAL, MDQ),
    _r("PricingTermCount", "ServiceDate, EndDate", DERIVED, "Subscriptions: whole RCA pricing terms in the line's months; "
                                                            "1 for an MDQ segment.", INITIAL, MDQ),
    _r("BillingFrequency2", None, DERIVED, "Subscriptions: from the selling model's term unit (Annual, Monthly, "
                                           "Quarterly, Semi-Annual).", INITIAL, AMENDMENT_ORDER),
    _r("PeriodBoundary", None, CONSTANT, "Anniversary, for subscriptions.", INITIAL, AMENDMENT_ORDER),
    # MDQ (Phase 31)
    _r("RampIdentifier", "SBQQ__SegmentKey__c", GENERATED, "'RDI' + a hash of (CPQ contract, segment key): one per "
                                                           "series.", MDQ),
    _r("SegmentIdentifier", "Id", GENERATED, "'SEG' + a hash of the CPQ line: one per segment.", MDQ),
    _r("SegmentType", None, CONSTANT, "Yearly.", MDQ),
    _r("SegmentName", "SBQQ__SegmentIndex__c", DERIVED, "'Year n': the segment's position in the series.", MDQ),
    _r("IsPrimarySegment", None, DERIVED, "true for year 1.", MDQ),
    # amendments (Phase 30 / 33)
    _r("Quantity", "Quantity", DIRECT, "The change (negative for a decrease or cancel). 0 on the 'No Change' bundle "
                                       "parent line RCA needs when a component is added.", AMENDMENT_ORDER),
    _r("StartQuantity", None, DERIVED, "The entitlement's quantity before the change.", AMENDMENT_ORDER),
    _r("UnitPrice", "UnitPrice", DERIVED,
       "Amend / Cancel: the entitlement's per-term price. Add: CPQ price / months x months per term (a day-based start "
       "value for a part month when CPQ totals are pinned).", AMENDMENT_ORDER),
    _r("EndDate", "EndDate", DERIVED, "Subscriptions: the entitlement's end date, else the CPQ line's.", AMENDMENT_ORDER),
    _r("CPQ_Net_Total__c", "TotalPrice", DIRECT, "Amend, Cancel and Add lines when CONTRACT_PIN_CPQ_TOTAL is on; kept for "
                                                 "the record (D-144).", AMENDMENT_ORDER),
    _r("CPQ_Net_Total_Per_Unit__c", "TotalPrice, Quantity", DERIVED,
       "Total / change. Pricing procedure V3 sets each priced part to it x quantity, so the line equals CPQ (D-148).",
       AMENDMENT_ORDER),
))

ORDER_ACTION = ObjectMapping("order_action", "Order Action", None, "OrderAction", (
    _r("OrderId", None, GENERATED, "The migrated RCA order.", INITIAL, AMENDMENT_ORDER),
    _r("Type", "SBQQ__ContractAction__c", DERIVED,
       "Add on the initial sale. Amendment orders: Amend (quantity change), Cancel (to 0), Add (new product) or No "
       "Change (bundle parent).", INITIAL, AMENDMENT_ORDER),
    _r("SourceAssetId", "SBQQ__RevisedOrderProduct__c", LOOKUP,
       "Amend / Cancel / No Change: the RCA asset of the entitlement (root of the SBQQ__RevisedOrderProduct__c chain).",
       AMENDMENT_ORDER),
))

ORDER_ITEM_RELATIONSHIP = ObjectMapping("order_item_relationship", "Order Product Relationship", "OrderItem",
                                        "OrderItemRelationship", (
    _r("MainOrderItemId", "SBQQ__RequiredBy__c", LOOKUP, "The RCA line of the bundle parent ('No Change' parent on an "
                                                         "amendment).", INITIAL, AMENDMENT_ORDER),
    _r("AssociatedOrderItemId", "Id", GENERATED, "The RCA line of the component.", INITIAL, AMENDMENT_ORDER),
    _r("RootOrderItemId", "SBQQ__RequiredBy__c", DERIVED, "The RCA line at the top of the bundle.",
       INITIAL, AMENDMENT_ORDER),
    _r("ProductRelatedComponentId", None, LOOKUP, "The RCA ProductRelatedComponent for (parent product, component "
                                                  "product).", INITIAL, AMENDMENT_ORDER),
    _r("ProductRelationshipTypeId", None, LOOKUP, "From that component.", INITIAL, AMENDMENT_ORDER),
    _r("AssociatedOrderItemPricing", None, DERIVED, "IncludedInBundlePrice when the component's price is included in "
                                                    "the bundle, else NotIncludedInBundlePrice.", INITIAL, AMENDMENT_ORDER),
    _r("AssociatedQuantScaleMethod", None, LOOKUP, "From the component.", INITIAL, AMENDMENT_ORDER),
))

APP_USAGE = ObjectMapping("app_usage_assignment", "App Usage Assignment", None, "AppUsageAssignment", (
    _r("RecordId", None, GENERATED, "The RCA contract and each RCA order.", INITIAL, AMENDMENT_ORDER),
    _r("AppUsageType", None, CONSTANT, "RevenueLifecycleManagement.", INITIAL, AMENDMENT_ORDER),
))

PRODUCT = ObjectMapping("product", "Product", "Product2", "Product2", (
    *(_r(name, name, DIRECT, "Copy the source product value when populated.")
      for name in ("Name", "Description", "Family", "IsActive", "StockKeepingUnit", "QuantityUnitOfMeasure", "CurrencyIsoCode")),
    _r("ProductCode", "ProductCode", DERIVED, "Copy the code with the optional configured prefix."),
    _r("Legacy_CPQ_Product__c", "Id", LOOKUP, "Link the new product to its CPQ source."),
    _r("Type", None, DERIVED, "Bundle for products with CPQ features or options."),
    _r("ConfigureDuringSale", "SBQQ__ConfigurationType__c", DERIVED, "Configure supported bundles after loading components."),
    _r("IsSoldOnlyWithOtherProds", "SBQQ__Component__c", DERIVED, "Restrict component-only products to bundled selling."),
))

PARTITIONS: tuple[Partition, ...] = (
    Partition("quote", "Quote Migration", "/v1/migrations",
              "CPQ quotes become RCA quotes. Draft amendment quotes become RCA amendment quotes of the migrated contract "
              "(Phase 34). After a batch, /v1/reprices reprices the migrated quotes: it writes no mapped field.",
              (QUOTE, QUOTE_LINE, QUOTE_LINE_GROUP, QUOTE_LINE_RELATIONSHIP, QUOTE_LINE_ATTRIBUTE, QUOTE_ACTION)),
    Partition("contract", "Contract Migration", "/v1/contract-migrations",
              "A CPQ contract becomes a new RCA contract with a backdated initial order and one change order per CPQ "
              "amendment. RCA creates the assets when each order is activated; the migration writes no asset.",
              (CONTRACT, ORDER, ORDER_ITEM, ORDER_ACTION, ORDER_ITEM_RELATIONSHIP, APP_USAGE)),
    Partition("product", "Product Migration", "/v1/product-migrations",
              "D1 maps CPQ catalog products to RCA and preserves previously linked products.",
              (PRODUCT,)),
)


def targets(partition: str, target_object: str) -> set[str]:
    """Every target field the catalog lists for an object (all paths)."""
    out = set()
    for p in PARTITIONS:
        if p.key != partition:
            continue
        for o in p.objects:
            if o.target_object == target_object:
                for row in o.rows:
                    out.update(name.strip() for name in row.target.split(","))
    return out


def as_json() -> dict:
    """GET /v1/mappings body: partitions -> objects -> rows, in display order."""
    return {"partitions": [{
        "key": p.key, "label": p.label, "endpoint": p.endpoint, "description": p.description,
        "objects": [{
            "key": o.key, "label": o.label, "sourceObject": o.source_object, "targetObject": o.target_object,
            "rows": [{"key": f"{o.key}:{i}", "origin": "builtin", "targetField": r.target, "sourceField": r.source,
                      "kind": r.kind, "paths": list(r.paths), "description": r.description}
                     for i, r in enumerate(o.rows, start=1)],
        } for o in p.objects],
    } for p in PARTITIONS]}
