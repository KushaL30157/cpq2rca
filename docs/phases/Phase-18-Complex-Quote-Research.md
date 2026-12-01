# Phase 18 — CPQ to Revenue Cloud complex quote research

| | |
|---|---|
| **Status** | **Draft for review** · 2026-11-27 |
| **Target org** | `cpq2rca` only (`00DdN000012SXAg`), API v68.0 |
| **Baseline** | [Project scope and backlog](../Project-Summary.md), [migration data flow](../Data-Flow-and-APIs.md), and [repricing results](Phase-16-Reprice-Status-E2E.md) |
| **Sign-off** | §7 records the research questions. The approved quote-only scope and implementation are in the [Phase 19 design](Phase-19-Quote-Migration-Design.md) and [decision log](../DECISIONS.md) |

## 1. Current migration and the limits of its evidence

The current project migrates straightforward Salesforce CPQ quotes into native Revenue Cloud (RCA) `Quote` and `QuoteLineItem` records. A complex quote can add several independent requirements. For example, a renewal quote can contain a bundle whose options have attributes, whose prices vary by period, and whose parent and children refer to different assets. Each of those facts needs its own identification rule and target representation.

1. The Lightning console starts an Apex batch and sends jobs to the Python service. The console still reports quotes as eligible at selection time per D-39. The worker evaluates eligibility and reports the failure reason. [Apex controller](../../force-app/main/default/classes/MigrationConsoleController.cls), [Phase 12 acceptance](Phase-12-E2E-Acceptance.md)
2. The worker accepts source type `Quote`, rejects ordered quotes and quotes with no lines, and checks for an existing completed migration. It returns `HAS_BUNDLE` when any line has `SBQQ__RequiredBy__c` or `SBQQ__Bundle__c = true`. It returns `MULTI_YEAR` when a line has `SBQQ__SegmentIndex__c > 1`. A single 24-month line with no segment index, or a segment with index `1` alone, can pass that predicate. The extract lacks group membership, segment keys, configuration values, and asset or subscription lineage. [Extract](../../migration-service/app/migration/extract.py), [validation](../../migration-service/app/migration/validate.py)
3. Bulk API 2.0 upserts headers, then lines. The worker compensates for failed line loads by deleting the affected target quote and marks complete loads with `IsMigrated__c = true`. The post-batch reprice uses a header-only Place Sales Transaction request with `Force` pricing and `Skip` configuration. Reprice and migration have independent statuses. [Load](../../migration-service/app/migration/load.py), [RCA client](../../migration-service/app/sf/rca.py), [Decisions D-83–D-93](../DECISIONS.md)
4. For the tested annual subscription, `PricingTermCount = 1`, and the native procedure preserved the loaded unit price. In the Phase 16 run, 500 simple quotes migrated and repriced in 8 min 49 s, with RCA subtotal and CPQ net amount both summing to 926,000. Q4 proved rejection of a two-segment fixture. Native creation, editing, repricing, and ordering of complex quotes require their own evidence. [Q4 fixture and observations](Phase-04-Test-Data.md), [Phase 14 pricing tests](Phase-14-Reprice-Research.md), [Phase 16 results](Phase-16-Reprice-Status-E2E.md)

## 2. Current field mapping

These tables describe the fields the worker supplies today. For complex quote mapping, **Copy** means the same business value with compatible formats, **Resolve** means a target ID or value crosswalk, **Derive** means an explicit calculation or pricing result, **Generate** means an RCA transaction operation supplies the state, and **Audit** means retaining the source value for reconciliation. A field marked as a candidate in §4 needs verification before design. [Transform](../../migration-service/app/migration/transform.py), [catalog resolution](../../migration-service/app/migration/validate.py), [org readiness](Phase-00-Org-Readiness.md)

### 2.1 Quote header

| CPQ source on `SBQQ__Quote__c` unless specified | Target on `Quote` | Current treatment |
|---|---|---|
| `Id` | `Legacy_Quote__c` | Copy as the external upsert key and audit link. RCA assigns its own `Id`. |
| `Name`, `SBQQ__Account__r.Name` | `Name` | Derive `Quote for <Account> - <Name>` when the source name starts with `Q-`. Truncate to 80 characters. |
| `SBQQ__Opportunity2__c` | `OpportunityId` | Copy the shared opportunity reference in this same-org migration. |
| `SBQQ__PricebookId__c`, `SBQQ__Opportunity2__r.Pricebook2Id` | `Pricebook2Id` | Resolve from the CPQ text field if it contains a valid price-book ID shape, then use the opportunity price book or the standard price book. |
| `CurrencyIsoCode`, `SBQQ__Status__c`, `SBQQ__ExpirationDate__c` | `CurrencyIsoCode`, `Status`, `ExpirationDate` | Copy. Expiration is the offer’s validity date. Service term and lifecycle action are separate. |
| `SBQQ__PrimaryContact__c`, `SBQQ__PrimaryContact__r.Email`, `.Phone`, `.Fax` | `ContactId`, `Email`, `Phone`, `Fax` | Copy the shared contact ID and contact values. |
| `SBQQ__PaymentTerms__c` | `Payment_Term__c` | Copy to custom text. The org’s `RLM_Payment_Terms__c` lacks CPQ values including `Due on receipt` and `Net 15` (D-5). |
| `SBQQ__Billing{…}__c`, `SBQQ__Shipping{…}__c` | `Billing*`, `Shipping*` | Copy `Name`, `Street`, `City`, `State`, `PostalCode`, and `Country`. The org flow can replace the billing and shipping addresses with opportunity-account values on create (D-4). |
| Line `SBQQ__NetTotal__c`, `SBQQ__NetPrice__c`, `SBQQ__Quantity__c` | `Adjustment__c` | Derive the sum of `NetTotal − NetPrice × Quantity` for positive-quantity lines, round to two decimals, and emit it when nonzero. Its presence alone does not establish that RCA pricing distributes or consumes this value. |
| Migration job ID and load outcome | `Migration_Job__c`, `IsMigrated__c` | The worker writes the job link and initializes the flag to `false`. The final load stage sets it to `true`. |

`SBQQ__Type__c` and `SBQQ__Ordered__c` are eligibility inputs. Header `SBQQ__StartDate__c` is extracted, and quote `SBQQ__SubscriptionTerm__c` can supply a line fallback. The current header write omits target `Quote.StartDate` and header service-term fields. `SBQQ__Account__r.Name` supplies the display name without directly setting `Quote.QuoteAccountId`. [Extract](../../migration-service/app/migration/extract.py), [transform](../../migration-service/app/migration/transform.py)

### 2.2 Quote line

| CPQ source on `SBQQ__QuoteLine__c` unless specified | Target on `QuoteLineItem` | Current treatment |
|---|---|---|
| `Id`, `SBQQ__Quote__c` | `Legacy_Quote_Line__c`, `QuoteId` | Copy the legacy line key. The Bulk upsert resolves `QuoteId` via `Quote.Legacy_Quote__c`. |
| `SBQQ__Product__c`, `SBQQ__Product__r.Name` | `Product2Id` | Resolve an active product using `Product2.Legacy_CPQ_Product__c`, then a unique name match if needed. Ambiguous or missing matches fail. |
| Resolved RCA product, price book, currency, and selling model | `PricebookEntryId`, derived `ProductSellingModelId` | Resolve an active PBE in the chosen price book, then try the standard price book. The current logic expects exactly one default `ProductSellingModelOption` if the product has options, and looks for a PBE with a null selling model if it has none. Reconcile the final quote/PBE price-book pair when using the fallback. |
| `SBQQ__Quantity__c`, `SBQQ__NetPrice__c`, `SBQQ__NetTotal__c` | `Quantity`, `UnitPrice`, `CPQ_Final_Price__c` | With positive quantity, write source quantity and net price, and derive the audit price as `NetTotal ÷ Quantity` rounded to two decimals. `CPQ_Final_Price__c` is a custom field, and the verified procedure uses loaded `UnitPrice`. |
| Null, zero, or negative `SBQQ__Quantity__c`, plus `SBQQ__EffectiveQuantity__c`, `SBQQ__NetPrice__c`, `SBQQ__RegularPrice__c` | Same three fields | The fallback takes positive effective quantity or `1`, then net price, regular price, or `0`. It divides the price by fallback quantity when the quantity exceeds `1`. This path can turn a zero or negative commercial change into a positive sale line. |
| `SBQQ__Discount__c` | `CPQ_Discount__c` | Copy the source percentage for audit. The org trigger resets native `Discount` on ungrouped line insert (D-6). |
| `SBQQ__EffectiveStartDate__c`, `SBQQ__StartDate__c` | `StartDate` | Copy the effective start if present, otherwise the explicit line start. |
| `SBQQ__EffectiveEndDate__c`, `SBQQ__EndDate__c`, line and quote `SBQQ__SubscriptionTerm__c` | `EndDate`, `SubscriptionTerm` | For recognized subscriptions, take the effective or explicit line end and line or quote term. When the end is missing and a start and positive term are present, derive `start + term months − 1 day` (D-53, D-54). |
| RCA selling-model type, or `SBQQ__Product__r.SBQQ__SubscriptionType__c` when no RCA type is resolved | `BillingFrequency`, `PeriodBoundary` | The worker recognizes `TermDefined` and `Evergreen`, and falls back to a populated CPQ product type other than `One-time`. For recognized subscriptions it supplies `Annual` and `Anniversary` as defaults. |

## 3. How to identify complex quotes

Read the header, its persisted quote lines, and related records. Use the quote-line ID for source row identity and retain the original values used for classification. A null value can mean inheritance, lack of configuration, or a field that was never populated. Those cases need different interpretations.

```mermaid
flowchart LR
    subgraph CPQ[Salesforce CPQ]
        CQ["SBQQ__Quote__c"] --> CL["SBQQ__QuoteLine__c"]
        CQ --> CG["SBQQ__QuoteLineGroup__c"]
        CL -->|"Group lookup"| CG
        CL -->|"Required By lookup"| CP["Parent CPQ line"]
        CL -->|"Upgraded or renewed lookup"| CA["Subscription or Asset"]
    end
    subgraph RCA[Revenue Cloud]
        RQ["Quote"] --> RL["QuoteLineItem"]
        RQ --> RG["QuoteLineGroup"]
        RL -->|"Group membership"| RG
        RL --> RR["QuoteLineRelationship"]
        RL --> RT["QuoteLineItemAttribute"]
        RL --> RA["QuoteAction"] -->|"Source asset"| RS["Asset"]
    end
```

| Dimension | Objects and signals | How to interpret them |
|---|---|---|
| Lifecycle and readiness | `SBQQ__Quote__c.SBQQ__Type__c`, `SBQQ__Ordered__c`, `SBQQ__Status__c`, `SBQQ__Primary__c`, `SBQQ__Uncalculated__c` | Type splits `Quote`, `Amendment`, `Renewal`, and `Re-Quote`. Ordered status is independent of type. Primary selection is per opportunity. Flag an uncalculated quote before using its totals as a financial baseline. |
| Commercial term | Line `SBQQ__SubscriptionPricing__c`, `SBQQ__SubscriptionType__c`, effective dates, effective term, and `Product2` subscription fields | Identify one-time, fixed-term, or evergreen conditions. Compare effective dates and terms for each sellable line. `Renewable` alone is weak evidence because it is the CPQ product field default in this org (D-30). |
| Grouping | Quote `SBQQ__LineItemsGrouped__c`, `SBQQ__QuoteLineGroup__c`, line `SBQQ__Group__c` | The lookup identifies membership. Group dates, term, and discount may affect line prices. Check for missing or inconsistent memberships. |
| Bundle hierarchy | Line `SBQQ__Bundle__c`, `SBQQ__RequiredBy__c`, `SBQQ__ProductOption__c`, `SBQQ__Bundled__c`, `SBQQ__DynamicOptionId__c` | `RequiredBy` identifies the immediate parent on a saved line. A child can itself be a parent. Validate all edges and derive the root by walking the hierarchy. `Bundled` conveys price inclusion and can differ between children of the same bundle. |
| Configuration | `SBQQ__ConfigurationAttribute__c`, product and feature applicability, persisted target fields and `Product2.SBQQ__HasConfigurationAttributes__c` where applicable | Catalog metadata determines where to look. A populated line field preserves a selection only after its attribute definition, applicable product, and value semantics are understood. |
| Segmentation | Line `SBQQ__SegmentKey__c`, `SBQQ__SegmentIndex__c`, `SBQQ__SegmentLabel__c`, dates, and `SBQQ__Dimension__c` where exposed | Group within a quote by segment identity and sort by dates/index. Test partial or single-index series as well as complete series. Multiple date ranges or repeated products alone can also arise from ordinary lines or groups. |
| Lifecycle origin | `Opportunity`, `Contract`, `SBQQ__Subscription__c`, `Asset`, and upstream quote-line references | Separate newly added lines from retained, reduced, cancelled, or renewed items. Capture asset and subscription identity at the line level even when the quote references a single master contract. |
| Pricing dependency | Discount schedules, block prices, percent-of-total base and scope, contracted prices, and calculated amounts | Classify the price inputs separately from commercial term and structure. An otherwise standalone product can require a catalog rule or a pricing procedure. |

[CPQ quote fields](https://help.salesforce.com/s/articleView?id=sf.cpq_quote_fields.htm&language=en_US&type=5), [CPQ calculator fields](https://help.salesforce.com/s/articleView?id=000382245&language=en_US&type=1), [CPQ quote-line model](https://developer.salesforce.com/docs/revenue/cpq-developer-guide/guide/cpq-api-quoteline-model-1.html), [Q4 segment ordering, D-36](../DECISIONS.md)

## 4. Complex quote mappings

In the CPQ column, **quote** is `SBQQ__Quote__c`, **line** is `SBQQ__QuoteLine__c`, **group** is `SBQQ__QuoteLineGroup__c`, and **option** is `SBQQ__ProductOption__c`. Target fields are qualified where their owning object varies.

### 4.1 Quote type, commercial status, and order state

| CPQ object and field | RCA field or related record | Treatment and gap |
|---|---|---|
| `SBQQ__Quote__c.SBQQ__Type__c` | `Quote.OriginalActionType`, `QuoteAction` | **Generate / audit.** RCA’s read-only `OriginalActionType` exposes values including `Add`, `Amend`, `Cancel`, and `Renew`. Lifecycle actions depend on the transaction and its assets. `Quote.TransactionType` exposes configurator choices such as `StandardConfigurator`. Retain legacy `Re-Quote` pending review of what it means for the business and which transaction it replaces. |
| `SBQQ__Status__c`, `SBQQ__Primary__c` | `Quote.Status` and opportunity synchronization behavior | **Copy / audit.** The CPQ status values observed through describe are available on the RCA status picklist. Validate allowed transitions and what `Primary` must preserve. A matching status label conveys neither approval history nor a decision to sync the quote to the opportunity. |
| `SBQQ__Ordered__c`, order and contracting references | `Order`, `OrderItem`, `Contract`, and asset lifecycle records | **Audit / resolve.** For an ordered quote, reconcile any existing downstream records before deciding whether a native quote is needed. Creating fresh downstream transactions could duplicate a recorded sale or fulfillment. |
| `SBQQ__Account__c`, `SBQQ__MasterContract__c` | `Quote.QuoteAccountId`, `Quote.ContractId`, `Quote.PricingContractId` | **Resolve / audit.** Describe exposes these target fields, while standard `Quote.AccountId` is read-only in this org. Establish which account and contract role the target process requires. A master contract reference alone cannot identify the assets affected by a transaction. |

[CPQ quote fields](https://help.salesforce.com/s/articleView?id=sf.cpq_quote_fields.htm&language=en_US&type=5), [RCA quote fields](https://developer.salesforce.com/docs/revenue/revenue-management/guide/quote-and-order-capture-fields-on-quote.html), [RCA `QuoteAction` reference](https://developer.salesforce.com/docs/platform/object-reference/references/standard-objects/object-quoteaction.html)

### 4.2 Fixed terms, evergreen subscriptions, and billing

| CPQ object and field | RCA field or related record | Treatment and gap |
|---|---|---|
| `Product2` and quote-line `SBQQ__SubscriptionType__c`, `SBQQ__SubscriptionPricing__c` | `ProductSellingModel.SellingModelType`, `PricingTerm`, `PricingTermUnit`; `ProductSellingModelOption`; `PricebookEntry.ProductSellingModelId` | **Resolve.** Match `OneTime`, `TermDefined`, or `Evergreen` using recurring behavior, term and pricing basis. Target price-book entry and selling model must agree on product and currency. The current default option can be unsuitable for a particular line. |
| Line, group and quote `SBQQ__StartDate__c`, `SBQQ__EndDate__c`, `SBQQ__SubscriptionTerm__c`; line `SBQQ__EffectiveStartDate__c`, `SBQQ__EffectiveEndDate__c`, `SBQQ__EffectiveSubscriptionTerm__c`, `SBQQ__DefaultSubscriptionTerm__c` | `Quote.StartDate`, `QuoteLineItem.StartDate`, `EndDate`, `SubscriptionTerm`; candidate local fields `Quote.RLM_EndDate__c`, `RLM_TermMonths__c` | **Copy / derive.** CPQ evaluates dates from line to group to quote. An applicable explicit end date takes precedence over a term when determining proration. Effective fields help recover inherited values. When deriving dates, verify the org’s proration unit, month ends, leap days, and date boundaries. Evergreen lines may have an open end and need the intended RCA billing behavior verified. The local header end/term fields require confirmation of their downstream use. |
| Line and quote `SBQQ__BillingFrequency__c`; line `SBQQ__BillingType__c` | `QuoteLineItem.BillingFrequency`, `PeriodBoundary`, `PeriodBoundaryDay`, `PeriodBoundaryStartMonth`, candidate `BillingTreatmentId` | **Resolve.** `Monthly`, `Quarterly`, and `Annual` share labels. CPQ `Semiannual` corresponds to the RCA value spelled `Semi-Annual`. Validate cadence and alignment independently. CPQ `Invoice Plan` and RCA `MilestonePlan` need a billing plan comparison. `Advance` and `Arrears` describe when to bill and cannot be inferred from frequency. |
| CPQ pricing period and `SBQQ__ProrateMultiplier__c` | `QuoteLineItem.PricingTerm`, `PricingTermUnit`, `PricingTermCount` | **Derive / audit.** These target fields are calculated or read-only on the line. Reconcile the source price basis with the RCA selling model and procedure before using a CPQ price as a pricing input. |

[CPQ effective dates and proration](https://help.salesforce.com/s/articleView?id=000270283&language=en_US&type=1), [CPQ billing fields](https://help.salesforce.com/s/articleView?id=sales.blng_basic_field_mapping.htm&language=en_US&type=5), [RCA line fields](https://developer.salesforce.com/docs/revenue/revenue-management/guide/quote-and-order-capture-fields-on-quote-line-item.html)

### 4.3 Quote-line groups

| CPQ object and field | RCA field or related record | Treatment and gap |
|---|---|---|
| `SBQQ__QuoteLineGroup__c.Id`, `SBQQ__Quote__c`, `Name`; line `SBQQ__Group__c` | `QuoteLineGroup.QuoteId`, `Name`; `QuoteLineItem.QuoteLineGroupId` | **Copy / resolve.** Resolve the target quote and the new group ID before attaching member lines. Preserve source group identity, including when two groups have the same name. |
| Group `SBQQ__Number__c`, `SBQQ__StartDate__c`, `SBQQ__EndDate__c`, `SBQQ__SubscriptionTerm__c` | `QuoteLineGroup.StartDate`, `EndDate`; member line dates and term | **Copy / derive / audit.** Preserve source group order as evidence and verify native display order. Resolve inherited terms and dates on member lines, including overrides. Native grouped transactions and ramp schedules have distinct semantics. |
| Group `SBQQ__AdditionalDiscountRate__c` | `QuoteLineGroup.Discount`, or effective target pricing inputs on member lines | **Resolve.** Verify whether RCA applies the group discount in the configured pricing procedure. A source net price may include the group discount already. Choose how to avoid double discounting. |
| Group `SBQQ__Optional__c`, `SBQQ__SeparateContract__c` | Target pricing/inclusion and contracting behavior | **Audit / generate where supported.** Review whether optional groups contribute to totals and whether order or contract creation must separate group members. Group membership alone does not carry those effects. |

[CPQ group membership and inherited values](https://help.salesforce.com/s/articleView?id=000381542&language=en_US&type=1), [RCA `QuoteLineGroup` reference](https://developer.salesforce.com/docs/revenue/revenue-management/guide/sforce-api-objects-quotelinegroup.html)

### 4.4 Bundles and nested options

| CPQ object and field | RCA field or related record | Treatment and gap |
|---|---|---|
| Quote-line `SBQQ__RequiredBy__c`, `SBQQ__Bundle__c`, `SBQQ__OptionLevel__c` | `QuoteLineRelationship.MainQuoteLineId`, `AssociatedQuoteLineId`, `RootQuoteLineId` | **Resolve.** The source parent lookup gives an edge, and each edge joins the corresponding target line IDs. Derive the root across levels. Check missing parents, cross-quote parents, and cycles. `QuoteLineItem.ParentQuoteLineItemId` is read-only in the org describe. |
| Line `SBQQ__ProductOption__c`; option `SBQQ__ConfiguredSKU__c`, `SBQQ__OptionalSKU__c`, `SBQQ__Feature__c` | `ProductRelatedComponent.ParentProductId`, `ChildProductId`, `ProductComponentGroupId`; `QuoteLineRelationship.ProductRelatedComponentId` and `ProductRelationshipTypeId` | **Resolve.** The same child SKU can appear in multiple component groups or under different parents. Resolve the exact target component definition. Dynamic options with `SBQQ__DynamicOptionId__c` require their own catalog match or exception. |
| Option `SBQQ__Required__c`, `SBQQ__Selected__c`, `SBQQ__QuantityEditable__c`, `SBQQ__Number__c` | `ProductRelatedComponent.IsComponentRequired`, `IsQuantityEditable`, `Sequence`, and selected target child lines | **Resolve.** Compare catalog requirements, quantity editability, and presentation order. CPQ’s default-selected flag describes the catalog default. The saved child line records the actual selection for the quote. |
| Option `SBQQ__Type__c`, `SBQQ__Quantity__c`, min/max quantities; line `SBQQ__OptionType__c`, `SBQQ__Quantity__c`, `SBQQ__BundledQuantity__c` | `ProductRelatedComponent.Quantity`, `QuantityScaleMethod`, `MinQuantity`, `MaxQuantity`; `QuoteLineRelationship.AssociatedQuantScaleMethod` | **Resolve.** CPQ option type values include `Component`, `Accessory`, and `Related Product`. Determine whether the stored source line quantity is already multiplied by the parent and whether RCA expects a per-parent input. Test `Proportional` versus `Constant` with a parent quantity above one. |
| `SBQQ__Bundled__c` on the line/option, `SBQQ__OptionDiscount__c`, `SBQQ__OptionDiscountAmount__c`, persisted net prices | `QuoteLineRelationship.AssociatedQuoteLinePricing`, engine-derived `IsPriceInclusive`, and the priced child line | **Resolve / derive.** Decide whether the child is `IncludedInBundlePrice` or `NotIncludedInBundlePrice`. A zero net price can also come from a discount. Preserve the reason for zero and confirm the price after configuration and repricing. |

Catalog definitions and quote selections describe different records. RCA must recognize the applicable components for a configurable quote, including required children, quantity bounds, and selected attributes. Current repricing skips configuration due to the MIGTEST Product Discovery/Decision Tables gap in D-78. Its success alone gives no evidence that a reconstructed bundle can be reopened and validated. [CPQ saved parent lookup](https://help.salesforce.com/s/articleView?id=000382714&language=en_US&type=1), [CPQ dynamic option errors](https://help.salesforce.com/s/articleView?id=000384536&language=en_US&type=1), [RCA quote-line relationships](https://developer.salesforce.com/docs/platform/object-reference/references/standard-objects/object-quotelinerelationship.html), [RCA product configuration](https://developer.salesforce.com/docs/revenue/revenue-management/guide/connect-resources-product-configurator-configure.html), [Place Sales Transaction quantity scaling](https://developer.salesforce.com/docs/revenue/revenue-management/guide/connect-resources-place-sales-transaction.html)

### 4.5 Configuration attributes

| CPQ object and field | RCA field or related record | Treatment and gap |
|---|---|---|
| `SBQQ__ConfigurationAttribute__c.SBQQ__TargetField__c`, `SBQQ__Product__c`, `SBQQ__Feature__c`, `SBQQ__ApplyToProductOptions__c` | `AttributeDefinition`, applicable product or classification metadata | **Resolve.** Map by source definition, configured product or feature, target definition, and data type. Compare whether the attribute applies to the parent, individual options, or both. |
| Persisted source value on the quote line and, where applicable, the product option’s default field | `QuoteLineItemAttribute.QuoteLineItemId`, `AttributeDefinitionId`, `AttributeValue`, `AttributePicklistValueId` | **Resolve / copy.** Use the selected line value, distinguishing an explicit value, an inherited default, and an unset value. A text label such as `256 GB` may require a target picklist value ID, while a numeric definition requires its documented format and units. |
| CPQ Twin Fields, price rules, and calculator-plugin behavior | Configurator rules, Salesforce Pricing context and procedure, and calculated results | **Generate / audit.** Recreate the required outcome if an attribute drives selection, price, or quantity. A stored attribute value alone does not reproduce the rule. The target `QuoteLineItemAttribute` object is virtual, so verify interaction with the intended write mechanism and runtime identity. |

[CPQ configuration values and Twin Fields](https://help.salesforce.com/s/articleView?id=000381893&language=en_US&type=1), [RCA `QuoteLineItemAttribute` reference](https://developer.salesforce.com/docs/revenue/revenue-management/guide/sforce-api-objects-quotelineitemattribute.html)

### 4.6 Multidimensional quotes and ramps

CPQ multidimensional quoting (MDQ) stores separate lines for segments of a product with a price dimension. A segment has its own dates, quantity, and price and can share the display line number with other segments. Use the segment key and underlying line IDs to distinguish two instances of the same product. Read the price dimension and explicit dates to identify annual, custom, partial, or one-time behavior where applicable. A one-time charge can appear beside an MDQ subscription without following its recurring schedule. [CPQ multidimensional products](https://help.salesforce.com/s/articleView?id=sales.cpq_mdq_products.htm&language=en_US&type=5), [CPQ segment fields](https://help.salesforce.com/s/articleView?id=000381779&language=en_US&type=1), [Q4 fixture](Phase-04-Test-Data.md)

| CPQ object and field | RCA field or related record | Treatment and gap |
|---|---|---|
| Line `SBQQ__SegmentKey__c`, `SBQQ__SegmentIndex__c`, `SBQQ__SegmentLabel__c`; price dimension `SBQQ__Dimension__c` where exposed | Line-ramp `QuoteLineItem.RampIdentifier`, `SegmentIdentifier`, `SegmentName`, `SegmentType`, `IsPrimarySegment` | **Generate / audit.** Use the source key and index for lineage and ordering. The recorded segment dates and price dimension inform the target schedule. Describe shows the RCA field names, but an individually writeable field provides no guarantee that raw DML constructs a native ramp. |
| Line `SBQQ__StartDate__c`, `SBQQ__EndDate__c`, effective dates, `SBQQ__Quantity__c`, discount, price and previous-segment inputs | Segment dates, quantity, discount, and `UnitPriceUplift` where applicable | **Copy / resolve / derive.** Check the date convention and price basis per segment. An uplift can encode a relative pricing rule or just explain a persisted price. CPQ previous-segment currency values require interpretation before mapping to a percentage. |
| Lines with common schedules, or different product sets with separate calendars | `QuoteLineGroup.QuoteId`, `IsRamped`, `StartDate`, `EndDate`, `ParentQuoteLineGroupId`, and `QuoteLineItem.QuoteLineGroupId` | **Generate / resolve.** A group ramp uses dated groups for segments. With multiple schedules enabled, the parent group identifies a schedule and nested groups identify its segments. CPQ MDQ boundaries may span several distinct calendars in one quote. |

**Line ramps.** Salesforce documents the Create and Update Ramp Deal operations for line-level ramp segments, followed by Place Sales Transaction with the returned context. Creation supports `YEARLY`, `CUSTOM`, and `FREE_TRIAL` inputs. Current documentation limits line ramps to eligible term-defined products, excludes bundles, and requires consecutive ranges without gaps or overlaps. The org describe exposes stored segment types `Yearly`, `Custom`, `FreeTrial`, and `Prorated`. A short CPQ segment needs verification against what the RCA operation generates. [Create Ramp Deal](https://developer.salesforce.com/docs/revenue/revenue-management/guide/connect-resources-create-ramp-deal.html), [Update Ramp Deal](https://developer.salesforce.com/docs/revenue/revenue-management/guide/connect-resources-update-ramp-deal.html), [RCA ramp constraints](https://help.salesforce.com/s/articleView?id=ind.qocal_considerations_ramp_deals.htm&language=en_US&type=5)

**Group ramps.** Group ramps can carry ramped lines and non-ramped lines together. Eligible bundles depend on selling models and quantity scaling across components. Check the Salesforce support table against the specific hierarchy. Clone Sales Transaction can clone the last ramp segment with its options for which lines to carry. Verify segment membership, multiple schedule settings, and eventual asset state periods on a native fixture. [Group ramp structure](https://help.salesforce.com/s/articleView?id=ind.qocal_ramp_deals_asset_considerations.htm&language=en_US&type=5), [Clone Sales Transaction](https://developer.salesforce.com/docs/revenue/revenue-management/guide/connect-resources-clone-sales-transaction.html), [Supported ramp products](https://help.salesforce.com/s/articleView?id=ind.qocal_considerations_ramp_deals.htm&language=en_US&type=5)

### 4.7 Amendments, renewals, and historical orders

CPQ’s amendment starts from an existing contract and its subscriptions or assets. A line can carry the prior quantity, the requested end quantity, and a calculated effective quantity used for pricing. A renewal starts from prior subscriptions or assets and can apply new dates, prices, and uplift. CPQ contract settings and renewal method affect those results. Capture both the historical transaction and the commercial state that existed immediately before it. [CPQ legacy subscriptions and assets](https://help.salesforce.com/s/articleView?id=Salesforce-CPQ-Legacy-Data-Upload-with-Renewals-and-Amendments&language=en_US&type=1), [CPQ renewal dates](https://help.salesforce.com/s/articleView?id=000381716&language=en_US&type=1)

| CPQ object and field | RCA field or related record | Treatment and gap |
|---|---|---|
| Quote `SBQQ__MasterContract__c`; `Opportunity.SBQQ__AmendedContract__c`, `SBQQ__RenewedContract__c` | `Quote.ContractId`, `QuoteAction` and target contract or asset records | **Resolve / generate.** Use the contract as lineage. Determine affected assets per line. One legacy contract may cover several products, assets, and service periods. |
| Amendment line `SBQQ__UpgradedSubscription__c`, `SBQQ__UpgradedAsset__c`; renewal line `SBQQ__RenewedSubscription__c`, `SBQQ__RenewedAsset__c` and `SBQQ__Renewal__c` | `QuoteLineItem.QuoteActionId` → `QuoteAction.SourceAssetId` → `Asset` | **Resolve / generate.** Match the specific asset as of the effective date. Multiple assets can share an account and SKU. Preserve the source reference even when no target asset exists or when a line rolls up multiple historical subscriptions. |
| Amendment line `SBQQ__PriorQuantity__c`, `SBQQ__Quantity__c`, `SBQQ__EffectiveQuantity__c`, `SBQQ__UpgradedQuantity__c`, and effective dates | Native amendment quantity change and quote-line `StartQuantity`, `Quantity`, `EndQuantity` | **Derive / generate.** Establish the baseline and compare requested end quantity to derive the signed change. Read the returned RCA line and engine detail to verify how the action represents the change. In this org’s describe, `EndQuantity` is read-only. A no-change line, a decrease, and a full removal have different semantics. |
| Renewal line dates and price; quote or contract `SBQQ__RenewalTerm__c`, `SBQQ__RenewalUpliftRate__c`; subscription `SBQQ__RenewalQuantity__c` | Native renewal effective date and affected asset(s), resulting line term, price and quantity | **Resolve / derive / generate.** Verify the pricing and term behavior for end-of-term, early, and co-termed renewals. Renewed quantity and price may differ from the source asset state. Existing-asset renewal lines and newly added products can coexist in the same quote. |
| `SBQQ__Subscription__c.SBQQ__Contract__c`, `SBQQ__Product__c`, `SBQQ__OrderProduct__c`, `SBQQ__RevisedSubscription__c`, `SBQQ__OriginalQuoteLine__c`, dates, quantities and segment fields | `Asset`, `AssetAction` (`AssetId`, `ActionDate`, `QuantityChange`), `AssetStatePeriod` (`AssetId`, `StartDate`, `EndDate`, `Quantity`, `Amount`) | **Resolve / audit.** Define the correct baseline and effective-date history before assessing quote portability. There can be one-to-many relationships across legacy subscriptions, ramp segments and target asset state periods. |
| Legacy quote-line pricing breakdown and calculated changes | `QuoteLineDetail.QuoteLineItemId`, `EffectiveFrom`, `EffectiveTo`, `Quantity`, `NetUnitPrice`, `TotalPrice` | **Generate / audit.** RCA generates details for changes including reductions, renewals and repricing. `QuoteLineDetail` was not createable in the admin describe. These rows are reconciliation evidence after the transaction operation. |

An in-flight lifecycle quote requires a matched, usable RCA asset baseline to remain operational. An ordered or contracted quote also needs a decision about the downstream order, contract, asset, and billing history. A historical reference can preserve the original economics and lineage without carrying native transaction behavior. Review these cases explicitly before deciding which records to migrate. [RCA amendment API](https://developer.salesforce.com/docs/revenue/revenue-management/guide/connect-resources-assets-amend.html), [RCA renewal action](https://developer.salesforce.com/docs/revenue/revenue-management/guide/actions-obj-renew-assets.html), [RCA `QuoteAction` reference](https://developer.salesforce.com/docs/platform/object-reference/references/standard-objects/object-quoteaction.html), [RCA `QuoteLineDetail` reference](https://developer.salesforce.com/docs/revenue/revenue-management/guide/sforce-api-objects-quotelinedetail.html), [Salesforce migration strategies](https://help.salesforce.com/s/articleView?id=ind.rev_migration_strategies_details.htm&language=en_US&type=5)

### 4.8 Prices, discounts, and dependent totals

| CPQ object and field | RCA field or related record | Treatment and gap |
|---|---|---|
| Line `SBQQ__NetPrice__c`, `SBQQ__NetTotal__c`, `SBQQ__UnproratedNetPrice__c`, `SBQQ__ProrateMultiplier__c`, and quantity | `QuoteLineItem.UnitPrice`, derived `NetUnitPrice`, `TotalPrice`, `PricingTermCount`, and `CPQ_Final_Price__c` | **Derive / audit.** Establish whether source net price is per base period, already prorated, or represents the whole term. Normalize only against verified target pricing behavior. Reconcile after reprice using original precision and rounding at the appropriate level. |
| `SBQQ__Discount__c`, `SBQQ__AdditionalDiscountAmount__c`, other discount inputs, group discount, and CPQ price-waterfall amounts | `QuoteLineItem.Discount`, `DiscountAmount`, `CPQ_Discount__c`, group discount, or configured price adjustments | **Resolve / audit.** Identify percent versus fixed amount and the scope of the adjustment. Copied net prices can already reflect discounts. The current audit fields record source values without recreating the pricing waterfall. |
| `SBQQ__DiscountSchedule__c`, `SBQQ__DiscountTier__c`, `SBQQ__DiscountScheduleType__c`, `SBQQ__BlockPrice__c`, `SBQQ__ContractedPrice__c` | Applicable Salesforce Pricing inputs, including candidate price adjustment schedules and tiers where appropriate | **Resolve / generate / audit.** Compare volume breaks, tier ranges and slab calculations, block amounts, contractual applicability, effective dates, and stacking. Reusing a final unit price gives a snapshot and does not preserve reprice after a quantity change. |
| `SBQQ__SubscriptionPricing__c = Percent Of Total` where used, `SBQQ__SubscriptionPercent__c`, `SBQQ__SubscriptionBase__c`, `SBQQ__SubscriptionScope__c`, eligible base lines | Candidate derived pricing, or a preserved price tied to the source baseline | **Resolve / derive.** Document base-line selection, the base price measure, scope, and percentage. For example, 10% of a $1,000 eligible group is $100. If the group changes to $1,200, an equivalent editable rule produces $120. A stored $100 price preserves the original transaction only. |
| Line or group `SBQQ__Optional__c`, bundled price inclusion, CPQ quote `SBQQ__NetAmount__c` | Native inclusion behavior, relationship or option state, computed RCA subtotal and taxes | **Resolve / derive / audit.** Separate displayed options from counted revenue. Verify zero-price inclusions, currency rounding, and tax basis. Compare equivalent pre-tax totals and compare tax separately under the chosen policy. |

[CPQ product pricing](https://help.salesforce.com/s/articleView?id=sf.cpq_product_pricing_overview.htm&language=en_US&release=246.15.0&type=5), [RCA price adjustment schedules](https://help.salesforce.com/s/articleView?id=ind.pricing_pricing_discount_adjustment_schedules_salesforce_pricing.htm&language=en_US&type=5), [Existing project pricing evidence](Phase-14-Reprice-Research.md)

## 5. Worked source-to-target cases

These examples are illustrative fixtures for review. Prices are USD, pre-tax, and use simple arithmetic so reviewers can see what is being compared. Expected prices and behavior describe the commercial outcome to reconcile in a native fixture.

| ID and case | CPQ records and amounts | Expected RCA result and what to verify after reprice |
|---|---|---|
| **C18-1 · Plain 24-month term** | One fixed-term line, quantity `1`, 2027-01-01 through 2028-12-31. No group, bundle, or segment fields. Source whole-term net amount `$240`. | One ordinary `QuoteLineItem` with a term-defined selling model, the same dates, and subtotal `$240`. If the selected RCA pricing model counts two annual periods and multiplies the unit input by two, copying `$240` as an annual rate would produce `$480`. Verify the intended pricing basis, calculated period count, and reconciliation to `$240`. |
| **C18-2 · Two-segment MDQ with setup fee** | The recurring product has one key and indexes `1` and `2`. 2027 segment `10 × $100 = $1,000`. 2028 segment `15 × $110 = $1,650`. One independent one-time fee `1 × $200` on 2027-01-01. Total `$2,850`. | Two consecutive annual periods belonging to one native ramp, plus one separate one-time line charged once. Confirm that repeated source display line numbers did not merge segments, Year 2 did not reuse Year 1 quantity, and subtotal remains `$2,850`. |
| **C18-3 · Independent ramp schedules** | Software runs 2027–2028 in two calendar-year segments, `5 × $200 = $1,000` and `8 × $200 = $1,600`. Services run 2027-01-01 through 2027-06-30 in two custom three-month segments, `1 × $300` and `2 × $300`. Total `$3,500`. | With multiple group schedules enabled and suitable term-defined products, verify two distinct schedules, their child segment groups, and proper line membership. Each schedule keeps its date boundaries and quantity and price changes after reprice. Verify the `$3,500` total and confirm that cloning a software segment leaves the services schedule intact. |
| **C18-4 · Nested bundle with attributes** | Quote two configured kits for 2027-01-01 at `$500` each. Each kit includes one controller at `$0`, with two modules at `$50` each per controller. The controller’s saved selection is `256 GB`. Effective quantities are kit `2`, controller `2`, module `4`. Total `$1,200`. | Root kit → controller → module, with the kit as the root for both relationships. The controller’s typed or picklist attribute resolves to `256 GB`. Reconfigure and reprice to confirm modules remain quantity `4`, the controller remains included, and subtotal is `$1,200`. Passing already-scaled quantity `4` as a ratio under a parent of `2` would produce `8`. |
| **C18-5 · Group dates and discount** | Quote starts 2027-01-01. Group A covers 2027-04-01 through 2027-09-30. Member quantity `2` has a `$300` pre-discount price for the inherited six-month period. A 10% group discount brings it to `$270` per unit and `$540` total. | One ordinary `QuoteLineGroup` and one member line, with inherited six-month dates. Verify the `$540` subtotal. Applying 10% again to the already discounted `$270` would yield `$486`. Add a member override in a variant to confirm line-level precedence. |
| **C18-6 · Seat reduction** | Prior subscription quantity `10`, requested end quantity `7`, effective change `−3` from 2027-10-01 with service through 2027-12-31. Assume `$100` per seat per month with a three-month credit. The amendment net is `−$900`. | Match the existing asset and verify its effective state before applying the reduction. Confirm the quote action refers to that asset and the commercial effect is `10 → 7` with a credit of `$900` for the remaining term. After pricing, examine signed quantity and price detail. Forcing a positive delta or creating a disconnected sale of seven seats fails this case. |
| **C18-7 · Renewal with missing target asset** | Renewal line refers to a legacy subscription for four seats, 2028-01-01 through 2028-12-31, `4 × $150 = $600`. The original subscription has no resolved RCA asset. | Preserve the source subscription ID, dates, quantity, and `$600` source total for review. Native renewal and post-reprice parity are pending an approved asset match or baseline. A history-only disposition preserves `$600` as historical source value without an operational renewal action. |

## 6. Evidence and validation

### 6.1 Read-only evidence from `cpq2rca`

The 2026-11-27 API v68.0 observations came from an admin-visible describe and aggregate query pass. Counts refer to records visible to that user at the time. Object presence and describe flags establish schema availability. The same calls do not establish Bulk or transaction API compatibility, feature settings, integration permissions, or the behavior of records created by those APIs.

| Check | Observed result | What it supports |
|---|---|---|
| `SBQQ__Quote__c` grouped by `SBQQ__Type__c` and `SBQQ__Ordered__c` | **506** rows, all `Quote` and unordered | Current records give no observed amendment, renewal, re-quote, or ordered quote example. Describe exposes those quote types independently of current use. |
| `SBQQ__QuoteLine__c` with non-null `SBQQ__SegmentKey__c` | **2** rows | The org exposes segment evidence. The project’s documented Q4 fixture gives an example of two MDQ rows and the worker’s rejection behavior. |
| `SBQQ__QuoteLine__c` with non-null `SBQQ__RequiredBy__c`; `SBQQ__QuoteLineGroup__c` | **0** child lookup rows and **0** group rows | No source rows in this snapshot exercise saved bundle-child links or quote-line groups. |
| `QuoteLineGroup`, `QuoteLineRelationship`, `QuoteLineItemAttribute`, `QuoteLineDetail` | **0**, **1**, **2**, and **0** records, respectively | RCA exposes and can query the objects. The counts alone give no evidence that the relationship and attribute records came from the same transaction or a migration. |
| `Quote` and `QuoteLineItem` describe | `Quote.OriginalActionType`, `QuoteLineItem.ParentQuoteLineItemId`, `PricingTermCount`, `NetUnitPrice`, `TotalPrice`, `EndQuantity` are read-only | Read these fields to verify engine behavior. Use the applicable relationships and transaction context for the corresponding writes. |
| Related object describe | Group, relationship, and attribute objects reported createable and queryable to the admin. `QuoteLineDetail` reported queryable and non-createable. | Validate operation support and permissions separately as the migration integration user. The attribute object’s virtual storage also warrants a specific check. |

The queries below reproduce the aggregate survey. Run read-only checks against `cpq2rca`. Treat org counts as a dated snapshot. [Repository ground rules](../../README.md#ground-rules)

```sql
SELECT SBQQ__Type__c, SBQQ__Ordered__c, COUNT(Id) rowCount
FROM SBQQ__Quote__c
GROUP BY SBQQ__Type__c, SBQQ__Ordered__c

SELECT COUNT() FROM SBQQ__QuoteLine__c WHERE SBQQ__SegmentKey__c != null
SELECT COUNT() FROM SBQQ__QuoteLine__c WHERE SBQQ__RequiredBy__c != null
SELECT COUNT() FROM SBQQ__QuoteLineGroup__c
SELECT COUNT() FROM QuoteLineGroup
SELECT COUNT() FROM QuoteLineRelationship
SELECT COUNT() FROM QuoteLineItemAttribute
SELECT COUNT() FROM QuoteLineDetail
```

### 6.2 Evidence to collect before approving a native mapping

| Check | Evidence required |
|---|---|
| Source completeness | Capture the saved header, lines, groups, selected attributes and catalog references where applicable. Confirm calculated status, dates, currency, term basis, selected versus optional lines, and original pre-tax totals. Include a segment with index `1` only, an unsegmented term over 12 months, and a line whose group supplies dates. |
| Target configuration and permissions | Verify the intended integration identity can read and use each object and field. Confirm the feature settings, selling model and PBE assignment, bundle component and attribute definitions, and pricing procedure. Include a missing or ambiguous mapping for each applicable dependency. |
| Relationships and quantities | Match target relationship edges, root and parent identities, group/schedule membership, typed attributes, and ordered segment ranges. Include a repeated SKU, parent quantity greater than one, a zero-price option, and an orphaned source child. |
| Financial and lifecycle parity | Compare individual segments, signed changes, and quote subtotal after processing. Record original CPQ amounts, target pricing input basis, calculated target amounts, rounding, and any agreed difference. When operational scope calls for it, confirm the editor can reopen and reprice the quote and verify the asset baseline and state transitions on applicable lifecycle actions. |
| Exceptions and reconciliation | Exercise unsupported ramp shapes, missing attribute definitions, incompatible selling models, and unmatched or ambiguous assets. Confirm reviewers can tie the exception to the source quote and line, understand the reason, and see the disposition. |

Current CPQ data is read-only. Any later scenario that needs new source data requires an approved way to obtain representative fixtures consistent with that rule. The calculations in §5 and the read-only survey establish the expected outcomes and available schema. Operational sign-off depends on observing native results for the cases selected in §7.

## 7. Decisions for sign-off before design

| Decision | What reviewers need to agree |
|---|---|
| **Record disposition** | For each initial sale, ordered quote, amendment, renewal, and re-quote, choose the required outcome such as a native editable and orderable quote, a read-only historical reference, or a manual exception. Confirm how the result should relate to the source quote and opportunity. |
| **Commercial structures** | Agree which ordinary groups, two-level ramps, line ramps, nested bundles, dynamic options, attributes, and combinations must retain native editability. Specify whether optional, zero-price, and contracted group behavior must carry through ordering. |
| **Financial and date parity** | Agree which exact amounts, dates, currencies, and boundaries must survive the first reprice, and when a later edit may invoke current RCA catalog pricing. Set rounding tolerance and compare tax on the agreed basis. |
| **Catalog and asset prerequisites** | Confirm the authoritative product, component, attribute, selling-model and price-book mappings. Decide how asset baselines and already-created orders, contracts, and subscriptions are established before an operational lifecycle quote is attempted. |
| **Exception handling** | Agree when missing or ambiguous data requires holding the whole quote, using a historical disposition, or routing to manual resolution. Define the evidence reviewers need to resolve each case. |
| **Readiness for design** | Confirm the scope choices, close or explicitly defer each mapping gap, and record the agreed decisions in [DECISIONS.md](../DECISIONS.md). Preserve pending fields and scenario checks in this research record. |
