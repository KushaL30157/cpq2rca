# Phase 21 — Partial subscription terms

| Item | Detail |
|---|---|
| Scope | Standalone term-defined quote lines in A4 and A5 |
| Target org | `cpq2rca` |
| Status | Implemented. Operator acceptance and verified proration rules pending. |
| Decisions | [D-106 and D-107](../DECISIONS.md) |

## Source and target mapping

| Source | RCA mapping |
|---|---|
| A4 whole-month term, such as 6, 18, or 30 months | Keep effective `QuoteLineItem.StartDate` and `EndDate` and write integer `SubscriptionTerm`. When the source has only a start and an integer term, derive the inclusive end date using the existing anniversary date helper. |
| A5 partial month or date-based term | Write the exact start and end dates. Omit `SubscriptionTerm`, which is an integer. A fractional term without an end date is held. |
| CPQ line or quote billing frequency | Map Monthly, Quarterly, Semiannual, or Annual to the existing RCA values. The default is Annual when neither source value is set. The existing `Anniversary` boundary applies. |
| CPQ `SBQQ__ProrateMultiplier__c` | Read when accessible and log alongside the estimated RCA count for diagnostics. It has no direct writable equivalent in the RCA quote-line payload. |
| RCA selling model option and proration policy | Use the existing `ProductSellingModelOption.ProrationPolicyId` for the selected product and selling model. Read its `ProrationPolicyType` and `ArePartialPeriodsAllowed`. RCA owns the calculated `QuoteLineItem.PricingTermCount`. |
| CPQ pre-tax net line total and quantity | Normalize `QuoteLineItem.UnitPrice` using the expected RCA pricing-period count. Preserve the existing `CPQ_Final_Price__c` and `CPQ_Discount__c` audit mappings and the saved CPQ line and quote totals. |

Dates use the effective line value, then the explicit line value, then the quote value. When both dates exist, they determine whether the time span is a whole number of months. Twelve-month and whole-year annual subscriptions stay on the existing path. Grouped quotes, bundles, ramps, and configured-attribute shapes keep their existing rules. [Salesforce CPQ date and term precedence](https://help.salesforce.com/s/articleView?id=000270283&language=en_US&type=1) · [RCA quote-line field reference](https://developer.salesforce.com/docs/industries/fsc-dev-guide/guide/sforce-api-objects-quotelineitem.html)

## Pricing and configuration

Set `PHASE21_PRORATION_RULES` as a JSON object in the Python service. It defaults to `{}`. The key is `scenario|policyId|pricingIntervalMonths|billingFrequency|Anniversary`. Pricing interval comes from the selling model and is independent of the mapped billing frequency. Each policy must be readable, use `StandardTimePeriods`, and allow partial periods.

| Rule value | Calculation |
|---|---|
| `whole-months` | A4 only. Divide the whole-month subscription duration by the selling model's pricing interval in months. |
| `anniversary-days` | A4 or A5. Count completed anniversary pricing periods and add the fraction of the last period used, through the inclusive end date. Divide the used days by that anniversary period's actual day count. |

Example configuration for a scoped operator pilot. These entries illustrate the syntax and require a console result before broader use.

```json
{
  "A4|0mudN000000aLE1QAM|12|Annual|Anniversary": "whole-months",
  "A5|0mudN000000aLE1QAM|1|Monthly|Anniversary": "anniversary-days"
}
```

The on-file RCA evidence includes a six-month annual Anniversary line with a calculated count of 0.5. A separate date-only monthly line used `DayOfPeriod`, which is outside this phase's Anniversary rules. Pricing results for the A4/A5 rollout combinations are pending. Validate each configured method against the selected RCA model and dates, including short months and leap years where applicable. [Salesforce proration examples](https://help.salesforce.com/s/articleView?id=ind.pricing_subscription_variables.htm&language=en_US&type=5)

## Worker behavior and acceptance

1. The existing Phase 19 extract fetches policy data once per chunk when rules are configured. Validation holds partial-term lines with missing access, unsupported or unverified combinations, invalid dates, or unclear source terms. The Phase 19 shape wildcard leaves the Phase 21 rule checks in force.
2. The validator computes `UnitPrice = CPQ NetTotal ÷ Quantity ÷ expected RCA periods` using `Decimal`. It rounds at the RCA unit-price scale and verifies that the result reproduces the CPQ line total at currency precision. The transformer writes the validated dates, term, and price through the existing loader.
3. Repricing continues through the existing request and reconciliation. Match every pre-tax line total and the quote subtotal to the saved CPQ baseline. Price drift is reported on the reprice result and the migrated quote is retained.

The operator owns fixtures and console testing. For each enabled combination, record the source and target quote IDs, exact saved dates, integer or date-only term representation, observed RCA `PricingTermCount`, line totals, and the post-reprice subtotal. Keep the [coverage matrix](../Quote-Structure-Coverage.md) pending until console acceptance is recorded.
