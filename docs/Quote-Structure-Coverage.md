# CPQ quote structure coverage

| | |
|---|---|
| As of | 7 December 2026, branch `contract-migration` (D-150: the Phase 19 path is the only quote migration, with no switches) |
| Target org | `cpq2rca` only |
| Source of truth | Hold rules in [validate.py](../migration-service/app/migration/validate.py) and write checks in [load_plan.py](../migration-service/app/migration/load_plan.py) |
| Related | [Showcase test cases and results](TEST-CASES.md), [Phase 19 design](phases/Phase-19-Quote-Migration-Design.md), [Phase 20 design](phases/Phase-20-Ramped-Bundle-Design.md), [decision log](DECISIONS.md) |

This page lists every CPQ quote structure that the quote migration supports, holds, or does not yet cover. Use it to choose and track the next phases. Update a row when a showcase case proves a new path or a new rule is added. The **Example** column names the showcase case in [TEST-CASES.md](TEST-CASES.md) (account `MIGTEST Showcase`) that proves the row; the older Phase 19/20 test quotes were deleted on 7 December 2026 (D-149).

## Status key

| Status | Meaning |
|---|---|
| ✅ Live-verified | Migrated through the console path and repriced, every line and the subtotal checked against CPQ (last run: 7 December 2026) |
| 🟡 Built, not verified live | The code supports it, but no live run has confirmed it yet. Add a showcase case to prove it |
| ⛔ Held by rule | The validator or loader fails the quote on purpose with the code shown. Nothing is written to RCA, or a partial write is cleaned up |
| ⚠️ Not covered | There is no rule and no test quote, so the outcome is unknown. It may migrate and then report `PRICE_DRIFT` |

Shape keys have the form `Type|ordered|Status|features`, for example `Quote|false|Draft|attribute+bundle`. The shape is recorded on the migration job for tracking; since D-150 there is no shape list: every shape is attempted, and only the ⛔ hold rules refuse a quote. `scripts/showcase/preview_quotes.py` shows the shape and any hold without writing anything.

## A. Standalone lines and quote header

| # | CPQ quote structure | Example | Status | Code / note |
|---|---|---|---|---|
| A1 | One-time + 12-month subscription, line discount | TQ-01 to TQ-04 | ✅ | `standalone` |
| A2 | One subscription, 24 or 36 months (whole years) | TQ-13 | ✅ | `long-term` |
| A3 | Amendment, Renewal, Re-Quote; ordered or not | TQ-12 (ordered Quote) | ✅ unordered / ➖ ordered | D-100: an unordered quote of any type migrates as a new RCA quote; type and ordered flag kept on the job. Unordered **Amendment** quotes take the Phase 34 path instead (A17). **Ordered** quotes of any type are not listed and fail with `ALREADY_ORDERED` if submitted; they migrate with their contract (D-156) |
| A4 | Non-whole-year term (for example 6, 18 or 30 months) | TQ-22 (18 months) | ⛔ | `QUOTE_DATA_NOT_RECONCILABLE`: only whole-year annual normalisation. Phase 21 tried and reverted (D-109): CPQ prorates by months, RCA by days (6 months: 50.00 vs 49.59). Proven for 18 months; the code holds only terms over 12 months, so a 6-month term is not held and may show `PRICE_DRIFT` (untested) |
| A5 | Term in non-whole months, or a prorated partial period | — | ⛔ | `QUOTE_DATA_NOT_RECONCILABLE`. Reverted with Phase 21 (D-109) |
| A6 | Optional line (`SBQQ__Optional__c`) | — | ⛔ | `STRUCTURE_NOT_SUPPORTED` |
| A7 | Percent-of-total pricing (support, warranty) | — | ⛔ | `STRUCTURE_NOT_SUPPORTED` |
| A8 | Billing frequency other than Monthly, Quarterly, Semiannual or Annual (for example Invoice Plan) | — | ⛔ | `STRUCTURE_NOT_SUPPORTED` |
| A9 | Effective quantity differs from quantity (amendment delta, cancelled or negative line) | — | ⛔ | `QUOTE_DATA_NOT_RECONCILABLE` on a new-sale quote. Unordered CPQ amendment quotes are migrated by Phase 34 (A17) |
| A10 | Status other than Draft (In Review, Approved, Presented, Accepted, Rejected) | — | 🟡 | Allowed when the status exists on the RCA Quote; no test quote |
| A11 | Evergreen subscription | — | ⚠️ | Selling-model mapping exists; no test quote |
| A12 | Non-USD or multi-currency quote | — | ⚠️ | Currency precision is checked; only USD tested |
| A13 | Block pricing, discount schedules (volume or term tiers) | — | ⚠️ | No rule. Net totals are copied and the reprice may drift |
| A14 | Contracted prices, partner or distributor discount, additional discount amount | — | ⚠️ | No rule. The reprice may drift |
| A15 | Usage-based or consumption products | — | ⚠️ | Not modelled |
| A16 | Product with no RCA mapping, or no single price book for every line | TQ-10 | ⛔ | `PRODUCT_NOT_MAPPED` / `PBE_NOT_FOUND` |
| A17 | Unordered CPQ amendment quote of a migrated contract (increase, decrease, cancel, new products) | TQ-05, TQ-06, TQ-07; held: TQ-11 | ✅ | Phase 34: native RCA amendment quote of the migrated contract, every line = CPQ. Held with `CONTRACT_NOT_MIGRATED` until the contract is migrated |

## B. Ramps and MDQ (standalone segmented lines)

| # | CPQ quote structure | Example | Status | Code / note |
|---|---|---|---|---|
| B1 | Annual line ramp or multi-year MDQ (Year dimension), 2 to 4 years, one product | TQ-08 (MDQ), TQ-14 | ✅ | `ramp`. The target product needs `CanRamp = true` |
| B2 | Annual ramp + one-time fee or separate subscription | TQ-14 | ✅ | `ramp` |
| B3 | Annual ramp with a discount in one year | TQ-15 | ✅ | `ramp` |
| B4 | Two separate ramp series on one quote | TQ-16 | ✅ | `ramp` |
| B5 | Group ramp (one CPQ group per year) | TQ-17 | ✅ | `group+ramp` |
| B6 | Two independent group-ramp schedules | — | 🟡 | The loader writes one parent per schedule |
| B7 | Monthly, quarterly or custom-length segments | — | ⛔ | `STRUCTURE_NOT_SUPPORTED`: annual contiguous segments only |
| B8 | Gaps, overlaps or misnumbered segments | — | ⛔ | `STRUCTURE_NOT_SUPPORTED` |
| B9 | Different products inside one segment series (upsell or swap per year) | — | ⛔ | `STRUCTURE_NOT_SUPPORTED`: one product per series |
| B10 | Overlapping group-ramp series that share groups | — | ⛔ | `STRUCTURE_NOT_SUPPORTED` |
| B11 | Ramp whose RCA anchor has a nonzero price uplift | — | ⛔ | Loader `WriteRejected`: needs an explicit uplift mapping |
| B12 | One-time MDQ dimension (a one-time fee per year) | — | ⚠️ | Not tested |
| B13 | Target product with `CanRamp = false` | — | ⛔ | `STRUCTURE_NOT_SUPPORTED` |

## C. Bundles and attributes

| # | CPQ quote structure | Example | Status | Code / note |
|---|---|---|---|---|
| C1 | Nested bundle (kit → controller → module) with a Discount (%) attribute | TQ-18 | ✅ | `attribute+bundle`. The attribute needs a `QUOTE_ATTRIBUTE_MAPPINGS` entry |
| C2 | Two bundle roots on one quote | — | 🟡 | `attribute+bundle` |
| C3 | Bundle + one-time fee or separate subscription | TQ-19 | ✅ | `attribute+bundle` |
| C4 | Discount on the bundle root line | — | 🟡 | `attribute+bundle` |
| C5 | Bundle root with no saved options | — | ⛔ | `STRUCTURE_NOT_SUPPORTED` |
| C6 | Dynamic option (`SBQQ__DynamicOptionId__c`) or an option with no static product option | — | ⛔ | `STRUCTURE_NOT_SUPPORTED` |
| C7 | Option scale differs from RCA (for example an Accessory that scales proportionally) | — | ⛔ | `STRUCTURE_NOT_SUPPORTED` |
| C8 | Component with no unique RCA `ProductRelatedComponent` | — | ⛔ | `PRODUCT_NOT_MAPPED` |
| C9 | Attribute applied to product options (inherited) | — | ⛔ | `STRUCTURE_NOT_SUPPORTED` |
| C10 | Attribute with no configured crosswalk, or an unmapped picklist value | — | ⛔ | `PRODUCT_NOT_MAPPED` |
| C11 | Several CPQ values mapping to one RCA attribute | — | ⛔ | `STRUCTURE_NOT_SUPPORTED` |
| C12 | Text, number or picklist attributes (only Percent tested) | — | 🟡 | The picklist path is built but untested |
| C13 | Configuration attribute object unreadable by the integration user | — | ⛔ | `SOURCE_ACCESS_MISSING` |
| C14 | Optional bundle option | — | ⛔ | `STRUCTURE_NOT_SUPPORTED` (optional line) |
| C15 | Flat bundle with a Related Product option, no attribute | TQ-09 | ✅ | `bundle` |

## D. Bundles combined with ramps (Phase 20)

| # | CPQ quote structure | Example | Status | Code / note |
|---|---|---|---|---|
| D1 | One flat bundle on an annual term, with a ramped child and a flat sibling | TQ-20 | ✅ | `bundle-ramp` |
| D2 | Separate ramp beside a bundle | TQ-23 | ⛔ | `STRUCTURE_NOT_SUPPORTED`: "Ramps with bundle or attribute changes require a separate verified mapping" |
| D3 | Separate ramp + attribute product on the same quote | — | ⛔ | `STRUCTURE_NOT_SUPPORTED` |
| D4 | Nested bundle with ramped children (two or more levels) | — | ⛔ | `QUOTE_DATA_NOT_RECONCILABLE`: flat parent and direct options only |
| D5 | Bundle ramp with configured attributes | — | ⛔ | `STRUCTURE_NOT_SUPPORTED` |
| D6 | Bundle ramp inside CPQ groups | — | ⛔ | `STRUCTURE_NOT_SUPPORTED` |
| D7 | Two bundles, or a bundle plus an unrelated line, where one bundle is ramped | — | ⛔ | `QUOTE_DATA_NOT_RECONCILABLE`: one bundle and no unrelated lines |
| D8 | Bundle ramp with mixed selling models (a one-time option in an annual bundle) | — | ⛔ | `QUOTE_DATA_NOT_RECONCILABLE` |
| D9 | Bundle ramp billed non-annually | — | ⛔ | `QUOTE_DATA_NOT_RECONCILABLE` |
| D10 | Children ramped on different calendars or start dates | — | ⛔ | `QUOTE_DATA_NOT_RECONCILABLE` |
| D11 | Same product twice in one bundle segment | — | ⛔ | `QUOTE_DATA_NOT_RECONCILABLE` |

## E. CPQ groups

| # | CPQ quote structure | Example | Status | Code / note |
|---|---|---|---|---|
| E1 | Group with its own dates and an additional discount | TQ-21 | ✅ | `group` |
| E2 | Optional group, or a group set to separate contract | — | ⛔ | `STRUCTURE_NOT_SUPPORTED` |
| E3 | Grouped quote where some lines have no group | — | ⛔ | `STRUCTURE_NOT_SUPPORTED` |
| E4 | Bundle inside a group | — | ⚠️ | No rule and no test quote |

## Suggested next phases

The order is a first estimate: most common in real CPQ data first, so the likely highest value comes first.

| Priority | Rows | Work |
|---|---|---|
| 1 | D2, D3 | Separate ramp beside a bundle or an attribute product. TQ-23 is the ready-made test quote |
| 2 | B9, D4 | Product change inside a ramp, and nested bundle ramps |
| 3 | A4, A5, B7 | Partial terms need a month-based RCA proration capability, or a business decision to accept RCA's day-based totals (D-109). Non-annual ramp segments are separate work |
| 4 | A6, C14, E2 | Optional lines, options and groups |
| 5 | A13, A14 | Discount schedules and contracted prices. Seed test quotes first to see whether the reprice drifts |
| 6 | A9 | Amendment deltas on non-amendment quotes. Unordered amendment quotes are done (A17, Phase 34) |

## Test quotes

The test quotes are the showcase catalog in [TEST-CASES.md](TEST-CASES.md): account `MIGTEST Showcase`, labelled in `Migration_Test_Case__c`, seeded by `scripts/showcase/seed.py` (`seed.apex`, `seed_quotes.apex`). The earlier Phase 19 / 20 / 21 cohorts (Q-00551 to Q-00671) were deleted on 7 December 2026 (D-149); their seed scripts are still in `scripts/apex/phase19_*.apex`, `phase20_*.apex` and `phase21_*.apex`.
