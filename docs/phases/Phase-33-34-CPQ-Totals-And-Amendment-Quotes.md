# Phase 33 / 34: migrated amendments keep the CPQ net total, and CPQ amendment quotes migrate

Decisions: D-144 … D-148 in [DECISIONS.md](../DECISIONS.md). Test cases to show it working: [TEST-CASES.md](../TEST-CASES.md).

## 1. Why it was needed

CPQ and RCA prorate a partial term differently:

| | Proration | Example: +5 units from 2026-07-01 to 2026-12-31 at 100 / unit / year |
|---|---|---|
| CPQ | whole **months** (6 / 12) | 5 × 100 × 6/12 = **250.00** |
| RCA | **days** (184 / 365) | 5 × 100 × 184/365 = **252.05** |

So a CPQ amendment replayed in RCA (Phase 30) gave a different amount on every line, order and asset. Phase 30
accepted up to ±1 % and blocked anything bigger. That blocked short amendments: one month in February is
28 / 365 against 1 / 12, a −7.9 % difference.

**Goal (your decision, 2026-12-07).** Every migrated amendment line, and so every order and asset, equals the CPQ
net total. Quantities and dates stay exactly as in CPQ. A ±0.01 rounding gap is accepted.

**Constraint.** Nothing that already worked may change: native RCA quotes and orders, already migrated quotes and
contracts, quote reprice, and contract initial sales and MDQ.

## 2. Why the price is set inside the pricing procedure

Writing a unit price on the order line is not enough:

- RCA keeps a written `UnitPrice` on `Add` lines.
- On `Amend` lines, RCA replaces it every time the order is priced.
- On decrease and `Cancel` lines, RCA blanks the unit price and calculates the credit itself.
- An order can only be activated when its prices are "up to date", which means they came out of the pricing
  procedure.

So the CPQ value is stored on the line, and **one extra step in RCA's pricing procedure** uses it. Lines that don't
carry the value never enter that step.

## 3. New fields

| Object | Field | Type | Written by | Holds (from CPQ) | Read by |
|---|---|---|---|---|---|
| `OrderItem` | `CPQ_Net_Total__c` | Currency (16,2) | contract migration (amendment lines) | CPQ amendment order line `TotalPrice` | kept for the record and audit (V2 read it; V3 doesn't) |
| `OrderItem` | `CPQ_Net_Total_Per_Unit__c` | Number (18,10) | contract migration (amendment lines) | CPQ `TotalPrice` ÷ the line's quantity change | pricing procedure V3 |
| `QuoteLineItem` | `CPQ_Net_Total__c` | Currency (16,2) | amendment quote migration | CPQ quote line `SBQQ__NetTotal__c` | kept for the record and audit |
| `QuoteLineItem` | `CPQ_Net_Total_Per_Unit__c` | Number (18,10) | amendment quote migration | CPQ `SBQQ__NetTotal__c` ÷ `SBQQ__EffectiveQuantity__c` | pricing procedure V3 |
| `SBQQ__Quote__c` | `Migration_Test_Case__c` | Text (80) | showcase seed scripts | the test-case label (e.g. `TQ-01 Annual subscription`) | Quotes tab, *Test cases only* |
| `Contract` | `Migration_Test_Case__c` | Text (80) | showcase seed scripts | the test-case label (e.g. `TC-02 Increase mid-term`) | Contracts tab, *Test cases only* |

Field-level access:

- `Contract_Migration_Integration` writes the `OrderItem` fields.
- `Migration_Integration` writes the `QuoteLineItem` fields.
- `Migration_Admin` has all of them.
- `Migration_Console_User` reads the two `Migration_Test_Case__c` fields.

The per-unit value is stored with 10 decimals so that `per-unit × quantity` gives the CPQ total back to the cent.
It is only written when the quantity change is not zero.

**Where the values are written.** Only these lines get them:

- contract amendment lines: `Amend`, `Cancel`, decrease, and net-new `Add`;
- amendment quote lines.

These lines never get them: initial-sale orders, MDQ orders, quotes of type `Quote`, and native RCA records. Those
already matched CPQ and stay exactly as before.

## 4. Context definition `RLM_SalesTransactionContext`

The pricing procedure can only read a field that the context definition maps. Two attributes were added on the node
`SalesTransactionItem`, each mapped in **both** mappings:

| Context attribute | Tag used in the procedure | Data type | `OrderEntitiesMapping` (OrderItem) | `QuoteEntitiesMapping` (QuoteLineItem) |
|---|---|---|---|---|
| `CPQ_Net_Total__c` | `CPQNetTotal__c` | Currency | `OrderItem.CPQ_Net_Total__c` | `QuoteLineItem.CPQ_Net_Total__c` |
| `CPQ_Net_Total_Per_Unit__c` | `CPQNetTotalPerUnit__c` | Number | `OrderItem.CPQ_Net_Total_Per_Unit__c` | `QuoteLineItem.CPQ_Net_Total_Per_Unit__c` |

**Rules learned (D-145):**

- **Make context changes in Setup** (*Context Definitions*), not through the Metadata API. The same change deployed
  through the Metadata API broke every pricing call in the org.
- **Map an attribute in both the Order and the Quote mapping.** With the order mapping only, every *quote* pricing
  call failed ("couldn't fetch the data for RLM_SalesTransactionContext").
- The procedure must be deployed *after* the attribute exists. A deploy that reads an unmapped tag is refused
  ("We couldn't find the resource CPQNetTotalPerUnit__c").

## 5. Pricing procedure `RLM_DefaultPricingProcedure`

| Version | Status | What it is |
|---|---|---|
| V1 | inactive (rollback) | the original procedure |
| V2 | inactive (rollback) | V1 plus a per-**line** pin: `CPQNetTotal__c` → `TotalLineAmount` and `ItemNetTotalPrice` |
| **V3** | **active** | V1 plus a per-**unit** pin (below). It does not read `CPQNetTotal__c` |

**The V3 change.** There is one new list group, *Apply migrated CPQ net total per unit*
(`ApplymigratedCPQnettotalperunit`). It sits at top-level sequence 29, right before
*Assign TotalLineAmount to ItemSubtotal and ItemNetTotalPrice to ItemTotalPrice*. The later steps move down by one.

| # | Step | Type | Does |
|---|---|---|---|
| 1 | filter | Advanced list filter | keeps only the lines where `CPQNetTotalPerUnit__c` **is not null** |
| 2 | *Calculate item net total price from the migrated CPQ net total per unit* | Formula | `ItemNetTotalPrice = CPQNetTotalPerUnit__c * LineItemQuantity` |
| 3 | *Assign item net total price to TotalLineAmount for migrated lines* | Assignment | `TotalLineAmount = ItemNetTotalPrice` |

Every step after it (subtotal, total price, rollups) then carries the CPQ amount through the order or quote totals.

**Why per unit and not per line (D-148).** Take an asset that has changed more than once, for example K19:
10 → 15 in April, then cancelled in October. RCA prices that decrease or cancel as **one part per earlier asset
state** (an `OrderItemDetail` for the original 10 and one for the added 5).

- V2 gave the whole CPQ total to each part: −375 + −375 = −750, against −375 in CPQ.
- V3 gives each part its own quantity × the CPQ per-unit value: −10 × 25 + −5 × 25 = −250 + −125 = **−375**.

**How the procedure was changed.**

- `scripts/phase33/build_pricing_metadata.py v3` takes the retrieved procedure (`scripts/phase33/backup-v2/`) and
  writes `rca-pricing-v3/`. In that output the new version is **inactive** and the active version is unchanged. A
  deploy that touches the active version fails ("LatestVersionSnapshotId not found").
- After the deploy, `scripts/phase33/switch_version.py v3` activates V3 and deactivates every other version.
- **Roll back:** `switch_version.py v2` or `switch_version.py v1`. `switch_version.py status` shows which version
  is active.
- Original copies: `scripts/phase33/backup/` (V1) and `scripts/phase33/backup-v2/` (V1 + V2).

**Proof that nothing else changed.** `scripts/phase33/regression.py` captures the totals of a sample of migrated
quotes and orders, reprices them, and compares. The result:

- V1 → V2: 0 differences over 111 records.
- V2 → V3: 0 differences over 111 records.

## 6. Contract amendments (Phase 33)

The contract migration replays every CPQ amendment as an RCA change order (Phase 30). It now also does this, when
the service switch `CONTRACT_PIN_CPQ_TOTAL=true` is on:

1. Every `Amend`, `Cancel`, decrease and net-new `Add` line gets the pin values (`plan.py`, `pin_fields`):
   - `CPQ_Net_Total__c` = the CPQ amendment order line `TotalPrice`;
   - `CPQ_Net_Total_Per_Unit__c` = that total ÷ the quantity change.
2. Before pricing, a resumed Draft order is checked for stale pin values, and any stale value is corrected
   (`load.py`, `_ensure_pinned_totals`).
3. After pricing, each line must equal CPQ to within ±0.01. If a line doesn't, the job fails with `PRICE_MISMATCH`
   and the order stays Draft. This exact check replaces the ±1 % tolerance.
4. Partial-term `Add` lines (mid-month dates) are no longer blocked, because the total is pinned.

With the switch off, the behaviour is exactly Phase 30: no pin values and a ±1 % tolerance.

**Result on the job.** `Amount_Variance__c` = 0 for every migrated amendment. Before this change it was up to 1 %.

## 7. CPQ amendment quotes become native RCA amendment quotes (Phase 34)

**Before.** The Quotes tab only listed quotes of type `Quote`. A CPQ amendment quote (a Draft quote that changes a
contract) could not be migrated.

**Now (switch `QUOTE_AMENDMENT_ENABLED=true`).** The Quotes tab also lists **unordered** amendment quotes, with a
*Type* column. *Migrate Selected* sends them to a separate path, `app/migration/amendment_quote.py`. That path builds
a **native RCA amendment quote of the migrated contract**, the same quote RCA would create with *Amend* on the
contract:

| RCA record | Field | From CPQ |
|---|---|---|
| `Quote` | `ContractId` | the RCA contract migrated from `SBQQ__MasterContract__c` |
| `Quote` | `Legacy_Quote__c`, `IsMigrated__c` | the CPQ quote, `true` |
| `QuoteAction` | `Type` = `Amend` (or `Cancel` when the new quantity is 0), `SourceAssetId` | one per changed CPQ subscription line; the asset is found by lineage (below) |
| `QuoteAction` | `Type` = `Add` | one for the new products |
| `QuoteLineItem` | `Quantity` | the change, `SBQQ__EffectiveQuantity__c` (+5, −3, …) |
| `QuoteLineItem` | `StartQuantity` | the quantity before the change, `SBQQ__PriorQuantity__c` |
| `QuoteLineItem` | `CPQ_Net_Total__c`, `CPQ_Net_Total_Per_Unit__c` | `SBQQ__NetTotal__c`, and that ÷ the change |
| `QuoteLineItem` | `CPQ_Final_Price__c` | CPQ net price, for the reprice check |

Lines that don't change are left out, as in a native RCA amendment.

**Finding the RCA asset of a CPQ line (lineage):**

1. CPQ quote line `SBQQ__UpgradedSubscription__c`
2. → subscription `SBQQ__OrderProduct__c`
3. → root of the `SBQQ__RevisedOrderProduct__c` chain
4. → the RCA order line whose `Legacy_CPQ_Order_Item__c` points to it (on the migrated RCA contract)
5. → `AssetActionSource` → the RCA asset

**Checks before anything is created.** If any of these fails, the quote fails with the code shown and no RCA record
is created.

| Reason | Code |
|---|---|
| the amendment quote is already ordered (it is migrated with its contract instead) | `ALREADY_ORDERED` |
| the CPQ contract is not migrated yet | `CONTRACT_NOT_MIGRATED` |
| a changed subscription has no migrated RCA asset | `ASSET_NOT_FOUND` |
| the RCA asset's quantity or end date doesn't match CPQ's prior quantity or end date | `QUOTE_DATA_NOT_RECONCILABLE` |
| the quote isn't calculated, or the lines don't add up to `SBQQ__NetAmount__c` | `QUOTE_DATA_NOT_RECONCILABLE` |
| bundle lines, MDQ segments, or changes to one-time (asset) products | `STRUCTURE_NOT_SUPPORTED` |
| a product has no RCA mapping | `PRODUCT_NOT_MAPPED` |

If a load fails part-way, the half-built RCA quote is deleted.

**Reprice.** The job stores a version-2 price baseline in `Mapping_Snapshot__c`. The automatic reprice after the
migration therefore checks **every line and the subtotal** against CPQ.

Spike results (V3):

| Line | Amount |
|---|---|
| Amend +5 | 250.00 |
| Amend −3 | −99.99 |
| Add recurring | 66.66 |
| Add one-time | 500.00 |
| **Subtotal** | **716.67 = CPQ** |

## 8. Service switches (`migration-service/.env`)

| Switch | Value now | Effect |
|---|---|---|
| `CONTRACT_MIGRATION_ENABLED` | `true` | the Contracts tab can migrate |
| `CONTRACT_PIN_CPQ_TOTAL` | `true` | contract amendment lines carry the pin values, with the exact ±0.01 check |
| `CONTRACT_AMOUNT_TOLERANCE_PCT` | `1.0` | only used when the pin switch is off |
| `QUOTE_AMENDMENT_ENABLED` | `true` | unordered CPQ amendment quotes migrate as RCA amendment quotes |

Both new switches need pricing procedure V3 to be active.

## 9. Console changes

- **Quotes tab:**
  - *Type* column (`Quote` / `Amendment`);
  - *Test Case* column;
  - *Test cases only* toggle, on by default;
  - *Test Case* column on the job table.
- **Contracts tab:** the same *Test Case* column and toggle.
- With the toggle on, only records that have a `Migration_Test_Case__c` label are shown, sorted by label. Switch it
  off to see every record.

## 10. Files

- **Service:**
  - `app/migration/amendment_quote.py` (new);
  - `app/contracts/plan.py` (`pin_fields`, `PER_UNIT_SCALE`);
  - `app/contracts/load.py` (`PIN_FIELDS`, `_ensure_pinned_totals`, exact check);
  - `app/workers/tasks.py` (routes amendment quotes);
  - `app/migration/codes.py` (`CONTRACT_NOT_MIGRATED`, `ASSET_NOT_FOUND`);
  - `app/core/config.py`.
  - Tests: `tests/test_amendment_quote.py`, `tests/test_contract_pin_total.py`.
- **Salesforce (`force-app/`):**
  - the six fields above, with their permissions;
  - `MigrationConsoleController` / `ContractMigrationController` (`testCasesOnly`, amendment quotes, test-case
    labels) and their tests;
  - LWCs `migrationConsole` and `contractMigrationPanel`.
- **Pricing:** `scripts/phase33/` contains `build_pricing_metadata.py`, `switch_version.py`, `regression.py`,
  `backup/` and `backup-v2/`. The V3 deploy is in `rca-pricing-v3/`.
- **Showcase test data:** `scripts/showcase/` contains `cleanup.py`, `seed.py`, `seed.apex`, `advance.apex` and
  `changes.apex` (see [TEST-CASES.md](../TEST-CASES.md)).
