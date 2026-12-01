"""Render sanitized admin and integration field describes as Markdown."""
import argparse
import json
from pathlib import Path

SOURCE_OBJECTS = {
    "SBQQ__Quote__c": "Quote",
    "SBQQ__QuoteLine__c": "QuoteLineItem",
    "SBQQ__QuoteLineGroup__c": "QuoteLineGroup",
    "SBQQ__ConfigurationAttribute__c": "QuoteLineItemAttribute",
    "SBQQ__ProductOption__c": "ProductRelatedComponent",
    "SBQQ__Dimension__c": "QuoteLineItem",
}
SYSTEM_FIELDS = {"Id", "IsDeleted", "CreatedDate", "CreatedById", "LastModifiedDate", "LastModifiedById",
                 "SystemModstamp", "LastViewedDate", "LastReferencedDate", "OwnerId"}
SCOPE_PARTS = ("Contract__", "Asset__", "UpgradedSubscription", "RenewedSubscription", "OrderBy", "OrderGroup", "OrderProduct")
MAPPINGS = {
    "SBQQ__Quote__c": {
        "Id": ("Quote.Legacy_Quote__c", "Existing external key"),
        "SBQQ__Opportunity2__c": ("Quote.OpportunityId", "Resolve shared ID"),
        "SBQQ__PrimaryContact__c": ("Quote.ContactId", "Resolve shared ID"),
        "SBQQ__PricebookId__c": ("Quote.Pricebook2Id", "Resolve a single compatible book"),
        "SBQQ__PaymentTerms__c": ("Quote.Payment_Term__c", "Existing custom text"),
        "SBQQ__Type__c": ("Migration_Job__c.Mapping_Snapshot__c", "Source classification"),
        "SBQQ__Ordered__c": ("Migration_Job__c.Mapping_Snapshot__c", "Source classification"),
        "SBQQ__LineItemsGrouped__c": ("QuoteLineGroup", "Resolve native structure"),
        "SBQQ__StartDate__c": ("Quote.StartDate", "Header is read-only to integration. Use effective line dates"),
        "SBQQ__EndDate__c": ("QuoteLineItem.EndDate", "Inherited date candidate"),
        "SBQQ__SubscriptionTerm__c": ("QuoteLineItem.SubscriptionTerm", "Inherited term candidate"),
        "SBQQ__NetAmount__c": ("Quote.Subtotal", "Engine result verified after reprice"),
    },
    "SBQQ__QuoteLine__c": {
        "Id": ("QuoteLineItem.Legacy_Quote_Line__c", "Existing external key"),
        "SBQQ__Quote__c": ("QuoteLineItem.QuoteId", "Resolve quote"),
        "SBQQ__Product__c": ("QuoteLineItem.Product2Id", "Resolve active product"),
        "SBQQ__PricebookEntryId__c": ("QuoteLineItem.PricebookEntryId", "Resolve target book, currency and selling model"),
        "SBQQ__Quantity__c": ("QuoteLineItem.Quantity", "Copy after verifying commercial meaning"),
        "SBQQ__EffectiveQuantity__c": ("QuoteLineItem.Quantity", "Check quantity semantics"),
        "SBQQ__NetPrice__c": ("QuoteLineItem.UnitPrice", "Sales price. Normalize only for a verified pricing basis"),
        "SBQQ__NetTotal__c": ("QuoteLineItem.TotalPrice", "Engine result verified after reprice"),
        "SBQQ__ListPrice__c": ("QuoteLineItem.ListPrice", "Target list price comes from the RCA catalog"),
        "SBQQ__Discount__c": ("QuoteLineItem.CPQ_Discount__c", "Existing custom percentage"),
        "SBQQ__Group__c": ("QuoteLineItem.QuoteLineGroupId", "Resolve group membership"),
        "SBQQ__RequiredBy__c": ("QuoteLineRelationship.MainQuoteLineId", "Resolve parent and root"),
        "SBQQ__ProductOption__c": ("QuoteLineRelationship.ProductRelatedComponentId", "Resolve configured component"),
        "SBQQ__Bundled__c": ("QuoteLineRelationship.AssociatedQuoteLinePricing", "Resolve price inclusion"),
        "SBQQ__OptionType__c": ("QuoteLineRelationship.AssociatedQuantScaleMethod", "Verify quantity scaling"),
        "SBQQ__SegmentKey__c": ("QuoteLineItem.RampIdentifier", "Generate native ramp identity"),
        "SBQQ__SegmentIndex__c": ("QuoteLineItem.SegmentIdentifier", "Resolve native segment identity"),
        "SBQQ__SegmentLabel__c": ("QuoteLineItem.SegmentName", "Verify storage of source label"),
        "SBQQ__SubscriptionPricing__c": ("ProductSellingModel.SellingModelType", "Translate existing catalog meaning"),
        "SBQQ__SubscriptionType__c": ("ProductSellingModel.SellingModelType", "Resolve target selling model"),
    },
    "SBQQ__QuoteLineGroup__c": {
        "SBQQ__Quote__c": ("QuoteLineGroup.QuoteId", "Resolve quote"),
        "SBQQ__AdditionalDiscountRate__c": ("QuoteLineGroup.Discount", "Verify pricing effect"),
        "SBQQ__SubscriptionTerm__c": ("QuoteLineItem.SubscriptionTerm", "Used in line term resolution"),
    },
    "SBQQ__ConfigurationAttribute__c": {
        "SBQQ__TargetField__c": ("QuoteLineItemAttribute.AttributeDefinitionId", "Resolve catalog crosswalk"),
        "SBQQ__Product__c": ("QuoteLineItemAttribute.QuoteLineItemId", "Resolve configured line"),
    },
    "SBQQ__ProductOption__c": {
        "Id": ("QuoteLineRelationship.ProductRelatedComponentId", "Resolve native component identity"),
        "SBQQ__ConfiguredSKU__c": ("ProductRelatedComponent.ParentProductId", "Existing catalog prerequisite"),
        "SBQQ__OptionalSKU__c": ("ProductRelatedComponent.ChildProductId", "Existing catalog prerequisite"),
        "SBQQ__Required__c": ("ProductRelatedComponent.IsComponentRequired", "Existing catalog prerequisite"),
        "SBQQ__QuantityEditable__c": ("ProductRelatedComponent.IsQuantityEditable", "Existing catalog prerequisite"),
    },
}
DIRECT = {
    "SBQQ__Quote__c": ("Status", "ExpirationDate", "BillingName", "BillingStreet", "BillingCity", "BillingState",
                       "BillingPostalCode", "BillingCountry", "ShippingName", "ShippingStreet", "ShippingCity",
                       "ShippingState", "ShippingPostalCode", "ShippingCountry"),
    "SBQQ__QuoteLine__c": ("StartDate", "EndDate", "SubscriptionTerm", "BillingFrequency"),
    "SBQQ__QuoteLineGroup__c": ("StartDate", "EndDate"),
}


def fields(describe):
    return {row["name"]: row for row in describe.get("fields", []) if row}


def kind(field):
    if not field["custom"]:
        return "Standard"
    return "Managed custom" if field["name"].count("__") > 1 else "Org custom"


def access(field):
    if field is None:
        return "Unavailable"
    writable = [label for name, label in (("createable", "Create"), ("updateable", "Update")) if field[name]]
    return " / ".join(writable) or "Read-only"


def mapping(obj, name, target_obj, target_fields):
    declared = MAPPINGS.get(obj, {}).get(name)
    if declared:
        return declared
    if name in SYSTEM_FIELDS:
        return "", "System metadata. RCA owns destination values"
    if any(part in name for part in SCOPE_PARTS):
        return "", "Outside the quote-only scope"
    stem = name.removeprefix("SBQQ__").removesuffix("__c") if name.startswith("SBQQ__") else name
    if stem in DIRECT.get(obj, ()) or stem in {"Name", "CurrencyIsoCode"} and stem in target_fields:
        return f"{target_obj}.{stem}", "Mapped or derived from the quote"
    if obj == "SBQQ__QuoteLine__c" and stem in {"EffectiveStartDate", "EffectiveEndDate", "EffectiveSubscriptionTerm"}:
        return f"{target_obj}.{stem.removeprefix('Effective')}", "Use the effective source value"
    existing = next((field for field in target_fields if field.casefold() == stem.casefold()), None)
    if existing:
        return f"{target_obj}.{existing}", "Field exists. Semantic equivalence is unverified"
    return "", "No mapped equivalent identified"


def render(describes, date):
    admin = {obj: fields(item.get("cpq2rca", {})) for obj, item in describes.items()}
    integration = {obj: fields(item.get("cpq2rca-migint", {})) for obj, item in describes.items()}
    yield "# Phase 19 field inventory"
    yield ""
    yield f"**Org** cpq2rca · **API** v68.0 · **Describe date** {date}"
    yield ""
    yield ("Admin descriptions establish field presence. Integration descriptions establish visibility and "
           "write flags. Field visibility does not establish API behavior or semantic equivalence. "
           "The source tables include every admin-visible field on the quote-specific CPQ objects.")
    yield ""
    yield "| Object | Admin fields | Integration fields | Integration describe |"
    yield "|---|---:|---:|---|"
    for obj, pair in describes.items():
        outcome = pair.get("cpq2rca-migint", {}).get("error") or "Available"
        yield f"| {obj} | {len(admin[obj])} | {len(integration[obj])} | {outcome} |"

    for obj, target_obj in SOURCE_OBJECTS.items():
        yield f"\n## {obj}\n"
        yield "| CPQ field | Type and kind | Integration | RCA equivalent or reference | RCA integration | Disposition |"
        yield "|---|---|---|---|---|---|"
        for name, meta in sorted(admin.get(obj, {}).items()):
            target, disposition = mapping(obj, name, target_obj, admin.get(target_obj, {}))
            target_access = "—"
            if "." in target:
                owner, api = target.split(".", 1)
                observed = admin.get(owner, {}).get(api)
                if observed:
                    target += f" ({kind(observed)})"
                    target_access = access(integration.get(owner, {}).get(api))
                elif owner == "Migration_Job__c":
                    target += " (Org custom)"
                    target_access = "Existing tracking"
                else:
                    target_access = "Absent from target describe"
            source_access = "Readable" if name in integration[obj] else "Unavailable"
            yield f"| {name} | {meta['type']} · {kind(meta)} | {source_access} | {target or '—'} | {target_access} | {disposition} |"

    for obj in (name for name in describes if name not in SOURCE_OBJECTS):
        yield f"\n## {obj}\n"
        yield "| Field | Type and kind | Integration access |"
        yield "|---|---|---|"
        for name, meta in sorted(admin[obj].items()):
            yield f"| {name} | {meta['type']} · {kind(meta)} | {access(integration[obj].get(name))} |"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("describe_export", type=Path)
    parser.add_argument("markdown", type=Path)
    parser.add_argument("--date", required=True)
    args = parser.parse_args()
    descriptions = json.loads(args.describe_export.read_text(encoding="utf-8-sig"))
    args.markdown.write_text("\n".join(render(descriptions, args.date)) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
