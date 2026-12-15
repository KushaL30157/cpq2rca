# Phase 42: real ramps in the demo data, ramp amendments, ramped bundles and editable bundle components

Status: **built and run in cpq2rca on 15 December 2026.** Not committed yet. The pytest suite passes (256 tests).
Decisions: D-184 to D-189. One item is open (section 7: ramping the whole bundle, as order 00000389 does).

Phase 42 is a demo-preparation phase. It started from what showed up while presenting the showcase cases:

1. The ramp quotes TQ-14 and TQ-15 did not show as ramps in the CPQ Quote Line Editor.
2. Ramp contracts needed a test case with an amendment (new TC-11), and the migration blocked it (D-141).
3. The ramped bundle TC-10 was blocked (D-143).
4. On a migrated RCA quote, the quantity of a bundle component could not be edited.

## 1. The ramp quotes are real CPQ MDQ ramps (D-187)

**Problem.** TQ-14 (Q-00889), TQ-15 (Q-00890), TQ-16 (Q-00891) and TQ-23 (Q-00898) faked the ramp.
`seed_quotes.apex` wrote a segment key, index and label onto plain `MIG19C-SUB` lines with no price dimension, so
the Quote Line Editor showed them as separate rows. A CPQ MDQ needs `SBQQ__Dimension__c` pointing at a Year dimension.

**Fix, in place (no re-seed).** `scripts/showcase/fix_ramp_mdq.apex` (one-off, already run) moved those lines to
`MIG20-CPQ-MDQ`: product, price book entry, list price, and the "MIG20 Annual" Year dimension. Quantities, dates,
segments and discounts were kept. It also set the quote term to 24 months.
`MIG19C-SUB` was not given a dimension, because TQ-06, the contracts and the amendment scripts use it as a flat
subscription.

**Seed script.** In `seed_quotes.apex`, the `RAMP` token now uses `MIG20-CPQ-MDQ` with the dimension and a 24-month
term. `GRAMP` (TQ-17, one CPQ group per year) did not change.

**Ramp contracts.** TC-08 (Q-00885) and TC-10 (Q-00887) already had the dimension.

**Result.** The totals did not change (TQ-14 1,000.00, TQ-15 470.00, TQ-16 1,500.00, TQ-23 1,100.00). Quote batch
`a1MdN0000088d9oUAA`: TQ-14/15/16 ✅ with matching totals; TQ-23 fails as expected.
TQ-17 and TQ-31 to TQ-34 failed in that batch with a network error (`RemoteProtocolError`) and were not retried.

## 2. Ramp contract + amendment: TC-11 (D-184, narrows D-141)

**New case TC-11.** `MIG20-CPQ-MDQ` with the Year dimension, 10 / 15, 24 months from 2026-01-01. A CPQ amendment
from 2026-07-01 adds +2 to both years (12 / 17). It is in `seed.apex`, `changes.apex` and `docs/TEST-CASES.md`.

**CPQ limits found while seeding:**
- An MDQ amendment needs the CPQ setting *Default Order Start Date = Quote Start Date* (changed by you in Setup, D-189).
- CPQ won't activate an order with "partially segmented order items". An amendment must change every segment of the
  series. So TC-11 is +2 on both years, not on Year 1 only.

**Spike** (`scripts/phase42/spike_ramp_amend.py`, account "MIGTEST Phase 23"): an RCA ramp 10 / 15, then one
`Amend` line per segment carrying that segment's ramp fields. Priced 100.00 + 200.00; the asset became 10 / 12 / 17. GO.

**Migration change:**
- `app/contracts/validate.py` lets amendment MDQ lines through when they revise an existing segment
  (`SBQQ__RevisedOrderProduct__c`) with *Quantity Increase* or *Quantity Decrease*. Still blocked with
  `MDQ_AMENDMENT_NOT_SUPPORTED`:
  - an amendment that adds a new MDQ series;
  - an amendment that cancels a segment;
  - any other contract action.
- `app/contracts/plan.py`: each amendment line takes its segment's `RampIdentifier`, `SegmentIdentifier`,
  `SegmentType`, `SegmentName` and `IsPrimarySegment` from the initial plan (`RAMP_SEGMENT_FIELDS`).
- `app/contracts/reconcile.py`: the expected asset timeline is built per segment, then the segments are joined in order.

**Result.** Batch `a1MdN0000088hO9UAI` ✅, 2,800.00 = CPQ:
- CPQ contract 00000264, migrated in place.
- RCA order 00000382 (ramp, 2,500.00) and change order 00000383 (300.00).
- The asset runs 10 (Jan to Jun 2026), then 12, then 17 (2027).

**Not tested in the org:** a ramp quantity decrease.

## 3. Ramped bundle: TC-10 migrates flattened (D-185, replaces the D-143 block)

**Spike results** (`scripts/phase42/spike_ramped_bundle.py`):

| Variant | Shape | Result |
|---|---|---|
| `run` | Bundle kept, ramp fields on the MDQ child only | **NO-GO**: "The selected bundle line item isn't valid for a ramp deal" |
| `stepped` | Bundle kept, no ramp: Year 1 quantity, then a change order for Year 2 | GO, not chosen |
| `flat` | No bundle links: parent and sibling are plain 24-month lines, the MDQ child a real ramp | GO, **chosen by you** |
| `whole` | The whole bundle ramps, one bundle per year (the shape of order 00000389) | **NO-GO** so far, see section 7 |

**Migration change.** `_apply_ramps` in `plan.py` applies the ramp fields, then flattens a ramped bundle:
- the children lose their parent;
- the parent and the children are marked `flattenedFrom` in the mapping snapshot;
- each line keeps its CPQ amount.

**Still blocked:**
- a ramped bundle whose contract has activated CPQ amendments (`RAMPED_BUNDLE_NOT_SUPPORTED`);
- nested or segmented parents;
- a parent term that differs from the series;
- one-time components.

**Result.** Batch `a1MdN0000088jBRUAY` ✅, 720.00 = CPQ. CPQ contract 00000250 was migrated in place to RCA order
00000388. The MDQ asset runs 2 → 3; the parent and the sibling are standalone assets. The contract and opportunity
were relabelled "TC-10 Ramped bundle (flattened)".

## 4. Bundle components are editable on migrated quotes (D-186)

**Problem.** On RCA quote 00001951 (Q-00895, TQ-20), RCA said "The Quantity of the line item containing product
MIG20-RCA-MDQ can't be edited". RCA allows a component quantity edit only when two things are true:
- the parent bundle is configurable (*Configure During Sale = Allowed*);
- the component is Proportional and `IsQuantityEditable`.

MIG20-RCA-PARENT was a static bundle with Constant components.

**RCA rules found while converting:**
- A static bundle converts to configurable only once its components are in a `ProductComponentGroup`.
- A nested bundle converts only after its parent.
- A Constant component can't be quantity-editable.

**Org changes (all four migration bundles):**

| RCA bundle | Group | Configure During Sale | Components |
|---|---|---|---|
| MIG20-RCA-PARENT | `0y7dN000000FANFQA4` | Allowed | MDQ + SIBLING: Proportional, editable (were Constant) |
| MIG23-RCA-SUITE | `0y7dN000000FALdQAO` | Allowed | LIC + DEV: Proportional, editable |
| MIG19C-RCA-KIT | `0y7dN000000FALeQAO` | Allowed | CONTROLLER: Proportional, fixed (as in CPQ) |
| MIG19C-RCA-CONTROLLER | `0y7dN000000FALfQAO` | Allowed | MODULE: Proportional, fixed (as in CPQ) |

- **CPQ:** the 2 MIG20 options changed from *Related Product* to *Component*, as did the 7 quote lines on Q-00874
  (TQ-09), Q-00887 (TC-10) and Q-00895 (TQ-20). The quote migration maps CPQ option types to RCA scaling as
  Component = Proportional, Accessory / Related Product = Constant.
- **RCA quote 00001951:** its 4 quote line relationships changed from Constant to Proportional.

**Code change:**
- `app/migration/extract.py` reads `IsQuantityEditable`.
- `app/migration/validate.py` checks parent quantity × component quantity only for a *fixed* Proportional
  component. An editable one keeps its CPQ quantity.
- New tests in `tests/test_phase20.py`.

**Seed scripts updated:**
- `phase20_seed_ramped_bundle.apex`, `phase23_catalog.apex` and `phase19_console_catalog.apex`: group, Allowed, then
  editable, in the order RCA needs.
- *Component* option type: `phase31_seed_mdq.apex`, showcase `seed.apex` and `seed_quotes.apex`.
- The phase19 and phase23 catalog scripts were not re-run; the org already has these settings.

**Not checked:**
- The quantity edit on 00001951 in the UI.
- Re-migrating TQ-09 and TQ-20 against the Proportional catalog.

## 5. The showcase loop never touches migrated RCA orders (D-188)

**Bug.** Since Phase 39, RCA orders point at the CPQ quote. The showcase scripts picked them up as if they were CPQ
orders:
- `advance.apex` set `SBQQ__Contracted__c` on 19 migrated RCA orders;
- it re-activated RCA order 00000357 (TC-01), which your admin had set to Draft on 2026-12-11.

**Fix:**
- `advance.apex` (drafts and to-contract) and `changes.apex` now select only `Legacy_CPQ_Order__c = null`.
- `run_cases.py` starts contracts only where `RCA_Managed__c = false`.

The flag was reverted on the 19 orders with triggers off. CPQ created no contracts, subscriptions or assets from them.

**Open:** whether 00000357 stays Activated or goes back to Draft.

## 6. Files

**Migration service:**
- `app/contracts/validate.py`, `plan.py`, `reconcile.py`, `codes.py`
- `app/migration/extract.py`, `validate.py`
- tests `test_contract_mdq.py` (TC-11, M05 flatten and the blocked cases) and `test_phase20.py`

**Scripts:**
- `scripts/showcase/fix_ramp_mdq.apex` (new, one-off)
- showcase `seed.apex`, `seed_quotes.apex`, `changes.apex`, `advance.apex`, `run_cases.py`
- `scripts/apex/phase19_console_catalog.apex`, `phase20_seed_ramped_bundle.apex`, `phase23_catalog.apex`,
  `phase31_seed_mdq.apex`
- `scripts/phase42/spike_ramp_amend.py`, `spike_ramped_bundle.py` (state in `scripts/phase42/out/`)

**Docs:** `DECISIONS.md` (D-184 to D-189), `TEST-CASES.md` (TC-10, TC-11, TQ-14/15/16/23), `Project-Summary.md` (B33).

## 7. Open items

1. **Ramp the whole bundle, like order 00000389.** You built 00000389 from RCA quote 00001951 after the bundle
   became configurable:
   - one bundle per year;
   - ramp fields on every line, with one series per product;
   - Proportional links;
   - 720.00.

   Spike `whole` copies that shape and prices it (720.00), but activation fails on the parent's Year 2 line:
   "You can't ramp products that aren't rampable". MIG20-RCA-MDQ and MIG20-RCA-SIBLING have a yearly
   `ProductRampSegment`; MIG20-RCA-PARENT has none. 00000389 itself (Draft) has not been activated.

   **Next step, if you want it:** add a yearly ramp segment to MIG20-RCA-PARENT, re-run the spike, and if it
   activates, change TC-10 from flattened to this shape. Parked by you on 2026-12-15.
2. RCA order 00000357 (TC-01): Activated or Draft (section 5).
3. Retry TQ-17 and TQ-31 to TQ-34 (section 1).
4. Ramp quantity decrease not tested in the org (section 2).
5. Test records left on "MIGTEST Phase 23" from the spikes, including Draft orders from `run` and `whole`.
