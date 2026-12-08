# Phase 31 — Migrating MDQ / ramp contracts (design)

| | |
|---|---|
| Status | ✅ Done (2026-12-03). Annual MDQ, MDQ with other lines and several series migrate; ramped bundles blocked after gate G3 (D-143); results in §11 |
| Target | `cpq2rca` only, API v68.0, branch `contract-migration` |
| Decisions | D-140 … D-142 in the [decision log](../DECISIONS.md) |
| Builds on | Phases 26–30 pipeline ([26–28](Phase-26-28-Contract-Pipeline.md), [30](Phase-30-Amendment-Replay.md)); quote ramps from [Phase 19](Phase-19-Quote-Migration-Design.md) / [Phase 20](Phase-20-Ramped-Bundle-Design.md) |
| Replaces | Blanket block `MDQ_NOT_SUPPORTED` (backlog B30) |

## 1. Goal and scope
A CPQ contract whose subscriptions are **MDQ** (multi-dimensional quantity: one row per year, each with its own quantity and price) should migrate like any other contract:
- a new RCA contract;
- a backdated RCA order whose lines form an **RCA ramp schedule**;
- RCA-generated assets whose periods show the per-year quantities.

| Shape | Phase 31 | Reason code when blocked |
|---|---|---|
| Annual MDQ: one product, different quantity / price / discount per year | ✅ in scope | — |
| MDQ next to normal subscriptions and one-time products | ✅ | — |
| Several independent MDQ series on one contract | ✅ | — |
| Ramped bundle (Phase 20 shape: annual parent, MDQ child, flat sibling) | ✅ | — |
| Segments that aren't whole years (monthly, quarterly, custom, or a short first year) | ⛔ (D-142) | `MDQ_SEGMENT_NOT_SUPPORTED` |
| Gaps, overlaps, misnumbered segments, different products within one series | ⛔ | `MDQ_SEGMENT_NOT_SUPPORTED` |
| MDQ contract with committed amendments | ⛔ (D-141) | `MDQ_AMENDMENT_NOT_SUPPORTED` |
| Target RCA product can't ramp (`CanRamp = false`) | ⛔ | `RAMP_NOT_ENABLED` |
| Nested bundles with ramped children, or ramped bundles with attributes | ⛔ (as in Phase 20) | `MDQ_SEGMENT_NOT_SUPPORTED` |

## 2. What we know (read-only checks, 2026-12-03)
- **RCA ramps exist here only on quotes** (47 segmented quote lines from Phases 19/20). **No RCA order line has ever carried a ramp and no ramped asset exists**, so quote → order → asset for a ramp is unproven in this org. Gate G1 proves it first.
- **The RCA ramp fields on `OrderItem` are writable:** `SegmentIdentifier`, `SegmentType` (Yearly / Custom / FreeTrial / Prorated), `SegmentName`, `IsPrimarySegment`, `RampIdentifier` and `UnitPriceUplift`. `RampUpliftType` is not writable. `AssetStatePeriod` has `SegmentIdentifier`, `SegmentType`, `SegmentName`, `RampIdentifier` and `RampUpliftType`, all filled by the system.
- **RCA's ramp shape** (real RCA ramp quotes Q-00566 and Q-00643):

  | Field | Value |
  |---|---|
  | Lines | one per year |
  | `RampIdentifier` | shared by every line of one schedule, `RDI…` |
  | `SegmentIdentifier` | one per line, `SEG…` |
  | `SegmentType` | `Yearly` |
  | `SegmentName` | `Year n` |
  | `PricingTermCount` | 1 per segment |

  A ramped bundle is a **group ramp**: the parent and its children are repeated in each year, with relationships local to that year (Phase 20).
- **CPQ has no MDQ contract yet** (0 MDQ subscriptions), so fixtures are seeded (§6).
- **Catalog:** only `MIG19C-RCA-SUB` can ramp. The MDQ targets need `CanRamp = true` and a Yearly `ProductRampSegment`, as the Phase 19 catalog script did.

## 3. CPQ MDQ data model
| Level | Segment fields | Shape |
|---|---|---|
| Quote line | `SBQQ__SegmentIndex__c`, `SBQQ__SegmentKey__c`, `SBQQ__SegmentLabel__c`, `SBQQ__Dimension__c`, effective start / end | One row per segment; all rows of one MDQ line share `SBQQ__SegmentKey__c` (and the same `SBQQ__Number__c`) |
| Order line (`OrderItem`) | `SBQQ__SegmentIndex__c`, `SBQQ__SegmentKey__c`, `ServiceDate` / `EndDate`, `Quantity`, `UnitPrice`, `TotalPrice` | **One order line per segment** |
| Subscription | `SBQQ__SegmentIndex__c`, `SBQQ__SegmentKey__c`, `SBQQ__SegmentLabel__c`, `SBQQ__SegmentStartDate__c`, `SBQQ__SegmentEndDate__c`, `SBQQ__SegmentQuantity__c`, `SBQQ__SegmentUplift__c`, `SBQQ__DimensionType__c` | One subscription per segment |

**Series:** the order lines of the contract's original order with the same `SBQQ__SegmentKey__c`, ordered by `SBQQ__SegmentIndex__c`. One series = one RCA ramp schedule = one RCA asset. The CPQ order dates are the truth for each segment (D-119).

## 4. RCA target model
For every series, each CPQ segment line becomes one RCA order line:

| RCA `OrderItem` field | Value |
|---|---|
| `RampIdentifier` | `RDI` + the first 12 hex characters of SHA-1(CPQ contract Id + segment key): the same on every retry |
| `SegmentIdentifier` | `SEG` + the first 12 hex characters of SHA-1(CPQ order line Id) |
| `SegmentType` / `SegmentName` | `Yearly` / `Year n` (n = CPQ segment index) |
| `IsPrimarySegment` | `true` on Year 1, `false` otherwise |
| `ServiceDate` / `EndDate` | the CPQ segment line's dates |
| `Quantity`, `UnitPrice` | CPQ segment quantity and segment price (one year = one pricing term) |
| `PricingTermCount` | 1 |
| Product / selling model / price book entry | as today (`Legacy_CPQ_Product__c` → default selling model → price book entry) |
| `Legacy_CPQ_Order_Item__c` | the CPQ segment line Id (one-to-one, so the unique key still works) |

**Expected result after activation:** one asset per series, with one `AssetStatePeriod` per year carrying that year's quantity. For example, M01: 2025 = 10, 2026 = 15, 2027 = 20, with amounts 1000 / 1650 / 2400.

**Amounts:** every segment is a whole year, so RCA needs no proration. Every segment must equal CPQ **exactly**, as for initial sales (D-128); the D-135 tolerance doesn't apply.

**Ramped bundle** (Phase 20 shape):
- The parent and the flat sibling are repeated in every year.
- Their single CPQ whole-term amount is split per year in whole cents, with any remainder in the last year (D-105).
- Each year's child segments are related to that year's parent line (`OrderItemRelationship`, root = that year's parent).
- The bundle's total equals CPQ exactly.

**Fallback route (D-140):** used only if RCA refuses ramp fields on a direct order (gate G1).
1. Create a historical RCA ramp **quote** with the proven Phase 19/20 code: `create_line_ramp` / `save_ramp_context` for line ramps, and group ramp / clone for bundles.
2. Convert it with the standard `createOrderFromQuote` action.
3. Stamp the legacy keys on the new order and its lines.
4. Run Force pricing, the price check and activation as today.

The RCA quote stays as lineage.

## 5. Validation rules (before any write)
1. **Whole years:** every segment of a series is exactly 12 months, and the segments are contiguous (each starts the day after the previous one ends), numbered 1..n without gaps, and non-overlapping. Otherwise `MDQ_SEGMENT_NOT_SUPPORTED`.
2. **One product per series.** Otherwise `MDQ_SEGMENT_NOT_SUPPORTED`.
3. **The target product can ramp** (`CanRamp = true`). Otherwise `RAMP_NOT_ENABLED`.
4. **The contract has no committed amendments.** Otherwise `MDQ_AMENDMENT_NOT_SUPPORTED`.
5. **Ramped bundle checks:** a flat parent with direct options only (no nesting, no attributes), and the parent's term equal to the series' combined term.
6. **Everything else is unchanged** from Phases 26–30: discovery rules, shared order, bill-to, product mapping and so on.

## 6. Fixtures
Same approach as Phase 23: real CPQ quotes on account `MIGTEST Phase 23`, priced by the CPQ calculator, then ordered (redated, D-119), activated and contracted. CPQ creates one subscription per segment.

| Fixture | Shape | Expected |
|---|---|---|
| M01 | 3-year MDQ 2025–2027: 10 @ 100, 15 @ 110, 20 @ 120 | READY: 1 asset, periods 10 / 15 / 20, amounts 1000 / 1650 / 2400 |
| M02 | 3-year MDQ, 10 @ 100 each year, 10 % discount in year 2 | READY: 1000 / 900 / 1000 |
| M03 | 2-year MDQ plus a flat annual subscription and a one-time product | READY: 3 assets |
| M04 | Two MDQ series (two segment keys) | READY: 2 ramped assets |
| M05 | Ramped bundle (`MIG20-CPQ-PARENT` with a 2-year `MIG20-CPQ-MDQ` child and a flat `MIG20-CPQ-SIBLING`) | READY: bundle hierarchy per year, total = CPQ |
| M06 | MDQ with a 6-month first segment | Blocked `MDQ_SEGMENT_NOT_SUPPORTED`, no writes |
| M07 | MDQ, then a CPQ amendment | Blocked `MDQ_AMENDMENT_NOT_SUPPORTED`, no writes |

**Catalog prep:**
- the MDQ target products get `CanRamp = true` and a Yearly `ProductRampSegment`;
- the CPQ MDQ products have a Year `SBQQ__Dimension__c` (as `MIG20-CPQ-MDQ` already does).

## 7. Gates (Phase 31a)
| Gate | Test | Decides |
|---|---|---|
| **G1** Direct ramp order | M01: contract, then a Draft order with 3 segment lines (own `RDI` / `SEG` identifiers); Force pricing; amounts = CPQ; activate | Route (D-140). GO = 1 asset, periods 10 / 15 / 20, amounts equal |
| **G2** Fallback | Only if G1 fails: RCA ramp quote → `createOrderFromQuote` → activate | If G1 and G2 both fail: MDQ stays blocked, and we stop and report |
| **G3** Ramped bundle | M05 on the route that passed | Ramped bundle GO / NO-GO; a NO-GO keeps it blocked with a reason |

## 8. Changes to the pipeline (Phase 31b)
| File | Change |
|---|---|
| `app/contracts/discover.py` | Order-line fields `SBQQ__SegmentIndex__c`, `SBQQ__SegmentKey__c`; subscription segment fields |
| `app/contracts/validate.py` | Replace `MDQ_NOT_SUPPORTED` with the §5 rules |
| `app/contracts/plan.py` | Group segment lines into series; ramp fields per line (deterministic ids); ramped-bundle yearly parent and sibling lines with D-105 allocation; per-year relationships |
| `app/contracts/load.py` | Same write path. Asset correlation becomes **one asset per series** (all segment lines map to the same asset); the price check stays exact per line |
| `app/contracts/reconcile.py` | Expected timeline per series = its segments (start, end, quantity) |
| `app/contracts/ramp_quote.py` (fallback only) | RCA ramp quote via `app/sf/rca.py`, then `createOrderFromQuote`, then the legacy keys |
| `app/contracts/codes.py` | `MDQ_SEGMENT_NOT_SUPPORTED`, `MDQ_AMENDMENT_NOT_SUPPORTED`, `RAMP_NOT_ENABLED` |
| Fixtures | `scripts/apex/phase31_catalog.apex`, `scripts/apex/phase31_seed_mdq.apex`, run through `scripts/phase23/seed_contracts.py` |
| Tests | `tests/test_contract_mdq.py`: series grouping, ramp fields and identifiers, whole-year and contiguity rules, amendment block, bundle allocation, timeline |

## 9. Verification
1. **Offline:** pytest, with the new MDQ tests and the existing 87.
2. **Read-only dry run** (`scripts/phase26/dry_run.py`): M01–M05 READY with the expected series and ramp lines; M06 and M07 blocked with their codes.
3. **Live batch from the Contracts tab:** M01–M05 migrate. Per series, the RCA asset has one period per year whose quantity and amount equal CPQ; the ramped bundle hierarchy exists in every year. A re-run creates nothing.
4. **Regression:** Apex 35/35; the first-release and Phase 30 contracts are unaffected.

## 10. Effort and stop points
| Step | Effort | Stop point |
|---|---|---|
| This design | done | **Your review** |
| Catalog prep and fixtures M01–M07 | 45–60 min (CPQ calculator) | — |
| Gates G1 (G2), G3 | 1–2 h | **Stop and report if G1 and G2 both fail** |
| Build, tests, dry run | 3–4 h | — |
| Live batch, doc results, commit | about 1 h | — |


## 11. Results (2026-12-03)

**Gates**

| Gate | Result |
|---|---|
| G1 Direct ramp order (M01) | **GO.** The order had 3 lines with one `RampIdentifier`; Force pricing kept 1000 / 1650 / 2400; activation and assetization gave **one asset** with periods *Year 1/2/3* = 10 / 15 / 20 |
| G2 Fallback | Not needed for annual MDQ |
| G3 Ramped bundle (M05) | **NO-GO on the direct route.** Activation fails with "You can't ramp products that aren't rampable" on the bundle parent: a bundle can't have `CanRamp`, because RCA only allows ramp segments on simple products. Ramped bundles are blocked with `RAMPED_BUNDLE_NOT_SUPPORTED` before any write (your decision, D-143). The D-140 quote fallback (Phase 20 group ramp, then `createOrderFromQuote`) is backlog B33; `plan.py` keeps the per-year shape, and it is unit-tested |

**Live batches** (`a1MdN000007x15hUAA`, `a1MdN000007x1s5UAA`, retry `a1MdN000007x2MjUAI`; every RCA amount equals CPQ and every timeline check passed)

| CPQ | Fixture | RCA | Result |
|---|---|---|---|
| #00000157 | M01 3-year 10 @ 100, 15 @ 110, 20 @ 120 | #00000158 | 1 asset: 10 / 15 / 20; 1000 / 1650 / 2400 |
| #00000159 | M02 3-year 10 each, 10 % off in year 2 | #00000164 | 1 asset: 10 / 10 / 10; 1000 / 900 / 1000 |
| #00000160 | M03 2-year MDQ + 2-year subscription + one-time | #00000165 | 3 assets: MDQ 5 → 8; subscription 3 (100 / year × 2); one-time 1 |
| #00000161 | M04 two series | #00000166 | 2 ramped assets: 4 → 6 and 7 → 9 |
| #00000156 | M05 ramped bundle | — | Blocked `RAMPED_BUNDLE_NOT_SUPPORTED`. One leftover from the G3 attempt: an activated RCA contract and a Draft order, kept for B33 |
| #00000162 | M07 MDQ + amendment | — | Blocked `MDQ_AMENDMENT_NOT_SUPPORTED`, no writes |
| — | M06 partial last segment | — | **Not produced.** CPQ refuses to change a segmented order line's end date, and moving the order start made CPQ recompute full years. The quote is set aside as `VOID …`. The rule is covered offline (`test_segment_rules_d142_and_amendment_block_d141`) |

**Built**
- `discover.py`: order-line segment fields.
- `validate.py`: `mdq_series`, the §5 rules, and the ramped-bundle block.
- `plan.py`: ramp fields with deterministic `RDI` / `SEG` ids, `CanRamp` check, and the per-year bundle shape for B33.
- `load.py`: ramp copies found again by `ramp:<RampIdentifier>:<SegmentName>`.
- `reconcile.py`: one timeline per series, and adjacent equal-quantity periods merged.
- `codes.py`: new reason codes.
- Tests: `tests/test_contract_mdq.py` (93 offline tests pass).
- Scripts: `scripts/apex/phase31_catalog.apex`, `phase31_seed_mdq.apex`, `phase31_changes.apex`, `scripts/phase31/watch_batch.py`. The seeding loop and dry run now cover every `MIGTEST P23 …` fixture.
