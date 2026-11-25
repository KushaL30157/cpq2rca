# Phase 4: Test Data (spec §10)

| | |
|---|---|
| **Status** | ✅ Done (2026-11-24) |
| **Target org** | `cpq2rca` (`00DdN000012SXAg`) |
| **Depends on** | Phase 1 (fields); Phase 2 for the cleanup of jobs |
| **Deploy** | `test-metadata/`: validation rule, `0AfdN00000KOx1uSAD` |
| **Decisions** | D-27…D-30, D-36…D-38 in [DECISIONS.md](../DECISIONS.md) |

## 1. Goal
A small, fully known data set that every later phase is tested against. It contains:
- one happy-path quote
- one quote that fails validation
- two quotes the console cannot select
- one quote that the RCA load rejects, which exercises compensation

## 2. Scope
- **In:**
  - CPQ and RCA test products with their selling models and price book entries
  - a MIGTEST Account, Opportunity and Contact
  - CPQ quotes Q1–Q5, priced by the **CPQ calculator**
  - a scoped validation rule for Q5
  - seed, verify and cleanup scripts
- **Out:** the 500-quote volume set (Phase 12).

## 3. Data catalog (as seeded 2026-11-24; Ids change on every re-seed)

### 3.1 Products
| Code | Role | Settings | Std PBE (USD) |
|---|---|---|---|
| `P-CPQ-SUB` (`01tdN00000AQTWrQAP`) | CPQ subscription | SubscriptionType Renewable, Fixed Price, term 12, Recurring / Advance / Annual | 100, no PSM |
| `P-CPQ-ONE` (`01tdN00000AQTWsQAP`) | CPQ one-time | SubscriptionType **One-time** (D-30), ChargeType One-Time | 500, no PSM |
| `P-CPQ-UNMAPPED` (`01tdN00000AQTWtQAP`) | CPQ, **no RCA match** (Q2) | One-time; unique name, so the name fallback cannot match | 200, no PSM |
| `P-RCA-SUB` (`01tdN00000AQTWuQAP`) | RCA, maps `P-CPQ-SUB` | Default PSMO **Term Annual** (Default Proration Policy) | 100, PSM Term Annual |
| `P-RCA-ONE` (`01tdN00000AQTWvQAP`) | RCA, maps `P-CPQ-ONE` | Default PSMO **One-Time** | 500, PSM One-Time |

### 3.2 Records
| Record | Id | Notes |
|---|---|---|
| MIGTEST Account | `001dN000016Wmn7QAC` | With billing and shipping addresses (Pune / Mumbai) |
| Opportunity "MIGTEST Account-Claude" | `006dN00000HSpU1QAL` | **Auto-created by the org's `AccountTrigger`**; the seed reuses it and sets the Standard Price Book |
| Contact "Migration MIGTEST Contact" | `003dN00000YQdJtQAL` | `migtest.contact@example.com`, phone and fax |

### 3.3 CPQ quotes: expected migration outcomes (used by Phases 5–12)
Common fields: Type Quote, Draft, USD, Standard Price Book, start 2026-12-01, term 12, expiry 2026-12-31, Net 30, Primary Contact = MIGTEST Contact.

| Quote | Id / Name | Lines (CPQ-calculated) | Net | Console (§2) | Expected migration result |
|---|---|---|---|---|---|
| **Q1** | `a0zdN000000cjSLQAY` / Q-00006 | P-CPQ-SUB qty 5, list 100, disc 10 % → **net 90, total 450**; P-CPQ-ONE qty 1 → 500 | 950 | Selectable | **Succeeded.** RCA Quote "Quote for MIGTEST Account - Q-00006", `IsMigrated__c = true`. QLI 1: P-RCA-SUB, PBE Term Annual, Qty 5, UnitPrice 90, `CPQ_Final_Price__c` 90, `CPQ_Discount__c` 10, Annual / Anniversary / term 12. QLI 2: P-RCA-ONE, Qty 1, UnitPrice 500. `Adjustment__c` not set (0) |
| **Q2** | `a0zdN000000cjSMQAY` / Q-00007 | P-CPQ-SUB qty 1 → 100; **P-CPQ-UNMAPPED** qty 2 → 400 | 500 | Selectable | **Failed / `PRODUCT_NOT_MAPPED`.** The message names P-CPQ-UNMAPPED and its line Id; no RCA Quote |
| **Q3** | `a0zdN000000cjSNQAY` / Q-00008 | P-CPQ-ONE qty 1 → 500; `Ordered = true` (post-calc, **no Order**) | 500 | **Not selectable**: `ALREADY_ORDERED` | — |
| **Q4** | `a0zdN000000cjSOQAY` / Q-00009 | P-CPQ-SUB segments 1 and 2 (Year 1 / Year 2, key `MIGTEST-Q4-SEG`) → 100 each | 200 | **Not selectable**: `MULTI_YEAR` | — |
| **Q5** | `a0zdN000000cjSPQAY` / Q-00010 | P-CPQ-SUB **qty 13** → 1300; P-CPQ-ONE qty 1 → 500 | 1800 | Selectable | **Failed / `SF_LOAD_ERROR`.** Stage B rejects the qty-13 line ("MIGTEST: quantity 13 is rejected on purpose…"), and Stage C deletes the RCA Quote |

`SBQQ__BillingName__c = 'MIGTEST Qn'` on each quote (D-28) carries through to RCA `Quote.BillingName`, which identifies migrated test quotes. The org flow overwrites the billing *address* (D-4), but not the name.

### 3.4 Validation rule (`test-metadata/`, D-29)
`QuoteLineItem.MIGTEST_Reject_Qty_13`, always active:
```
AND( NOT(ISBLANK(Legacy_Quote_Line__c)), Quantity = 13, Quote.Opportunity.Account.Name = 'MIGTEST Account' )
```
It only affects *migrated* lines (legacy key set) on the *MIGTEST* account. Real data and normal quoting are unaffected (proved in T4-7). `Quote.Account` is not usable in QLI formulas (D-38).

## 4. How to seed, verify and clean up
```powershell
sf project deploy start --source-dir test-metadata --target-org cpq2rca --wait 15      # validation rule (once)
sf apex run --file scripts/apex/phase4_seed_catalog.apex --target-org cpq2rca          # products, PSMO, PBE, account, contact, opp (idempotent)
sf apex run --file scripts/apex/phase4_seed_quotes.apex  --target-org cpq2rca          # resets + inserts Q1-Q5 (CPQ triggers ON)
#   wait until CPQ has calculated: SBQQ__Uncalculated__c = false on all 5 (took < 30 s on 2026-11-24)
sf apex run --file scripts/apex/phase4_post_calc.apex    --target-org cpq2rca          # Q3 Ordered = true with CPQ triggers OFF
sf apex run --file scripts/apex/phase4_verify.apex       --target-org cpq2rca          # T4-2..T4-7 -> "PHASE 4 VERIFY: ALL PASS"
powershell -ExecutionPolicy Bypass -File scripts\phase4\Get-MigtestCounts.ps1         # inventory
sf apex run --file scripts/apex/phase4_cleanup.apex      --target-org cpq2rca          # removes ALL MIGTEST data (also RCA quotes and jobs made from it)
```
Re-running `phase4_seed_quotes.apex` **replaces** Q1–Q5 with new Ids. It also deletes any RCA quotes and migration jobs created from the old ones, so later phases always start from a clean state.

## 5. Test cases

| ID | Test | Expected | Actual | ✅ |
|---|---|---|---|---|
| T4-1 | Re-run the catalog seed | No new rows | `new PSMO=0 new PBE=0`; counts unchanged (products 5, PBE 5, PSMO 2, account 1, contact 1, opp 1, quotes 5, lines 9) | ✅ |
| T4-2 | Q1–Q5 shape | Type, Ordered, line counts, segments | All match | ✅ |
| T4-3 | CPQ calculator priced the lines | Q1 L1 net 90 / total 450; L2 500; all lines priced | `QueueableCalculatorService` Completed; Q1 950, Q2 500, Q3 500, Q4 200, Q5 1800 | ✅ |
| T4-4 | Q3 ordered without an Order | 0 Orders | 0 | ✅ |
| T4-5 | Mapping prerequisites | Legacy links, 1 default PSMO, 1 PBE per PSM; UNMAPPED unmatched | As expected | ✅ |
| T4-6 | §2 eligibility preview | Q1/Q2/Q5 eligible; Q3 ALREADY_ORDERED; Q4 MULTI_YEAR | As expected | ✅ |
| T4-7 | Validation rule (savepoint) | qty 13 + legacy key rejected; qty 12 and non-migrated lines accepted | As expected, with message "MIGTEST: quantity 13 is rejected on purpose (compensation test)." | ✅ |
| T4-8 | Cleanup → 0, then full re-seed | All counts 0; rebuild passes T4-2..T4-7 | Cleanup removed 5 quotes, 5 PBE, 2 PSMO, 5 products, 1 contact, 1 opp, 1 account → all 0; re-seed → **ALL PASS** | ✅ |

## 6. Notes for later phases
- **D-36:** MDQ segment lines share `SBQQ__Number__c`, so order them by start date or segment index.
- **D-37 (open, Phase 10):** subscription lines on term-based quotes have `SBQQ__EffectiveEndDate__c = null`, so the §6.3 `EndDate` would be null. Decide in Phase 10 whether to derive it from start + term.
- The migrated Q1 name becomes **"Quote for MIGTEST Account - Q-00006"**, because CPQ quote names start with `Q-` (§6.2 rule).

## 7. Rollback
1. Run `sf apex run --file scripts/apex/phase4_cleanup.apex --target-org cpq2rca`.
2. Remove the validation rule:
   ```powershell
   sf project delete source --metadata "ValidationRule:QuoteLineItem.MIGTEST_Reject_Qty_13" --target-org cpq2rca
   ```
3. Optionally remove the `test-metadata` entry from `sfdx-project.json`.

## 8. Sign-off
- [x] All test cases pass, with actual output recorded
- [x] Test data is tagged and isolated (MIGTEST); no real data touched
- [x] The seeds are idempotent and the cleanup is complete
