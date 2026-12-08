# Phase 30 — Amendment, cancellation and net-new replay

| | |
|---|---|
| Status | ✅ Done (2026-12-03). Live batches `a1MdN000007wz5VUAQ` + retry `a1MdN000007wyPbUAI`: 7 of 7 amended contracts migrated, and every RCA asset timeline equals CPQ |
| Decisions | D-135 … D-139 in the [decision log](../DECISIONS.md) |
| Tests | 87 offline (`tests/test_contract_amendments.py` + existing), Apex 35/35 |

## 1. What it does
A CPQ contract with committed amendments now migrates in two parts:
- **the initial sale**, as in the first release;
- **every amendment order, replayed in date order** as its own backdated RCA change order on the same new RCA contract.

Each change order is priced, activated and assetized before the next one starts. At the end the job **reconciles**: every RCA asset's quantity timeline (`AssetStatePeriod`) must equal the CPQ timeline. Only then is the job Succeeded and the source contract marked.

| CPQ amendment line | RCA change-order line | OrderAction |
|---|---|---|
| `Quantity Increase` / `Decrease` (revises line X) | Quantity = delta; StartQuantity = quantity before; price per term of the entitlement; dates from CPQ | `Amend`, `SourceAssetId` = X's migrated asset |
| `Cancel` | Quantity = −current; from the cancellation date | `Cancel`, `SourceAssetId` |
| `New` | Like an initial-sale line, from the amendment date; recurring price per term = CPQ price ÷ (months ÷ term) | `Add` (new asset) |
| New component of an existing bundle | `Add` line plus the parent as a `No Change` line (quantity 0) and an `OrderItemRelationship` parent → child | `No Change` + `Add` |

**Lineage:**
- **Revision chain:** `SBQQ__RevisedOrderProduct__c` is followed inside the contract only (R11) to the entitlement's root line.
- **Bundle parents of new components:** these aren't on the amendment order, because CPQ only orders changed lines. They are found through the quote line: RequiredBy → the subscription or asset it upgrades → its order product.

**Blockers before any write:**
- `UNSUPPORTED_CONTRACT_ACTION` (swap, upgrade, unknown action)
- `AMENDMENT_ON_ONE_TIME` (quantity change of a one-time asset)
- `LINEAGE_CONFLICT`
- `UNMAPPED_*`
- `PARTIAL_TERM_NOT_SUPPORTED` (a new line that isn't a whole number of months)
- `MISSING_BILL_TO_CONTACT`

**Uncommitted amendments** (Draft orders or unordered quotes) are ignored and listed in `Mapping_Snapshot__c`.

## 2. Gates (Phase 30a, live in cpq2rca)

| Gate | Result |
|---|---|
| G1 Backdated `Amend` activation | **GO.** Asset split 10 (Jan–Jun) / 15 (Jul–Dec), `Change` action |
| G2 Keep the exact CPQ amount | **NO.** Writing CPQ's 250.00 after pricing is accepted, but activation then fails ("prices aren't currently up to date"). So the D-135 **tolerance** rule applies |
| G3 `Cancel` | **GO.** Asset ends the day before (30 Sep); the action's source is an `OrderItemDetail` of the line, and the loader correlates through it |
| G4 Same-day amendment | **GO.** RCA merges it into the first period (no folding needed, D-137) |
| G5 Net-new on an amendment | **GO.** New assets from the amendment date, linked to the contract; a one-time product has no end date |
| G6 Bundle amendment | **GO for a new component** (K13): it is placed under the existing suite in the RCA asset hierarchy. A bundle **child quantity change could not be produced through CPQ** in this org: CPQ resets the option quantity on the amendment quote, so CPQ refuses to order it. The code path (`Amend` + parent `No Change` + relationship) is built and unit-tested but has not run live |

## 3. Live results (2026-12-03)

| CPQ | Fixture | RCA | Orders | RCA timeline (= CPQ) | Variance RCA − CPQ |
|---|---|---|---|---|---|
| #00000131 | K07 +5 from 1 Jul | #00000149 | 2 | 10 → 15 | +2.05 |
| #00000125 | K08 −3 from 1 Jul | #00000151 | 2 | 10 → 7 | −1.23 |
| #00000132 | K09 net-new subscription + one-time from 1 Jul | #00000152 | 2 | 5; new 2 from 1 Jul; one-time 1 | +0.82 |
| #00000133 | K10 cancel from 1 Sep | #00000153 | 2 | 5 until 31 Aug | −0.47 |
| #00000148 | K14 +5 from 1 Apr, cancel from 1 Oct | #00000154 | 3 | 10 → 15 → ended 30 Sep | −1.37 |
| #00000147 | K13 new device under the bundle from 1 Jul | #00000155 | 2 | suite 1, licence 5, devices 1 + 1 (new one under the suite) | 0.00 |
| #00000100 | Same-day +4 (real contract) | #00000150 | 2 | 5 from 1 Dec | 0.00 (retry with the default bill-to, D-138) |

All variances are RCA's day-based proration against CPQ's month-based proration, within the 1 % tolerance. The variance is shown on the job (`Amount_Variance__c`, and an *Amount Variance* column in the Contracts tab), with per-line detail in `Mapping_Snapshot__c.amountVariances`.

## 4. Configuration (`migration-service/.env`)
- `CONTRACT_AMOUNT_TOLERANCE_PCT` (default 1.0): the per-line tolerance between RCA and CPQ amounts (D-135).
- `CONTRACT_DEFAULT_BILL_TO_CONTACT_ID`: the bill-to contact used when neither the CPQ order nor its quote has one (D-138). In the dev org it is the Phase 23 test contact; set the real one before using another org.

## 5. Files
- **Service:** `app/contracts/lineage.py` (new), `reconcile.py` (new), and changes to `plan.py` (`build_amendment_plans`, `per_term_price`, bill-to), `load.py` (`load_amendment`, tolerance, `OrderItemDetail` correlation, marker last), `validate.py` (no `HAS_AMENDMENTS`; shared-order check on amendment orders), `discover.py` (quote-line parent path), `workers/contract_tasks.py`, `core/config.py`.
- **Salesforce:** `Migration_Job__c.Amount_Variance__c` and its permissions; the Contracts tab gains *Orders* and *Amount Variance* columns.
- **Fixtures and gates:**
  - `scripts/apex/phase30_changes.apex` (K13 / K14 amendments) and `phase23_seed_quotes.apex` (K13, K14);
  - `scripts/phase23/seed_contracts.py --changes`;
  - `scripts/phase30/gate_change_order.py`, `gate_activate.py`;
  - `scripts/phase26/dry_run.py`, which now shows the amendment plans and expected timelines.

## 6. Later change (Phase 33)
The ±1 % tolerance above is replaced: with `CONTRACT_PIN_CPQ_TOTAL=true` every replayed amendment line equals the CPQ net total (±0.01). See [Phase-33-34-CPQ-Totals-And-Amendment-Quotes.md](Phase-33-34-CPQ-Totals-And-Amendment-Quotes.md) (D-144, D-148).
