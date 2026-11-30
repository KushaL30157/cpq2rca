# CPQ quote structure coverage

| | |
|---|---|
| As of | 30 November 2026, branch `codex/phase19-quote-migration` (commit `18b66e5` plus the `"*"` shape switch) |
| Target org | `cpq2rca` only |
| Source of truth | Hold rules in [validate.py](../migration-service/app/migration/validate.py) and write checks in [load_plan.py](../migration-service/app/migration/load_plan.py) |
| Related | [Phase 19 design](phases/Phase-19-Quote-Migration-Design.md), [Phase 20 design](phases/Phase-20-Ramped-Bundle-Design.md), [decision log](DECISIONS.md) |

This page lists every CPQ quote structure that the Phase 19/20 migration supports, holds, or does not yet cover. Use it to choose and track the next phases. Update a row when a fixture proves a new path or a new rule is added.

## Status key

| Status | Meaning |
|---|---|
| ✅ Live-verified | Migrated and repriced with matching pre-tax totals through the worker or console |
| 🟡 Built, not verified live | The code supports it, but no live run has confirmed it yet. Several R20 quotes are in this state until their console run is recorded |
| ⛔ Held by rule | The validator or loader fails the quote on purpose with the code shown. Nothing is written to RCA, or a partial write is cleaned up |
| ⚠️ Not covered | There is no rule and no test quote, so the outcome is unknown. It may migrate and then report `PRICE_DRIFT` |

Shape keys have the form `Type|ordered|Status|features`, for example `Quote|false|Draft|attribute+bundle`. The worker migrates a shape only when that key, or `"*"`, is in `PHASE19_VERIFIED_SHAPES`. A ⛔ rule still applies when `"*"` is set.

## A. Standalone lines and quote header

| # | CPQ quote structure | Example | Status | Code / note |
|---|---|---|---|---|
| A1 | One-time + 12-month subscription, line discount | Q-00564 | ✅ | `standalone` |
| A2 | One subscription, 24 or 36 months (whole years) | Q-00565 | ✅ | `long-term` |
| A3 | Amendment, Renewal, Re-Quote; ordered or not | Q-00569 to Q-00575 | ✅ | Type and ordered flag are kept in tracking only |
| A4 | Non-whole-year term (for example 6, 18 or 30 months) | Q-00658 to Q-00666 | ⛔ | `QUOTE_DATA_NOT_RECONCILABLE`: only whole-year annual normalisation. Phase 21 tried and reverted (D-109): CPQ prorates by months, RCA by days (6 months: 50.00 vs 49.59) |
| A5 | Term in non-whole months, or a prorated partial period | Q-00667 to Q-00670 | ⛔ | `QUOTE_DATA_NOT_RECONCILABLE`. Reverted with Phase 21 (D-109) |
| A6 | Optional line (`SBQQ__Optional__c`) | — | ⛔ | `STRUCTURE_NOT_SUPPORTED` |
| A7 | Percent-of-total pricing (support, warranty) | — | ⛔ | `STRUCTURE_NOT_SUPPORTED` |
| A8 | Billing frequency other than Monthly, Quarterly, Semiannual or Annual (for example Invoice Plan) | — | ⛔ | `STRUCTURE_NOT_SUPPORTED` |
| A9 | Effective quantity differs from quantity (amendment delta, cancelled or negative line) | — | ⛔ | `QUOTE_DATA_NOT_RECONCILABLE` |
| A10 | Status other than Draft (In Review, Approved, Presented, Accepted, Rejected) | — | 🟡 | Allowed when the status exists on the RCA Quote; no test quote |
| A11 | Evergreen subscription | — | ⚠️ | Selling-model mapping exists; no test quote |
| A12 | Non-USD or multi-currency quote | — | ⚠️ | Currency precision is checked; only USD tested |
| A13 | Block pricing, discount schedules (volume or term tiers) | — | ⚠️ | No rule. Net totals are copied and the reprice may drift |
| A14 | Contracted prices, partner or distributor discount, additional discount amount | — | ⚠️ | No rule. The reprice may drift |
| A15 | Usage-based or consumption products | — | ⚠️ | Not modelled |
| A16 | Product with no RCA mapping, or no single price book for every line | — | ⛔ | `PRODUCT_NOT_MAPPED` / `PBE_NOT_FOUND` |

## B. Ramps and MDQ (standalone segmented lines)

| # | CPQ quote structure | Example | Status | Code / note |
|---|---|---|---|---|
| B1 | Annual line ramp, 2 to 4 years, one product | Q-00566 ✅; Q-00637 to Q-00641 | ✅ / 🟡 | `ramp`. The target product needs `CanRamp = true` |
| B2 | Annual ramp + one-time fee or separate subscription | Q-00566, Q-00651, Q-00652 | ✅ / 🟡 | `ramp` |
| B3 | Annual ramp with a discount in one year | Q-00642 | 🟡 | `ramp` |
| B4 | Two separate ramp series on one quote | Q-00655 | 🟡 | `ramp` |
| B5 | Group ramp (one CPQ group per year) | Q-00643 | 🟡 | `group+ramp` |
| B6 | Two independent group-ramp schedules | Q-00567 | 🟡 | The loader writes one parent per schedule |
| B7 | Monthly, quarterly or custom-length segments | — | ⛔ | `STRUCTURE_NOT_SUPPORTED`: annual contiguous segments only |
| B8 | Gaps, overlaps or misnumbered segments | — | ⛔ | `STRUCTURE_NOT_SUPPORTED` |
| B9 | Different products inside one segment series (upsell or swap per year) | — | ⛔ | `STRUCTURE_NOT_SUPPORTED`: one product per series |
| B10 | Overlapping group-ramp series that share groups | — | ⛔ | `STRUCTURE_NOT_SUPPORTED` |
| B11 | Ramp whose RCA anchor has a nonzero price uplift | — | ⛔ | Loader `WriteRejected`: needs an explicit uplift mapping |
| B12 | One-time MDQ dimension (a one-time fee per year) | — | ⚠️ | Not tested |
| B13 | Target product with `CanRamp = false` | Q-00553 | ⛔ | `STRUCTURE_NOT_SUPPORTED` |

## C. Bundles and attributes

| # | CPQ quote structure | Example | Status | Code / note |
|---|---|---|---|---|
| C1 | Nested bundle (kit → controller → module) with a Discount (%) attribute | Q-00576 ✅; Q-00644 to Q-00650 | ✅ / 🟡 | `attribute+bundle` |
| C2 | Two bundle roots on one quote | Q-00647 | 🟡 | `attribute+bundle` |
| C3 | Bundle + one-time fee or separate subscription | Q-00653, Q-00654 | 🟡 | `attribute+bundle` |
| C4 | Discount on the bundle root line | Q-00649 | 🟡 | `attribute+bundle` |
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

## D. Bundles combined with ramps (Phase 20)

| # | CPQ quote structure | Example | Status | Code / note |
|---|---|---|---|---|
| D1 | One flat bundle on an annual term, with a ramped child and a flat sibling | Q-00657 | 🟡 | `bundle-ramp`. The loader rehearsal matched 720.30 USD; console run pending |
| D2 | Separate ramp beside a bundle | Q-00656 | ⛔ | `STRUCTURE_NOT_SUPPORTED`: "Ramps with bundle or attribute changes require a separate verified mapping" |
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
| E1 | Group with its own dates and an additional discount | Q-00568 | 🟡 | `group`. Readable since the `Phase19_Console_CPQ_Read` permission set |
| E2 | Optional group, or a group set to separate contract | — | ⛔ | `STRUCTURE_NOT_SUPPORTED` |
| E3 | Grouped quote where some lines have no group | — | ⛔ | `STRUCTURE_NOT_SUPPORTED` |
| E4 | Bundle inside a group | — | ⚠️ | No rule and no test quote |

## Suggested next phases

The order is a first estimate: most common in real CPQ data first, so the likely highest value comes first.

| Priority | Rows | Work |
|---|---|---|
| 1 | D2, D3 | Separate ramp beside a bundle or an attribute product. Q-00656 is the ready-made test quote |
| 2 | B9, D4 | Product change inside a ramp, and nested bundle ramps |
| 3 | A4, A5, B7 | Partial terms need a month-based RCA proration capability, or a business decision to accept RCA's day-based totals (D-109). Non-annual ramp segments are separate work |
| 4 | A6, C14, E2 | Optional lines, options and groups |
| 5 | A13, A14 | Discount schedules and contracted prices. Seed test quotes first to see whether the reprice drifts |
| 6 | A9 | Amendment deltas. This needs a scope decision: today the type and ordered flag are kept in tracking only (D-100) |

## Test quotes

All test quotes are on account `MIGTEST Phase 19` in `cpq2rca`.

| Cohort | Billing name prefix | Quotes | Seeder |
|---|---|---|---|
| Original | `MIGTEST Phase 19` | Q-00551 to Q-00563 | [phase19_seed_quotes.apex](../scripts/apex/phase19_seed_quotes.apex), [phase19_seed_bundle.apex](../scripts/apex/phase19_seed_bundle.apex) |
| C1130 console | `MIGTEST Phase 19 C1130` | Q-00564 to Q-00576 | as above, with [phase19_console_catalog.apex](../scripts/apex/phase19_console_catalog.apex) |
| R20 ramp, bundle and mix | `MIGTEST Phase 19 R20` | Q-00637 to Q-00656 | [phase19_seed_r20.apex](../scripts/apex/phase19_seed_r20.apex) |
| Phase 20 bundle ramp | `MIGTEST Phase 20 ANNUAL-BUNDLE` | Q-00657 | [phase20_seed_ramped_bundle.apex](../scripts/apex/phase20_seed_ramped_bundle.apex) |
| P21 partial terms (held) | `MIGTEST Phase 21 P21` | Q-00658 to Q-00671 | [phase21_seed_partial_terms.apex](../scripts/apex/phase21_seed_partial_terms.apex) |

### R20 cohort detail

| Quote | Label | Content | CPQ subtotal (USD) | Row |
|---|---|---|---:|---|
| Q-00637 | RAMP2 | 2-year ramp, qty 2→3 | 500 | B1 |
| Q-00638 | RAMP3 | 3-year ramp, 1→2→3 | 600 | B1 |
| Q-00639 | RAMP3FLAT | 3-year ramp, 5/5/5 | 1,500 | B1 |
| Q-00640 | RAMP4 | 4-year ramp, 1→2→3→4 | 1,000 | B1 |
| Q-00641 | RAMPAPR | 2-year ramp from 1 Apr 2027, 2→4 | 600 | B1 |
| Q-00642 | RAMPDISC | 2-year ramp 2→3, 10% discount in year 2 | 470 | B3 |
| Q-00643 | GRPRAMP | 2-year ramp, one CPQ group per year | 500 | B5 |
| Q-00644 | BUNDLE1 | kit/controller/module 1/1/2, controller discount 10 | 600 | C1 |
| Q-00645 | BUNDLE3 | 3/3/6, discount 15 | 1,800 | C1 |
| Q-00646 | BUNDLENOATTR | 2/2/4, no attribute value | 1,200 | C1 |
| Q-00647 | BUNDLE2ROOT | two kits, 1/1/2 and 2/2/4 | 1,800 | C2 |
| Q-00648 | BUNDLE5 | 5/5/10, discount 20 | 3,000 | C1 |
| Q-00649 | BUNDLEKITDISC | 2/2/4, 10% discount on the kit | 1,100 | C4 |
| Q-00650 | BUNDLE4 | 4/4/8, discount 5 | 2,400 | C1 |
| Q-00651 | MIX-RAMP-FEE | 2-year ramp + one-time fee | 1,000 | B2 |
| Q-00652 | MIX-RAMP-SUB | 3-year ramp + 12-month subscription ×2 | 800 | B2 |
| Q-00653 | MIX-BUNDLE-FEE | bundle 1/1/2 + one-time fee | 1,100 | C3 |
| Q-00654 | MIX-BUNDLE-SUB | bundle 2/2/4 + 12-month subscription ×3 | 1,500 | C3 |
| Q-00655 | MIX-2RAMPS-FEE | two separate ramp series + fee | 1,500 | B4 |
| Q-00656 | MIX-RAMP-BUNDLE | separate ramp + separate bundle (negative test) | 1,100 | D2 (held, as expected) |
