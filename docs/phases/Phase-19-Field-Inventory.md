# Phase 19 field inventory

**Org** cpq2rca · **API** v68.0 · **Describe date** 2026-11-27

Admin descriptions establish field presence. Integration descriptions establish visibility and write flags. Field visibility does not establish API behavior or semantic equivalence. The source tables include every admin-visible field on the quote-specific CPQ objects.

| Object | Admin fields | Integration fields | Integration describe |
|---|---:|---:|---|
| SBQQ__Quote__c | 90 | 87 | Available |
| SBQQ__QuoteLine__c | 144 | 129 | Available |
| SBQQ__QuoteLineGroup__c | 29 | 0 | NOT_FOUND |
| SBQQ__ConfigurationAttribute__c | 29 | 0 | NOT_FOUND |
| SBQQ__ProductOption__c | 48 | 0 | NOT_FOUND |
| SBQQ__Dimension__c | 24 | 0 | NOT_FOUND |
| Quote | 121 | 73 | Available |
| QuoteLineItem | 109 | 92 | Available |
| QuoteLineGroup | 33 | 31 | Available |
| QuoteLineRelationship | 21 | 21 | Available |
| QuoteLineItemAttribute | 13 | 13 | Available |
| Product2 | 118 | 105 | Available |
| ProductSellingModel | 15 | 15 | Available |
| ProductSellingModelOption | 14 | 14 | Available |
| ProductRelatedComponent | 30 | 30 | Available |
| AttributeDefinition | 25 | 25 | Available |
| AttributePicklistValue | 19 | 19 | Available |
| PricebookEntry | 18 | 17 | Available |
| CurrencyType | 11 | 11 | Available |

## SBQQ__Quote__c

| CPQ field | Type and kind | Integration | RCA equivalent or reference | RCA integration | Disposition |
|---|---|---|---|---|---|
| CreatedById | reference · Standard | Readable | — | — | System metadata. RCA owns destination values |
| CreatedDate | datetime · Standard | Readable | — | — | System metadata. RCA owns destination values |
| CurrencyIsoCode | picklist · Standard | Readable | Quote.CurrencyIsoCode (Standard) | Create / Update | Mapped or derived from the quote |
| Id | id · Standard | Readable | Quote.Legacy_Quote__c (Org custom) | Create / Update | Existing external key |
| IsDeleted | boolean · Standard | Readable | — | — | System metadata. RCA owns destination values |
| LastActivityDate | date · Standard | Readable | — | — | No mapped equivalent identified |
| LastModifiedById | reference · Standard | Readable | — | — | System metadata. RCA owns destination values |
| LastModifiedDate | datetime · Standard | Readable | — | — | System metadata. RCA owns destination values |
| LastReferencedDate | datetime · Standard | Readable | — | — | System metadata. RCA owns destination values |
| LastViewedDate | datetime · Standard | Readable | — | — | System metadata. RCA owns destination values |
| Name | string · Standard | Readable | Quote.Name (Standard) | Create / Update | Mapped or derived from the quote |
| OwnerId | reference · Standard | Readable | — | — | System metadata. RCA owns destination values |
| SBQQ__Account__c | reference · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__AdditionalDiscountAmount__c | currency · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__AverageCustomerDiscount__c | percent · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__AveragePartnerDiscount__c | percent · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__BillingCity__c | string · Managed custom | Readable | Quote.BillingCity (Standard) | Create / Update | Mapped or derived from the quote |
| SBQQ__BillingCountry__c | string · Managed custom | Readable | Quote.BillingCountry (Standard) | Create / Update | Mapped or derived from the quote |
| SBQQ__BillingFrequency__c | picklist · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__BillingName__c | string · Managed custom | Readable | Quote.BillingName (Standard) | Create / Update | Mapped or derived from the quote |
| SBQQ__BillingPostalCode__c | string · Managed custom | Readable | Quote.BillingPostalCode (Standard) | Create / Update | Mapped or derived from the quote |
| SBQQ__BillingState__c | string · Managed custom | Readable | Quote.BillingState (Standard) | Create / Update | Mapped or derived from the quote |
| SBQQ__BillingStreet__c | textarea · Managed custom | Readable | Quote.BillingStreet (Standard) | Create / Update | Mapped or derived from the quote |
| SBQQ__ConsumptionRateOverride__c | boolean · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__ContractingMethod__c | picklist · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__CustomerAmount__c | currency · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__CustomerDiscount__c | percent · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__DaysQuoteOpen__c | double · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__DefaultTemplate__c | reference · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__DeliveryMethod__c | picklist · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__DistributorDiscount__c | percent · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__Distributor__c | reference · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__DocumentStatus__c | picklist · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__EmailTemplateId__c | string · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__EndDate__c | date · Managed custom | Readable | QuoteLineItem.EndDate (Standard) | Create / Update | Inherited date candidate |
| SBQQ__ExpirationDate__c | date · Managed custom | Readable | Quote.ExpirationDate (Standard) | Create / Update | Mapped or derived from the quote |
| SBQQ__FirstSegmentTermEndDate__c | date · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__GenerateContractedPrice__c | picklist · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__Introduction__c | textarea · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__Key__c | string · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__LastCalculatedOn__c | datetime · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__LastSavedOn__c | datetime · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__LineItemCount__c | double · Managed custom | Readable | Quote.LineItemCount (Standard) | Read-only | Field exists. Semantic equivalence is unverified |
| SBQQ__LineItemsGrouped__c | boolean · Managed custom | Readable | QuoteLineGroup | — | Resolve native structure |
| SBQQ__LineItemsPrinted__c | boolean · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__ListAmount__c | currency · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__MarkupRate__c | percent · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__MasterContract__c | reference · Managed custom | Unavailable | — | — | Outside the quote-only scope |
| SBQQ__MasterEvergreenContract__c | reference · Managed custom | Unavailable | — | — | Outside the quote-only scope |
| SBQQ__NetAmount__c | currency · Managed custom | Readable | Quote.Subtotal (Standard) | Read-only | Engine result verified after reprice |
| SBQQ__Notes__c | textarea · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__Opportunity2__c | reference · Managed custom | Readable | Quote.OpportunityId (Standard) | Create / Update | Resolve shared ID |
| SBQQ__OrderByQuoteLineGroup__c | boolean · Managed custom | Readable | — | — | Outside the quote-only scope |
| SBQQ__OrderBy__c | picklist · Managed custom | Readable | — | — | Outside the quote-only scope |
| SBQQ__OrderGroupID__c | string · Managed custom | Readable | — | — | Outside the quote-only scope |
| SBQQ__Ordered__c | boolean · Managed custom | Readable | Migration_Job__c.Mapping_Snapshot__c (Org custom) | Existing tracking | Source classification |
| SBQQ__OriginalQuote__c | reference · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__PaperSize__c | picklist · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__PartnerDiscount__c | percent · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__Partner__c | reference · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__PaymentTerms__c | picklist · Managed custom | Readable | Quote.Payment_Term__c (Org custom) | Create / Update | Existing custom text |
| SBQQ__PriceBook__c | reference · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__PricebookId__c | string · Managed custom | Readable | Quote.Pricebook2Id (Standard) | Create / Update | Resolve a single compatible book |
| SBQQ__PrimaryContact__c | reference · Managed custom | Readable | Quote.ContactId (Standard) | Create / Update | Resolve shared ID |
| SBQQ__Primary__c | boolean · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__ProrationDayOfMonth__c | picklist · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__QuoteLanguage__c | picklist · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__QuoteProcessId__c | string · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__QuoteTemplateId__c | string · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__RegularAmount__c | currency · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__RenewalTerm__c | double · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__RenewalUpliftRate__c | percent · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__SalesRep__c | reference · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__ShippingCity__c | string · Managed custom | Readable | Quote.ShippingCity (Standard) | Create / Update | Mapped or derived from the quote |
| SBQQ__ShippingCountry__c | string · Managed custom | Readable | Quote.ShippingCountry (Standard) | Create / Update | Mapped or derived from the quote |
| SBQQ__ShippingName__c | string · Managed custom | Readable | Quote.ShippingName (Standard) | Create / Update | Mapped or derived from the quote |
| SBQQ__ShippingPostalCode__c | string · Managed custom | Readable | Quote.ShippingPostalCode (Standard) | Create / Update | Mapped or derived from the quote |
| SBQQ__ShippingState__c | string · Managed custom | Readable | Quote.ShippingState (Standard) | Create / Update | Mapped or derived from the quote |
| SBQQ__ShippingStreet__c | textarea · Managed custom | Readable | Quote.ShippingStreet (Standard) | Create / Update | Mapped or derived from the quote |
| SBQQ__Source__c | reference · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__StartDate__c | date · Managed custom | Readable | Quote.StartDate (Standard) | Read-only | Header is read-only to integration. Use effective line dates |
| SBQQ__Status__c | picklist · Managed custom | Readable | Quote.Status (Standard) | Create / Update | Mapped or derived from the quote |
| SBQQ__SubscriptionTerm__c | double · Managed custom | Readable | QuoteLineItem.SubscriptionTerm (Standard) | Create / Update | Inherited term candidate |
| SBQQ__TargetCustomerAmount__c | currency · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__TotalCustomerDiscountAmount__c | currency · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__Type__c | picklist · Managed custom | Readable | Migration_Job__c.Mapping_Snapshot__c (Org custom) | Existing tracking | Source classification |
| SBQQ__Uncalculated__c | boolean · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__Unopened__c | boolean · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__WatermarkShown__c | boolean · Managed custom | Readable | — | — | No mapped equivalent identified |
| SystemModstamp | datetime · Standard | Readable | — | — | System metadata. RCA owns destination values |

## SBQQ__QuoteLine__c

| CPQ field | Type and kind | Integration | RCA equivalent or reference | RCA integration | Disposition |
|---|---|---|---|---|---|
| CreatedById | reference · Standard | Readable | — | — | System metadata. RCA owns destination values |
| CreatedDate | datetime · Standard | Readable | — | — | System metadata. RCA owns destination values |
| CurrencyIsoCode | picklist · Standard | Readable | QuoteLineItem.CurrencyIsoCode (Standard) | Read-only | Mapped or derived from the quote |
| Id | id · Standard | Readable | QuoteLineItem.Legacy_Quote_Line__c (Org custom) | Create / Update | Existing external key |
| IsDeleted | boolean · Standard | Readable | — | — | System metadata. RCA owns destination values |
| LastModifiedById | reference · Standard | Readable | — | — | System metadata. RCA owns destination values |
| LastModifiedDate | datetime · Standard | Readable | — | — | System metadata. RCA owns destination values |
| Name | string · Standard | Readable | — | — | No mapped equivalent identified |
| SBQQ__AdditionalDiscountAmount__c | currency · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__AdditionalDiscount__c | currency · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__AdditionalQuantity__c | double · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__AllowAssetRefund__c | boolean · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__BatchQuantity__c | double · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__BillingFrequency__c | picklist · Managed custom | Readable | QuoteLineItem.BillingFrequency (Standard) | Create / Update | Mapped or derived from the quote |
| SBQQ__BillingType__c | picklist · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__BlockPrice__c | reference · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__Bundle__c | boolean · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__BundledQuantity__c | double · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__Bundled__c | boolean · Managed custom | Readable | QuoteLineRelationship.AssociatedQuoteLinePricing (Standard) | Create / Update | Resolve price inclusion |
| SBQQ__CarryoverLine__c | boolean · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__ChargeType__c | picklist · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__ComponentCost__c | currency · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__ComponentDiscountedByPackage__c | boolean · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__ComponentListTotal__c | currency · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__ComponentSubscriptionScope__c | picklist · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__ComponentTotal__c | currency · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__ComponentUpliftedByPackage__c | boolean · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__ComponentVisibility__c | string · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__CompoundDiscountRate__c | percent · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__ConfigurationRequired__c | boolean · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__ContractedPrice__c | reference · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__CostEditable__c | boolean · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__Cost__c | reference · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__CustomerPrice__c | currency · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__CustomerTotal__c | currency · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__DefaultSubscriptionTerm__c | double · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__Description__c | textarea · Managed custom | Readable | QuoteLineItem.Description (Standard) | Create / Update | Field exists. Semantic equivalence is unverified |
| SBQQ__Dimension__c | reference · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__DiscountScheduleType__c | picklist · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__DiscountSchedule__c | reference · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__DiscountTier__c | reference · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__Discount__c | percent · Managed custom | Readable | QuoteLineItem.CPQ_Discount__c (Org custom) | Create / Update | Existing custom percentage |
| SBQQ__DistributorDiscount__c | percent · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__DynamicOptionId__c | string · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__EarliestValidAmendmentStartDate__c | date · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__EffectiveEndDate__c | date · Managed custom | Readable | QuoteLineItem.EndDate (Standard) | Create / Update | Use the effective source value |
| SBQQ__EffectiveQuantity__c | double · Managed custom | Readable | QuoteLineItem.Quantity (Standard) | Create / Update | Check quantity semantics |
| SBQQ__EffectiveStartDate__c | date · Managed custom | Readable | QuoteLineItem.StartDate (Standard) | Create / Update | Use the effective source value |
| SBQQ__EffectiveSubscriptionTerm__c | double · Managed custom | Readable | QuoteLineItem.SubscriptionTerm (Standard) | Create / Update | Use the effective source value |
| SBQQ__EndDate__c | date · Managed custom | Readable | QuoteLineItem.EndDate (Standard) | Create / Update | Mapped or derived from the quote |
| SBQQ__Existing__c | boolean · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__Favorite__c | reference · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__GenerateContractedPrice__c | picklist · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__GrossProfit__c | currency · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__Group__c | reference · Managed custom | Unavailable | QuoteLineItem.QuoteLineGroupId (Standard) | Create / Update | Resolve group membership |
| SBQQ__Guidance__c | percent · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__HasConsumptionSchedule__c | boolean · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__Hidden__c | boolean · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__Incomplete__c | boolean · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__ListPrice__c | currency · Managed custom | Readable | QuoteLineItem.ListPrice (Standard) | Read-only | Target list price comes from the RCA catalog |
| SBQQ__ListTotal__c | currency · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__MarkupAmount__c | currency · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__MarkupRate__c | percent · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__Markup__c | currency · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__MaximumPrice__c | currency · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__MinimumPrice__c | currency · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__NetPrice__c | currency · Managed custom | Readable | QuoteLineItem.UnitPrice (Standard) | Create / Update | Sales price. Normalize only for a verified pricing basis |
| SBQQ__NetTotal__c | currency · Managed custom | Readable | QuoteLineItem.TotalPrice (Standard) | Read-only | Engine result verified after reprice |
| SBQQ__NonDiscountable__c | boolean · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__NonPartnerDiscountable__c | boolean · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__Number__c | double · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__OptionDiscountAmount__c | currency · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__OptionDiscount__c | percent · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__OptionLevel__c | double · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__OptionType__c | picklist · Managed custom | Readable | QuoteLineRelationship.AssociatedQuantScaleMethod (Standard) | Create / Update | Verify quantity scaling |
| SBQQ__Optional__c | boolean · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__OriginalPrice__c | currency · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__OriginalQuoteLineId__c | string · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__OriginalUnitCost__c | currency · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__PackageCost__c | currency · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__PackageListTotal__c | currency · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__PackageProductCode__c | string · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__PackageProductDescription__c | textarea · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__PackageTotal__c | currency · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__PartnerDiscount__c | percent · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__PartnerPrice__c | currency · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__PartnerTotal__c | currency · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__PreviousSegmentPrice__c | currency · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__PreviousSegmentUplift__c | currency · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__PriceEditable__c | boolean · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__PricebookEntryId__c | string · Managed custom | Readable | QuoteLineItem.PricebookEntryId (Standard) | Create | Resolve target book, currency and selling model |
| SBQQ__PricingMethodEditable__c | boolean · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__PricingMethod__c | picklist · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__PriorQuantity__c | double · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__ProductCode__c | string · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__ProductFamily__c | string · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__ProductName__c | string · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__ProductOption__c | reference · Managed custom | Unavailable | QuoteLineRelationship.ProductRelatedComponentId (Standard) | Create | Resolve configured component |
| SBQQ__ProductSubscriptionType__c | picklist · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__Product__c | reference · Managed custom | Readable | QuoteLineItem.Product2Id (Standard) | Create | Resolve active product |
| SBQQ__ProrateMultiplier__c | double · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__ProratedListPrice__c | currency · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__ProratedPrice__c | currency · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__Quantity__c | double · Managed custom | Readable | QuoteLineItem.Quantity (Standard) | Create / Update | Copy after verifying commercial meaning |
| SBQQ__Quote__c | reference · Managed custom | Readable | QuoteLineItem.QuoteId (Standard) | Create | Resolve quote |
| SBQQ__RegularPrice__c | currency · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__RegularTotal__c | currency · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__Renewal__c | boolean · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__RenewedAsset__c | reference · Managed custom | Unavailable | — | — | Outside the quote-only scope |
| SBQQ__RenewedSubscription__c | reference · Managed custom | Unavailable | — | — | Outside the quote-only scope |
| SBQQ__RequiredBy__c | reference · Managed custom | Readable | QuoteLineRelationship.MainQuoteLineId (Standard) | Create | Resolve parent and root |
| SBQQ__SegmentIndex__c | double · Managed custom | Readable | QuoteLineItem.SegmentIdentifier (Standard) | Create / Update | Resolve native segment identity |
| SBQQ__SegmentKey__c | string · Managed custom | Readable | QuoteLineItem.RampIdentifier (Standard) | Create / Update | Generate native ramp identity |
| SBQQ__SegmentLabel__c | string · Managed custom | Readable | QuoteLineItem.SegmentName (Standard) | Create / Update | Verify storage of source label |
| SBQQ__Source__c | reference · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__SpecialPriceDescription__c | string · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__SpecialPriceType__c | picklist · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__SpecialPrice__c | currency · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__StartDate__c | date · Managed custom | Readable | QuoteLineItem.StartDate (Standard) | Create / Update | Mapped or derived from the quote |
| SBQQ__SubscribedAssetIds__c | textarea · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__SubscriptionBase__c | string · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__SubscriptionCategory__c | picklist · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__SubscriptionPercent__c | percent · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__SubscriptionPricing__c | picklist · Managed custom | Readable | ProductSellingModel.SellingModelType (Standard) | Read-only | Translate existing catalog meaning |
| SBQQ__SubscriptionScope__c | picklist · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__SubscriptionTargetPrice__c | currency · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__SubscriptionTerm__c | double · Managed custom | Readable | QuoteLineItem.SubscriptionTerm (Standard) | Create / Update | Mapped or derived from the quote |
| SBQQ__SubscriptionType__c | picklist · Managed custom | Readable | ProductSellingModel.SellingModelType (Standard) | Read-only | Resolve target selling model |
| SBQQ__TaxCode__c | string · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__Taxable__c | boolean · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__TermDiscountSchedule__c | reference · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__TermDiscountTier__c | reference · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__TermDiscount__c | currency · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__TotalDiscountAmount__c | currency · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__TotalDiscountRate__c | percent · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__UnitCost__c | currency · Managed custom | Readable | QuoteLineItem.UnitCost (Standard) | Create / Update | Field exists. Semantic equivalence is unverified |
| SBQQ__UnproratedNetPrice__c | currency · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__UpgradedAsset__c | reference · Managed custom | Unavailable | — | — | Outside the quote-only scope |
| SBQQ__UpgradedQuantity__c | double · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__UpgradedSubscription__c | reference · Managed custom | Unavailable | — | — | Outside the quote-only scope |
| SBQQ__UpliftAmount__c | currency · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__Uplift__c | percent · Managed custom | Readable | — | — | No mapped equivalent identified |
| SBQQ__VolumeDiscount__c | percent · Managed custom | Readable | — | — | No mapped equivalent identified |
| SystemModstamp | datetime · Standard | Readable | — | — | System metadata. RCA owns destination values |

## SBQQ__QuoteLineGroup__c

| CPQ field | Type and kind | Integration | RCA equivalent or reference | RCA integration | Disposition |
|---|---|---|---|---|---|
| CreatedById | reference · Standard | Unavailable | — | — | System metadata. RCA owns destination values |
| CreatedDate | datetime · Standard | Unavailable | — | — | System metadata. RCA owns destination values |
| CurrencyIsoCode | picklist · Standard | Unavailable | QuoteLineGroup.CurrencyIsoCode (Standard) | Read-only | Mapped or derived from the quote |
| Id | id · Standard | Unavailable | — | — | System metadata. RCA owns destination values |
| IsDeleted | boolean · Standard | Unavailable | — | — | System metadata. RCA owns destination values |
| LastModifiedById | reference · Standard | Unavailable | — | — | System metadata. RCA owns destination values |
| LastModifiedDate | datetime · Standard | Unavailable | — | — | System metadata. RCA owns destination values |
| Name | string · Standard | Unavailable | QuoteLineGroup.Name (Standard) | Create / Update | Mapped or derived from the quote |
| SBQQ__Account__c | reference · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__AdditionalDiscountRate__c | percent · Managed custom | Unavailable | QuoteLineGroup.Discount (Standard) | Create / Update | Verify pricing effect |
| SBQQ__BillingFrequency__c | picklist · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__CustomerTotal__c | currency · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__Description__c | textarea · Managed custom | Unavailable | QuoteLineGroup.Description (Standard) | Create / Update | Field exists. Semantic equivalence is unverified |
| SBQQ__EndDate__c | date · Managed custom | Unavailable | QuoteLineGroup.EndDate (Standard) | Create / Update | Mapped or derived from the quote |
| SBQQ__Favorite__c | reference · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__ListTotal__c | currency · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__MarkupRate__c | percent · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__NetTotal__c | currency · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__Number__c | double · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__Optional__c | boolean · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__QuoteProcess__c | reference · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__Quote__c | reference · Managed custom | Unavailable | QuoteLineGroup.QuoteId (Standard) | Create | Resolve quote |
| SBQQ__SeparateContract__c | boolean · Managed custom | Unavailable | — | — | Outside the quote-only scope |
| SBQQ__SolutionGroup__c | reference · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__Source__c | reference · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__StartDate__c | date · Managed custom | Unavailable | QuoteLineGroup.StartDate (Standard) | Create / Update | Mapped or derived from the quote |
| SBQQ__SubscriptionTerm__c | double · Managed custom | Unavailable | QuoteLineItem.SubscriptionTerm (Standard) | Create / Update | Used in line term resolution |
| SBQQ__TargetCustomerAmount__c | currency · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SystemModstamp | datetime · Standard | Unavailable | — | — | System metadata. RCA owns destination values |

## SBQQ__ConfigurationAttribute__c

| CPQ field | Type and kind | Integration | RCA equivalent or reference | RCA integration | Disposition |
|---|---|---|---|---|---|
| CreatedById | reference · Standard | Unavailable | — | — | System metadata. RCA owns destination values |
| CreatedDate | datetime · Standard | Unavailable | — | — | System metadata. RCA owns destination values |
| CurrencyIsoCode | picklist · Standard | Unavailable | — | — | No mapped equivalent identified |
| Id | id · Standard | Unavailable | — | — | System metadata. RCA owns destination values |
| IsDeleted | boolean · Standard | Unavailable | — | — | System metadata. RCA owns destination values |
| LastModifiedById | reference · Standard | Unavailable | — | — | System metadata. RCA owns destination values |
| LastModifiedDate | datetime · Standard | Unavailable | — | — | System metadata. RCA owns destination values |
| LastReferencedDate | datetime · Standard | Unavailable | — | — | System metadata. RCA owns destination values |
| LastViewedDate | datetime · Standard | Unavailable | — | — | System metadata. RCA owns destination values |
| Name | string · Standard | Unavailable | — | — | No mapped equivalent identified |
| OwnerId | reference · Standard | Unavailable | — | — | System metadata. RCA owns destination values |
| RecordTypeId | reference · Standard | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__AppliedImmediately__c | boolean · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__ApplyToProductOptions__c | boolean · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__AutoSelect__c | boolean · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__ColumnOrder__c | picklist · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__DefaultField__c | string · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__DefaultObject__c | picklist · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__DisplayOrder__c | double · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__Feature__c | reference · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__Global__c | boolean · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__HiddenValues__c | textarea · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__Hidden__c | boolean · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__Position__c | picklist · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__Product__c | reference · Managed custom | Unavailable | QuoteLineItemAttribute.QuoteLineItemId (Standard) | Create | Resolve configured line |
| SBQQ__Required__c | boolean · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__ShownValues__c | textarea · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__TargetField__c | picklist · Managed custom | Unavailable | QuoteLineItemAttribute.AttributeDefinitionId (Standard) | Create / Update | Resolve catalog crosswalk |
| SystemModstamp | datetime · Standard | Unavailable | — | — | System metadata. RCA owns destination values |

## SBQQ__ProductOption__c

| CPQ field | Type and kind | Integration | RCA equivalent or reference | RCA integration | Disposition |
|---|---|---|---|---|---|
| CreatedById | reference · Standard | Unavailable | — | — | System metadata. RCA owns destination values |
| CreatedDate | datetime · Standard | Unavailable | — | — | System metadata. RCA owns destination values |
| CurrencyIsoCode | picklist · Standard | Unavailable | — | — | No mapped equivalent identified |
| Id | id · Standard | Unavailable | QuoteLineRelationship.ProductRelatedComponentId (Standard) | Create | Resolve native component identity |
| IsDeleted | boolean · Standard | Unavailable | — | — | System metadata. RCA owns destination values |
| LastModifiedById | reference · Standard | Unavailable | — | — | System metadata. RCA owns destination values |
| LastModifiedDate | datetime · Standard | Unavailable | — | — | System metadata. RCA owns destination values |
| Name | string · Standard | Unavailable | ProductRelatedComponent.Name (Standard) | Read-only | Mapped or derived from the quote |
| OwnerId | reference · Standard | Unavailable | — | — | System metadata. RCA owns destination values |
| SBQQ__AppliedImmediatelyContext__c | picklist · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__AppliedImmediately__c | boolean · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__Bundled__c | boolean · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__ComponentCodePosition__c | double · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__ComponentCode__c | string · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__ComponentDescriptionPosition__c | double · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__ComponentDescription__c | string · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__ConfiguredSKU__c | reference · Managed custom | Unavailable | ProductRelatedComponent.ParentProductId (Standard) | Read-only | Existing catalog prerequisite |
| SBQQ__DefaultPricingTable__c | picklist · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__DiscountAmount__c | currency · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__DiscountSchedule__c | reference · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__Discount__c | percent · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__DiscountedByPackage__c | boolean · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__ExistingQuantity__c | double · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__Feature__c | reference · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__MaxQuantity__c | double · Managed custom | Unavailable | ProductRelatedComponent.MaxQuantity (Standard) | Read-only | Field exists. Semantic equivalence is unverified |
| SBQQ__MinQuantity__c | double · Managed custom | Unavailable | ProductRelatedComponent.MinQuantity (Standard) | Read-only | Field exists. Semantic equivalence is unverified |
| SBQQ__Number__c | double · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__OptionalSKU__c | reference · Managed custom | Unavailable | ProductRelatedComponent.ChildProductId (Standard) | Read-only | Existing catalog prerequisite |
| SBQQ__PriceEditable__c | string · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__ProductCode__c | string · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__ProductConfigurationType__c | string · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__ProductDescription__c | string · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__ProductFamily__c | string · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__ProductName__c | string · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__ProductQuantityScale__c | double · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__ProductSubscriptionPricing__c | string · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__QuantityEditable__c | boolean · Managed custom | Unavailable | ProductRelatedComponent.IsQuantityEditable (Standard) | Read-only | Existing catalog prerequisite |
| SBQQ__Quantity__c | double · Managed custom | Unavailable | ProductRelatedComponent.Quantity (Standard) | Read-only | Field exists. Semantic equivalence is unverified |
| SBQQ__QuoteLineVisibility__c | picklist · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__RenewalProductOption__c | reference · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__Required__c | boolean · Managed custom | Unavailable | ProductRelatedComponent.IsComponentRequired (Standard) | Read-only | Existing catalog prerequisite |
| SBQQ__Selected__c | boolean · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__SubscriptionScope__c | picklist · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__System__c | boolean · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__Type__c | picklist · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__UnitPrice__c | currency · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__UpliftedByPackage__c | boolean · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SystemModstamp | datetime · Standard | Unavailable | — | — | System metadata. RCA owns destination values |

## SBQQ__Dimension__c

| CPQ field | Type and kind | Integration | RCA equivalent or reference | RCA integration | Disposition |
|---|---|---|---|---|---|
| CreatedById | reference · Standard | Unavailable | — | — | System metadata. RCA owns destination values |
| CreatedDate | datetime · Standard | Unavailable | — | — | System metadata. RCA owns destination values |
| CurrencyIsoCode | picklist · Standard | Unavailable | QuoteLineItem.CurrencyIsoCode (Standard) | Read-only | Mapped or derived from the quote |
| Id | id · Standard | Unavailable | — | — | System metadata. RCA owns destination values |
| IsDeleted | boolean · Standard | Unavailable | — | — | System metadata. RCA owns destination values |
| LastModifiedById | reference · Standard | Unavailable | — | — | System metadata. RCA owns destination values |
| LastModifiedDate | datetime · Standard | Unavailable | — | — | System metadata. RCA owns destination values |
| Name | string · Standard | Unavailable | — | — | No mapped equivalent identified |
| OwnerId | reference · Standard | Unavailable | — | — | System metadata. RCA owns destination values |
| SBQQ__CostEditable__c | picklist · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__DefaultQuantity__c | double · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__DiscountSchedule__c | reference · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__NonDiscountable__c | picklist · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__NonPartnerDiscountable__c | picklist · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__PriceBook__c | reference · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__PriceEditable__c | picklist · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__Product__c | reference · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__QuantityEditable__c | picklist · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__QuantityScale__c | double · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__Taxable__c | picklist · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__TermDiscountSchedule__c | reference · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__Type__c | picklist · Managed custom | Unavailable | — | — | No mapped equivalent identified |
| SBQQ__UnitPrice__c | currency · Managed custom | Unavailable | QuoteLineItem.UnitPrice (Standard) | Create / Update | Field exists. Semantic equivalence is unverified |
| SystemModstamp | datetime · Standard | Unavailable | — | — | System metadata. RCA owns destination values |

## Quote

| Field | Type and kind | Integration access |
|---|---|---|
| AccountId | reference · Standard | Read-only |
| AdditionalAddress | address · Standard | Unavailable |
| AdditionalCity | string · Standard | Unavailable |
| AdditionalCountry | string · Standard | Unavailable |
| AdditionalGeocodeAccuracy | picklist · Standard | Unavailable |
| AdditionalLatitude | double · Standard | Unavailable |
| AdditionalLongitude | double · Standard | Unavailable |
| AdditionalName | string · Standard | Unavailable |
| AdditionalPostalCode | string · Standard | Unavailable |
| AdditionalState | string · Standard | Unavailable |
| AdditionalStreet | textarea · Standard | Unavailable |
| AdjustmentDistributionLogic | picklist · Standard | Create / Update |
| Adjustment__c | currency · Org custom | Create / Update |
| AppliedDiscount | percent · Standard | Create / Update |
| AppliedDiscountAmount | currency · Standard | Create / Update |
| BillToContactId | reference · Standard | Create / Update |
| BillingAddress | address · Standard | Read-only |
| BillingCity | string · Standard | Create / Update |
| BillingCountry | string · Standard | Create / Update |
| BillingGeocodeAccuracy | picklist · Standard | Create / Update |
| BillingLatitude | double · Standard | Create / Update |
| BillingLongitude | double · Standard | Create / Update |
| BillingName | string · Standard | Create / Update |
| BillingPostalCode | string · Standard | Create / Update |
| BillingState | string · Standard | Create / Update |
| BillingStreet | textarea · Standard | Create / Update |
| CalculationStatus | picklist · Standard | Read-only |
| CanCreateQuoteLineItems | boolean · Standard | Create |
| ContactId | reference · Standard | Create / Update |
| ContractId | reference · Standard | Unavailable |
| CreatedById | reference · Standard | Read-only |
| CreatedDate | datetime · Standard | Read-only |
| CurrencyIsoCode | picklist · Standard | Create / Update |
| Description | textarea · Standard | Unavailable |
| Discount | percent · Standard | Read-only |
| Email | email · Standard | Create / Update |
| ExpirationDate | date · Standard | Create / Update |
| Fax | phone · Standard | Create / Update |
| GrandTotal | currency · Standard | Unavailable |
| Id | id · Standard | Read-only |
| IsDeleted | boolean · Standard | Read-only |
| IsLargeDeal | boolean · Standard | Read-only |
| IsMigrated__c | boolean · Org custom | Create / Update |
| IsSyncing | boolean · Standard | Read-only |
| LastModifiedById | reference · Standard | Read-only |
| LastModifiedDate | datetime · Standard | Read-only |
| LastPricedDate | datetime · Standard | Read-only |
| LastReferencedDate | datetime · Standard | Read-only |
| LastViewedDate | datetime · Standard | Read-only |
| Legacy_Quote__c | string · Org custom | Create / Update |
| LegalEntityId | reference · Standard | Create / Update |
| LineGroupCount | int · Standard | Read-only |
| LineItemCount | int · Standard | Read-only |
| Migration_Job__c | reference · Org custom | Create / Update |
| Name | string · Standard | Create / Update |
| OpportunityId | reference · Standard | Create / Update |
| OriginalActionType | picklist · Standard | Read-only |
| OwnerId | reference · Standard | Create / Update |
| PartnerAccountId | reference · Standard | Create / Update |
| Payment_Term__c | string · Org custom | Create / Update |
| Phone | phone · Standard | Create / Update |
| Pricebook2Id | reference · Standard | Create / Update |
| PricingContractId | reference · Standard | Unavailable |
| QuoteAccountId | reference · Standard | Create / Update |
| QuoteNumber | string · Standard | Read-only |
| QuoteToAddress | address · Standard | Unavailable |
| QuoteToCity | string · Standard | Unavailable |
| QuoteToCountry | string · Standard | Unavailable |
| QuoteToGeocodeAccuracy | picklist · Standard | Unavailable |
| QuoteToLatitude | double · Standard | Unavailable |
| QuoteToLongitude | double · Standard | Unavailable |
| QuoteToName | string · Standard | Unavailable |
| QuoteToPostalCode | string · Standard | Unavailable |
| QuoteToState | string · Standard | Unavailable |
| QuoteToStreet | textarea · Standard | Unavailable |
| RLM_Account_Name__c | string · Org custom | Unavailable |
| RLM_Approval_Level__c | double · Org custom | Unavailable |
| RLM_Approval_Status__c | picklist · Org custom | Unavailable |
| RLM_Discount_Percent__c | percent · Org custom | Unavailable |
| RLM_Distributor_Account__c | reference · Org custom | Unavailable |
| RLM_EndDate__c | date · Org custom | Unavailable |
| RLM_Payment_Terms__c | picklist · Org custom | Unavailable |
| RLM_Sales_Rep_Name__c | string · Org custom | Unavailable |
| RLM_Seller_City__c | string · Org custom | Unavailable |
| RLM_Seller_CompanyName__c | string · Org custom | Unavailable |
| RLM_Seller_Country__c | string · Org custom | Unavailable |
| RLM_Seller_Email__c | string · Org custom | Unavailable |
| RLM_Seller_Fax__c | string · Org custom | Unavailable |
| RLM_Seller_Phone__c | string · Org custom | Unavailable |
| RLM_Seller_PostalCode__c | string · Org custom | Unavailable |
| RLM_Seller_State__c | string · Org custom | Unavailable |
| RLM_Seller_Street__c | string · Org custom | Unavailable |
| RLM_Seller_Website__c | string · Org custom | Unavailable |
| RLM_TermMonths__c | double · Org custom | Unavailable |
| RelatedQuoteId | reference · Standard | Read-only |
| RelatedQuoteType | picklist · Standard | Read-only |
| RelatedWorkId | reference · Standard | Unavailable |
| SalesTransactionTypeId | reference · Standard | Unavailable |
| ServiceDocumentTemplate | string · Standard | Unavailable |
| ShippingAddress | address · Standard | Read-only |
| ShippingCity | string · Standard | Create / Update |
| ShippingCountry | string · Standard | Create / Update |
| ShippingGeocodeAccuracy | picklist · Standard | Create / Update |
| ShippingHandling | currency · Standard | Unavailable |
| ShippingLatitude | double · Standard | Create / Update |
| ShippingLongitude | double · Standard | Create / Update |
| ShippingName | string · Standard | Create / Update |
| ShippingPostalCode | string · Standard | Create / Update |
| ShippingState | string · Standard | Create / Update |
| ShippingStreet | textarea · Standard | Create / Update |
| StartDate | date · Standard | Read-only |
| Status | picklist · Standard | Create / Update |
| Subtotal | currency · Standard | Read-only |
| SystemModstamp | datetime · Standard | Read-only |
| Tax | currency · Standard | Unavailable |
| TotalPrice | currency · Standard | Read-only |
| TotalPriceOverride | currency · Standard | Create / Update |
| TotalPriceWithTax | currency · Standard | Read-only |
| TotalTaxAmount | currency · Standard | Read-only |
| TransactionType | picklist · Standard | Create / Update |
| ValidationResult | picklist · Standard | Read-only |

## QuoteLineItem

| Field | Type and kind | Integration access |
|---|---|---|
| AggregatedQuantity | double · Standard | Read-only |
| ApplUnitPriceUpliftPct | percent · Standard | Read-only |
| BatchIdentifier | string · Standard | Read-only |
| BillingFrequency | picklist · Standard | Create / Update |
| BillingReference | string · Standard | Read-only |
| BillingTerm | int · Standard | Create / Update |
| BillingTreatmentId | reference · Standard | Create / Update |
| BindingInstanceTargetId | reference · Standard | Create / Update |
| CPQ_Discount__c | percent · Org custom | Create / Update |
| CPQ_Final_Price__c | currency · Org custom | Create / Update |
| CreatedById | reference · Standard | Read-only |
| CreatedDate | datetime · Standard | Read-only |
| CurrencyIsoCode | picklist · Standard | Read-only |
| CustomProductName | string · Standard | Create / Update |
| Description | string · Standard | Create / Update |
| Discount | percent · Standard | Create / Update |
| DiscountAmount | currency · Standard | Create / Update |
| DoesAutomaticallyRenew | boolean · Standard | Create / Update |
| EffectiveGrantDate | date · Standard | Read-only |
| EndDate | date · Standard | Create / Update |
| EndDateTime | datetime · Standard | Unavailable |
| EndQuantity | double · Standard | Read-only |
| EndTime | time · Standard | Unavailable |
| Id | id · Standard | Read-only |
| IsDeleted | boolean · Standard | Read-only |
| IsPrimarySegment | boolean · Standard | Create / Update |
| LastModifiedById | reference · Standard | Read-only |
| LastModifiedDate | datetime · Standard | Read-only |
| LastReferencedDate | datetime · Standard | Read-only |
| LastViewedDate | datetime · Standard | Read-only |
| Legacy_Quote_Line__c | string · Org custom | Create / Update |
| LegalEntityId | reference · Standard | Read-only |
| LineNumber | string · Standard | Read-only |
| ListPrice | currency · Standard | Read-only |
| Margin | percent · Standard | Create / Update |
| MarginAmount | currency · Standard | Create / Update |
| NetTotalPrice | currency · Standard | Read-only |
| NetUnitPrice | currency · Standard | Read-only |
| OpportunityLineItemId | reference · Standard | Create |
| ParentQuoteLineItemId | reference · Standard | Read-only |
| PartnerDiscountPercent | percent · Standard | Create / Update |
| PartnerUnitPrice | currency · Standard | Create / Update |
| PeriodBoundary | picklist · Standard | Create / Update |
| PeriodBoundaryDay | int · Standard | Create / Update |
| PeriodBoundaryStartMonth | picklist · Standard | Create / Update |
| PriceRevisionPolicyId | reference · Standard | Unavailable |
| PriceWaterfallIdentifier | string · Standard | Read-only |
| PricebookEntryId | reference · Standard | Create |
| PricingContractId | reference · Standard | Unavailable |
| PricingSource | picklist · Standard | Read-only |
| PricingTerm | int · Standard | Read-only |
| PricingTermCount | double · Standard | Read-only |
| PricingTermUnit | picklist · Standard | Read-only |
| Product2Id | reference · Standard | Create |
| ProductInstanceIdentifier | string · Standard | Unavailable |
| ProductSellingModelId | reference · Standard | Read-only |
| ProrationPolicyId | reference · Standard | Read-only |
| Quantity | double · Standard | Create / Update |
| QuantityUnitOfMeasureId | reference · Standard | Create |
| QuoteActionId | reference · Standard | Create / Update |
| QuoteId | reference · Standard | Create |
| QuoteLineGroupId | reference · Standard | Create / Update |
| QuoteLineItemRecipientId | reference · Standard | Create / Update |
| QuoteLineReference | string · Standard | Unavailable |
| QuoteRecipientGroupId | reference · Standard | Create / Update |
| RLM_Approval_Level_Calc__c | double · Org custom | Unavailable |
| RLM_Approval__c | string · Org custom | Unavailable |
| RLM_ConstraintEngineNodeStatus__c | textarea · Org custom | Unavailable |
| RLM_Distributor_Discount_Percent__c | percent · Org custom | Unavailable |
| RLM_Distributor_Unit_Price__c | currency · Org custom | Unavailable |
| RLM_Partner_Net_Total_Price__c | currency · Org custom | Unavailable |
| RLM_ProductName__c | string · Org custom | Unavailable |
| RLM_RampMode__c | picklist · Org custom | Unavailable |
| RampIdentifier | string · Standard | Create / Update |
| RampUpliftType | picklist · Standard | Read-only |
| RecipientScaledQuantity | int · Standard | Read-only |
| RelatedQuoteLineItemId | reference · Standard | Read-only |
| ReplacementGroupId | reference · Standard | Read-only |
| RevenueCloudPackagingFlag | string · Standard | Create / Update |
| SegmentIdentifier | string · Standard | Create / Update |
| SegmentName | string · Standard | Create / Update |
| SegmentType | picklist · Standard | Create / Update |
| SellingModelType | picklist · Standard | Read-only |
| ServiceDate | date · Standard | Create / Update |
| SortOrder | int · Standard | Create / Update |
| StartDate | date · Standard | Create / Update |
| StartDateTime | datetime · Standard | Unavailable |
| StartEndTimeZone | picklist · Standard | Unavailable |
| StartQuantity | double · Standard | Create / Update |
| StartTime | time · Standard | Unavailable |
| SubscriptionTerm | int · Standard | Create / Update |
| SubscriptionTermUnit | picklist · Standard | Read-only |
| Subtotal | currency · Standard | Read-only |
| SystemModstamp | datetime · Standard | Read-only |
| TaxTreatmentId | reference · Standard | Create / Update |
| TotalAdjustment | percent · Standard | Read-only |
| TotalAdjustmentAmount | currency · Standard | Read-only |
| TotalCost | currency · Standard | Read-only |
| TotalLineAmount | currency · Standard | Read-only |
| TotalMargin | percent · Standard | Read-only |
| TotalMarginAmount | currency · Standard | Read-only |
| TotalPrice | currency · Standard | Read-only |
| TotalPriceWithTax | currency · Standard | Read-only |
| TotalTaxAmount | currency · Standard | Read-only |
| UnitCost | currency · Standard | Create / Update |
| UnitPrice | currency · Standard | Create / Update |
| UnitPriceUplift | percent · Standard | Create / Update |
| ValidationResult | picklist · Standard | Create / Update |
| Visibility | picklist · Standard | Read-only |

## QuoteLineGroup

| Field | Type and kind | Integration access |
|---|---|---|
| CreatedById | reference · Standard | Read-only |
| CreatedDate | datetime · Standard | Read-only |
| CurrencyIsoCode | picklist · Standard | Read-only |
| Description | string · Standard | Create / Update |
| Discount | percent · Standard | Create / Update |
| DiscountAmount | currency · Standard | Create / Update |
| EndDate | date · Standard | Create / Update |
| Id | id · Standard | Read-only |
| IsDeleted | boolean · Standard | Read-only |
| IsRamped | boolean · Standard | Create / Update |
| LastModifiedById | reference · Standard | Read-only |
| LastModifiedDate | datetime · Standard | Read-only |
| Margin | percent · Standard | Create / Update |
| MarginAmount | currency · Standard | Create / Update |
| Name | string · Standard | Create / Update |
| ParentQuoteLineGroupId | reference · Standard | Create / Update |
| QuoteId | reference · Standard | Create |
| RLM_RampMode__c | picklist · Org custom | Unavailable |
| RLM_UpliftPercent__c | percent · Org custom | Unavailable |
| RampUpliftType | picklist · Standard | Create / Update |
| SegmentType | picklist · Standard | Create / Update |
| SortOrder | int · Standard | Create / Update |
| StartDate | date · Standard | Create / Update |
| SummarySubtotal | currency · Standard | Create / Update |
| SummaryTotalAmount | currency · Standard | Create / Update |
| SystemModstamp | datetime · Standard | Read-only |
| TotalAdjustment | percent · Standard | Read-only |
| TotalAdjustmentAmount | currency · Standard | Read-only |
| TotalCost | currency · Standard | Read-only |
| TotalMargin | percent · Standard | Read-only |
| TotalMarginAmount | currency · Standard | Read-only |
| Type | picklist · Standard | Create / Update |
| UnitPriceUplift | percent · Standard | Create / Update |

## QuoteLineRelationship

| Field | Type and kind | Integration access |
|---|---|---|
| AssociatedQuantScaleMethod | picklist · Standard | Create / Update |
| AssociatedQuoteLineId | reference · Standard | Create |
| AssociatedQuoteLinePricing | picklist · Standard | Create / Update |
| AssociatedQuoteLineRole | picklist · Standard | Read-only |
| CreatedById | reference · Standard | Read-only |
| CreatedDate | datetime · Standard | Read-only |
| Id | id · Standard | Read-only |
| IsDeleted | boolean · Standard | Read-only |
| IsPriceInclusive | boolean · Standard | Read-only |
| LastModifiedById | reference · Standard | Read-only |
| LastModifiedDate | datetime · Standard | Read-only |
| LastReferencedDate | datetime · Standard | Read-only |
| LastViewedDate | datetime · Standard | Read-only |
| MainQuoteLineId | reference · Standard | Create |
| MainQuoteLineRole | picklist · Standard | Read-only |
| Name | string · Standard | Read-only |
| ProductRelatedComponentId | reference · Standard | Create |
| ProductRelationshipTypeId | reference · Standard | Create |
| QuoteId | reference · Standard | Read-only |
| RootQuoteLineId | reference · Standard | Create |
| SystemModstamp | datetime · Standard | Read-only |

## QuoteLineItemAttribute

| Field | Type and kind | Integration access |
|---|---|---|
| AttributeDefinitionId | reference · Standard | Create / Update |
| AttributeName | string · Standard | Read-only |
| AttributePicklistValueId | reference · Standard | Create / Update |
| AttributeValue | string · Standard | Create / Update |
| CreatedById | reference · Standard | Read-only |
| CreatedDate | datetime · Standard | Read-only |
| ExternalId | string · Standard | Create / Update |
| Id | id · Standard | Read-only |
| IsPriceImpacting | boolean · Standard | Read-only |
| LastModifiedById | reference · Standard | Read-only |
| LastModifiedDate | datetime · Standard | Read-only |
| QuoteLineItemId | reference · Standard | Create |
| SystemModstamp | datetime · Standard | Read-only |

## Product2

| Field | Type and kind | Integration access |
|---|---|---|
| AvailabilityDate | datetime · Standard | Read-only |
| BasedOnId | reference · Standard | Read-only |
| BillingPolicyId | reference · Standard | Unavailable |
| CanRamp | boolean · Standard | Read-only |
| ConfigureDuringSale | picklist · Standard | Read-only |
| CreatedById | reference · Standard | Read-only |
| CreatedDate | datetime · Standard | Read-only |
| CurrencyIsoCode | picklist · Standard | Read-only |
| CustomDecompositionScope | string · Standard | Read-only |
| DecompositionScope | picklist · Standard | Read-only |
| Description | textarea · Standard | Read-only |
| DiscontinuedDate | datetime · Standard | Read-only |
| DisplayUrl | url · Standard | Read-only |
| EndOfLifeDate | datetime · Standard | Read-only |
| ExternalDataSourceId | reference · Standard | Unavailable |
| ExternalId | string · Standard | Read-only |
| Family | picklist · Standard | Read-only |
| FulfillmentQtyCalcMethod | picklist · Standard | Read-only |
| HelpText | textarea · Standard | Read-only |
| Id | id · Standard | Read-only |
| IsActive | boolean · Standard | Read-only |
| IsArchived | boolean · Standard | Read-only |
| IsAssetizable | boolean · Standard | Read-only |
| IsDeleted | boolean · Standard | Read-only |
| IsSerialized | boolean · Standard | Read-only |
| IsSoldOnlyWithOtherProds | boolean · Standard | Read-only |
| LastModifiedById | reference · Standard | Read-only |
| LastModifiedDate | datetime · Standard | Read-only |
| LastReferencedDate | datetime · Standard | Read-only |
| LastViewedDate | datetime · Standard | Read-only |
| Legacy_CPQ_Product__c | reference · Org custom | Read-only |
| Name | string · Standard | Read-only |
| ProductClass | picklist · Standard | Read-only |
| ProductCode | string · Standard | Read-only |
| QuantityUnitOfMeasure | picklist · Standard | Read-only |
| RLM_Platform_Control__c | picklist · Org custom | Unavailable |
| RLM_Primary_Goal__c | multipicklist · Org custom | Unavailable |
| RLM_Timeline__c | picklist · Org custom | Unavailable |
| SBQQ__AssetAmendmentBehavior__c | picklist · Managed custom | Read-only |
| SBQQ__AssetConversion__c | picklist · Managed custom | Read-only |
| SBQQ__BatchQuantity__c | double · Managed custom | Read-only |
| SBQQ__BillingFrequency__c | picklist · Managed custom | Read-only |
| SBQQ__BillingType__c | picklist · Managed custom | Read-only |
| SBQQ__BlockPricingField__c | picklist · Managed custom | Read-only |
| SBQQ__ChargeType__c | picklist · Managed custom | Read-only |
| SBQQ__Component__c | boolean · Managed custom | Read-only |
| SBQQ__CompoundDiscountRate__c | percent · Managed custom | Read-only |
| SBQQ__ConfigurationEvent__c | picklist · Managed custom | Read-only |
| SBQQ__ConfigurationFieldSet__c | picklist · Managed custom | Read-only |
| SBQQ__ConfigurationFields__c | textarea · Managed custom | Read-only |
| SBQQ__ConfigurationFormTitle__c | string · Managed custom | Read-only |
| SBQQ__ConfigurationType__c | picklist · Managed custom | Read-only |
| SBQQ__ConfigurationValidator__c | textarea · Managed custom | Read-only |
| SBQQ__ConfiguredCodePattern__c | string · Managed custom | Read-only |
| SBQQ__ConfiguredDescriptionPattern__c | textarea · Managed custom | Read-only |
| SBQQ__CostEditable__c | boolean · Managed custom | Read-only |
| SBQQ__CostSchedule__c | reference · Managed custom | Unavailable |
| SBQQ__CustomConfigurationPage__c | string · Managed custom | Read-only |
| SBQQ__CustomConfigurationRequired__c | boolean · Managed custom | Read-only |
| SBQQ__CustomerCommunityAvailability__c | picklist · Managed custom | Read-only |
| SBQQ__DefaultPricingTable__c | picklist · Managed custom | Read-only |
| SBQQ__DefaultQuantity__c | double · Managed custom | Read-only |
| SBQQ__DescriptionLocked__c | boolean · Managed custom | Read-only |
| SBQQ__DiscountCategory__c | reference · Managed custom | Unavailable |
| SBQQ__DiscountSchedule__c | reference · Managed custom | Unavailable |
| SBQQ__DynamicPricingConstraint__c | picklist · Managed custom | Read-only |
| SBQQ__EnableLargeConfiguration__c | boolean · Managed custom | Read-only |
| SBQQ__ExcludeFromMaintenance__c | boolean · Managed custom | Read-only |
| SBQQ__ExcludeFromOpportunity__c | boolean · Managed custom | Read-only |
| SBQQ__ExternallyConfigurable__c | boolean · Managed custom | Read-only |
| SBQQ__GenerateContractedPrice__c | picklist · Managed custom | Read-only |
| SBQQ__HasConfigurationAttributes__c | boolean · Managed custom | Read-only |
| SBQQ__HasConsumptionSchedule__c | boolean · Managed custom | Read-only |
| SBQQ__Hidden__c | boolean · Managed custom | Read-only |
| SBQQ__HidePriceInSearchResults__c | boolean · Managed custom | Read-only |
| SBQQ__IncludeInMaintenance__c | boolean · Managed custom | Read-only |
| SBQQ__NewQuoteGroup__c | boolean · Managed custom | Read-only |
| SBQQ__NonDiscountable__c | boolean · Managed custom | Read-only |
| SBQQ__NonPartnerDiscountable__c | boolean · Managed custom | Read-only |
| SBQQ__OptionLayout__c | picklist · Managed custom | Read-only |
| SBQQ__OptionSelectionMethod__c | picklist · Managed custom | Read-only |
| SBQQ__Optional__c | boolean · Managed custom | Read-only |
| SBQQ__PriceEditable__c | boolean · Managed custom | Read-only |
| SBQQ__PricingGuidance__c | reference · Managed custom | Unavailable |
| SBQQ__PricingMethodEditable__c | boolean · Managed custom | Read-only |
| SBQQ__PricingMethod__c | picklist · Managed custom | Read-only |
| SBQQ__ProductPictureID__c | string · Managed custom | Read-only |
| SBQQ__QuantityEditable__c | boolean · Managed custom | Read-only |
| SBQQ__QuantityScale__c | double · Managed custom | Read-only |
| SBQQ__ReconfigurationDisabled__c | boolean · Managed custom | Read-only |
| SBQQ__RenewalProduct__c | reference · Managed custom | Read-only |
| SBQQ__SortOrder__c | double · Managed custom | Read-only |
| SBQQ__Specifications__c | textarea · Managed custom | Read-only |
| SBQQ__SubscriptionBase__c | picklist · Managed custom | Read-only |
| SBQQ__SubscriptionCategory__c | picklist · Managed custom | Read-only |
| SBQQ__SubscriptionPercent__c | percent · Managed custom | Read-only |
| SBQQ__SubscriptionPricing__c | picklist · Managed custom | Read-only |
| SBQQ__SubscriptionTarget__c | reference · Managed custom | Read-only |
| SBQQ__SubscriptionTerm__c | double · Managed custom | Read-only |
| SBQQ__SubscriptionType__c | picklist · Managed custom | Read-only |
| SBQQ__TaxCode__c | string · Managed custom | Read-only |
| SBQQ__Taxable__c | boolean · Managed custom | Read-only |
| SBQQ__TermDiscountLevel__c | picklist · Managed custom | Read-only |
| SBQQ__TermDiscountSchedule__c | reference · Managed custom | Unavailable |
| SBQQ__UpgradeCredit__c | reference · Managed custom | Read-only |
| SBQQ__UpgradeRatio__c | double · Managed custom | Read-only |
| SBQQ__UpgradeSource__c | reference · Managed custom | Read-only |
| SBQQ__UpgradeTarget__c | reference · Managed custom | Read-only |
| SpecificationType | string · Standard | Read-only |
| StockKeepingUnit | string · Standard | Read-only |
| SystemModstamp | datetime · Standard | Read-only |
| TaxPolicyId | reference · Standard | Read-only |
| TransferRecordMode | picklist · Standard | Unavailable |
| Type | picklist · Standard | Read-only |
| UnitOfMeasureId | reference · Standard | Read-only |
| UniversalProductCode | string · Standard | Unavailable |
| UsageModelType | picklist · Standard | Read-only |
| UsedFor | picklist · Standard | Unavailable |

## ProductSellingModel

| Field | Type and kind | Integration access |
|---|---|---|
| CreatedById | reference · Standard | Read-only |
| CreatedDate | datetime · Standard | Read-only |
| DoesAutoRenewAssetByDefault | boolean · Standard | Read-only |
| Id | id · Standard | Read-only |
| IsDeleted | boolean · Standard | Read-only |
| LastModifiedById | reference · Standard | Read-only |
| LastModifiedDate | datetime · Standard | Read-only |
| LastReferencedDate | datetime · Standard | Read-only |
| LastViewedDate | datetime · Standard | Read-only |
| Name | string · Standard | Read-only |
| PricingTerm | int · Standard | Read-only |
| PricingTermUnit | picklist · Standard | Read-only |
| SellingModelType | picklist · Standard | Read-only |
| Status | picklist · Standard | Read-only |
| SystemModstamp | datetime · Standard | Read-only |

## ProductSellingModelOption

| Field | Type and kind | Integration access |
|---|---|---|
| CreatedById | reference · Standard | Read-only |
| CreatedDate | datetime · Standard | Read-only |
| Id | id · Standard | Read-only |
| IsDefault | boolean · Standard | Read-only |
| IsDeleted | boolean · Standard | Read-only |
| LastModifiedById | reference · Standard | Read-only |
| LastModifiedDate | datetime · Standard | Read-only |
| LastReferencedDate | datetime · Standard | Read-only |
| LastViewedDate | datetime · Standard | Read-only |
| Name | string · Standard | Read-only |
| Product2Id | reference · Standard | Read-only |
| ProductSellingModelId | reference · Standard | Read-only |
| ProrationPolicyId | reference · Standard | Read-only |
| SystemModstamp | datetime · Standard | Read-only |

## ProductRelatedComponent

| Field | Type and kind | Integration access |
|---|---|---|
| ChildProductClassificationId | reference · Standard | Read-only |
| ChildProductId | reference · Standard | Read-only |
| ChildProductRole | picklist · Standard | Read-only |
| ChildSellingModelId | reference · Standard | Read-only |
| CreatedById | reference · Standard | Read-only |
| CreatedDate | datetime · Standard | Read-only |
| DoesBundlePriceIncludeChild | boolean · Standard | Read-only |
| Id | id · Standard | Read-only |
| IsComponentRequired | boolean · Standard | Read-only |
| IsDefaultComponent | boolean · Standard | Read-only |
| IsDeleted | boolean · Standard | Read-only |
| IsQuantityEditable | boolean · Standard | Read-only |
| LastModifiedById | reference · Standard | Read-only |
| LastModifiedDate | datetime · Standard | Read-only |
| LastReferencedDate | datetime · Standard | Read-only |
| LastViewedDate | datetime · Standard | Read-only |
| MaxQuantity | double · Standard | Read-only |
| MinQuantity | double · Standard | Read-only |
| Name | string · Standard | Read-only |
| ParentProductId | reference · Standard | Read-only |
| ParentProductRole | picklist · Standard | Read-only |
| ParentSellingModelId | reference · Standard | Read-only |
| ProductComponentGroupId | reference · Standard | Read-only |
| ProductRelationshipTypeId | reference · Standard | Read-only |
| Quantity | double · Standard | Read-only |
| QuantityScaleMethod | picklist · Standard | Read-only |
| QuoteVisibility | picklist · Standard | Read-only |
| Sequence | int · Standard | Read-only |
| SystemModstamp | datetime · Standard | Read-only |
| UnitOfMeasureId | reference · Standard | Read-only |

## AttributeDefinition

| Field | Type and kind | Integration access |
|---|---|---|
| Code | string · Standard | Read-only |
| CreatedById | reference · Standard | Read-only |
| CreatedDate | datetime · Standard | Read-only |
| CurrencyIsoCode | picklist · Standard | Read-only |
| DataType | picklist · Standard | Read-only |
| DefaultHelpText | textarea · Standard | Read-only |
| DefaultValue | string · Standard | Read-only |
| Description | textarea · Standard | Read-only |
| DeveloperName | string · Standard | Read-only |
| Id | id · Standard | Read-only |
| IsActive | boolean · Standard | Read-only |
| IsDeleted | boolean · Standard | Read-only |
| IsRequired | boolean · Standard | Read-only |
| Label | string · Standard | Read-only |
| LastModifiedById | reference · Standard | Read-only |
| LastModifiedDate | datetime · Standard | Read-only |
| LastReferencedDate | datetime · Standard | Read-only |
| LastViewedDate | datetime · Standard | Read-only |
| Name | string · Standard | Read-only |
| OwnerId | reference · Standard | Read-only |
| PicklistId | reference · Standard | Read-only |
| SourceSystemIdentifier | string · Standard | Read-only |
| SystemModstamp | datetime · Standard | Read-only |
| UnitOfMeasureId | reference · Standard | Read-only |
| ValueDescription | textarea · Standard | Read-only |

## AttributePicklistValue

| Field | Type and kind | Integration access |
|---|---|---|
| Abbreviation | string · Standard | Read-only |
| Code | string · Standard | Read-only |
| CreatedById | reference · Standard | Read-only |
| CreatedDate | datetime · Standard | Read-only |
| CurrencyIsoCode | picklist · Standard | Read-only |
| DisplayValue | string · Standard | Read-only |
| Id | id · Standard | Read-only |
| IsDefault | boolean · Standard | Read-only |
| IsDeleted | boolean · Standard | Read-only |
| LastModifiedById | reference · Standard | Read-only |
| LastModifiedDate | datetime · Standard | Read-only |
| LastReferencedDate | datetime · Standard | Read-only |
| LastViewedDate | datetime · Standard | Read-only |
| Name | string · Standard | Read-only |
| PicklistId | reference · Standard | Read-only |
| Sequence | double · Standard | Read-only |
| Status | picklist · Standard | Read-only |
| SystemModstamp | datetime · Standard | Read-only |
| Value | string · Standard | Read-only |

## PricebookEntry

| Field | Type and kind | Integration access |
|---|---|---|
| CreatedById | reference · Standard | Read-only |
| CreatedDate | datetime · Standard | Read-only |
| CurrencyIsoCode | picklist · Standard | Read-only |
| Id | id · Standard | Read-only |
| IsActive | boolean · Standard | Read-only |
| IsArchived | boolean · Standard | Read-only |
| IsDeleted | boolean · Standard | Read-only |
| IsDerived | boolean · Standard | Unavailable |
| LastModifiedById | reference · Standard | Read-only |
| LastModifiedDate | datetime · Standard | Read-only |
| Name | string · Standard | Read-only |
| Pricebook2Id | reference · Standard | Read-only |
| Product2Id | reference · Standard | Read-only |
| ProductCode | string · Standard | Read-only |
| ProductSellingModelId | reference · Standard | Read-only |
| SystemModstamp | datetime · Standard | Read-only |
| UnitPrice | currency · Standard | Read-only |
| UseStandardPrice | boolean · Standard | Read-only |

## CurrencyType

| Field | Type and kind | Integration access |
|---|---|---|
| ConversionRate | double · Standard | Read-only |
| CreatedById | reference · Standard | Read-only |
| CreatedDate | datetime · Standard | Read-only |
| DecimalPlaces | int · Standard | Read-only |
| Id | id · Standard | Read-only |
| IsActive | boolean · Standard | Read-only |
| IsCorporate | boolean · Standard | Read-only |
| IsoCode | picklist · Standard | Read-only |
| LastModifiedById | reference · Standard | Read-only |
| LastModifiedDate | datetime · Standard | Read-only |
| SystemModstamp | datetime · Standard | Read-only |
