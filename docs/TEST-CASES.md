# Migration Console: showcase test cases

A small, fixed set of CPQ quotes and contracts, each showing one migration scenario, including the ones that are
**expected to fail**. Use it to demonstrate the console and to re-test after a change.

- The records are on account **MIGTEST Showcase**, except TQ-24 to TQ-34, which are on four more accounts
  (**MIGTEST Demo Alpha Retail**, **Beta Logistics**, **Gamma Health**, **Delta Energy**) to show the Quotes tab
  grouped by account (Phase 40).
- Each record carries its label in `Migration_Test_Case__c`.
- The console's **Test cases only** toggle (on by default) shows only these records, sorted by label.
- `TQ-nn` is a Quotes tab case and `TC-nn` is a Contracts tab case. Quote cases name their row in
  [Quote-Structure-Coverage.md](Quote-Structure-Coverage.md) in brackets.

How it works:

- [Phase-33-34-CPQ-Totals-And-Amendment-Quotes.md](phases/Phase-33-34-CPQ-Totals-And-Amendment-Quotes.md):
  amendment totals and amendment quotes.
- [Phase-19-Quote-Migration-Design.md](phases/Phase-19-Quote-Migration-Design.md): the quote migration (D-150).

## Results (last run: 7 December 2026)

Status:

- ✅ **Success**: migrated, and the totals equal CPQ. Quotes were also repriced, with every line and the subtotal
  checked against CPQ.
- ❌ **Expected fail (known)**: refused for the documented reason, and nothing was written to RCA.
- ⚠️ **Fail (unknown)**: not expected; investigate. *None in this run.*

### Contracts tab (batch a1MdN0000080MwnUAE)

| Case | CPQ contract | Result | CPQ total | RCA total | RCA contract | Reason |
|---|---|---|---:|---:|---|---|
| TC-01 Initial sale only | 00000185 | ✅ | 1,500.00 | 1,500.00 | 00000200 | initial order and assets = CPQ |
| TC-02 Increase mid-term | 00000186 | ✅ | 1,250.00 | 1,250.00 | 00000207 | `Amend` +5 = CPQ 250.00 (RCA's own day-based price would be 252.05) |
| TC-03 Decrease mid-term | 00000187 | ✅ | 850.00 | 850.00 | 00000206 | `Amend` −3 credit = CPQ |
| TC-04 New products added | 00000188 | ✅ | 1,100.00 | 1,100.00 | 00000199 | `Add` lines = CPQ |
| TC-05 Cancel subscription | 00000189 | ✅ | 833.35 | 833.35 | 00000208 | `Cancel` credit = CPQ |
| TC-06 Increase then cancel | 00000190 | ✅ | 1,000.00 | 1,000.00 | 00000204 | RCA splits the cancel into two parts; the per-unit pin (V3) keeps the sum = CPQ |
| TC-07 One-month February amendment | 00000191 | ✅ | 1,041.65 | 1,041.65 | 00000201 | = CPQ (refused by the ±1 % rule before Phase 33) |
| TC-08 Annual MDQ ramp (3 years) | 00000192 | ✅ | 5,050.00 | 5,050.00 | 00000205 | RCA ramp order with yearly periods 10 / 15 / 20 |
| TC-09 Unmapped product | 00000193 | ❌ known | 700.00 | — | — | `UNMAPPED_PRODUCT`: `P-CPQ-UNMAPPED` has no RCA product |
| TC-10 Ramped bundle (flattened) | 00000250 | ✅ | 720.00 | 720.00 | 00000250 (in place) | batch a1MdN0000088jBRUAY: one order 720.00; parent, MDQ ramp (2 → 3) and sibling as standalone assets, no bundle links (D-185) |
| TC-11 Annual MDQ ramp + amendment | 00000264 | ✅ | 2,800.00 | 2,800.00 | 00000264 (in place) | batch a1MdN0000088hO9UAI: ramp order 2,500.00 + change order 300.00 (Year 1 +2 = 100.00, Year 2 +2 = 200.00); asset 10 → 12 from 2026-07-01 → 17 in 2027 (D-184) |
| TQ-05 base contract | 00000194 | ✅ | 1,000.00 | 1,000.00 | 00000203 | needed by TQ-05 |
| TQ-06 base contract | 00000195 | ✅ | 1,000.00 | 1,000.00 | 00000209 | needed by TQ-06 |
| TQ-07 base contract | 00000196 | ✅ | 1,000.00 | 1,000.00 | 00000202 | needed by TQ-07 |
| TQ-11 base contract | 00000197 | not migrated, on purpose | 1,000.00 | — | — | left unmigrated so that TQ-11 fails |

Every successful contract has *Amount Variance* = 0.

### Quotes tab (batch a1MdN0000080NJNUA2)

| Case | CPQ quote | Result | CPQ net | RCA total | RCA quote | Reason |
|---|---|---|---:|---:|---|---|
| TQ-01 Annual subscription | Q-00733 | ✅ | 1,000.00 | 1,000.00 | 00001664 | |
| TQ-02 Subscription + one-time | Q-00734 | ✅ | 1,000.00 | 1,000.00 | 00001665 | |
| TQ-03 One-time only | Q-00735 | ✅ | 1,000.00 | 1,000.00 | 00001666 | |
| TQ-04 Discounted line (10%) | Q-00736 | ✅ | 900.00 | 900.00 | 00001667 | |
| TQ-05 Amendment quote: increase 10 to 15 | Q-00763 | ✅ | 250.00 | 250.00 | 00001661 | native RCA amendment quote of contract 00000203 (`Amend` +5) |
| TQ-06 Amendment quote: decrease + new products | Q-00764 | ✅ | 466.67 | 466.67 | 00001662 | `Amend` −3, plus `Add` lines on contract 00000209 |
| TQ-07 Amendment quote: cancel 10 to 0 | Q-00765 | ✅ | −333.30 | −333.30 | 00001663 | `Cancel` on contract 00000202 |
| TQ-08 Multi-year MDQ quote (annual ramp) [B1] | Q-00740 | ✅ | 1,300.00 | 1,300.00 | 00001668 | RCA line ramp, 2 yearly segments |
| TQ-09 Flat bundle (parent + option) [C] | Q-00741 | ✅ | 110.00 | 110.00 | 00001669 | |
| TQ-10 Unmapped product [A16] | Q-00742 | ❌ known | 200.00 | — | — | `PRODUCT_NOT_MAPPED` |
| TQ-11 Amendment quote, base contract not migrated | Q-00766 | ❌ known | 250.00 | — | — | `CONTRACT_NOT_MIGRATED`: migrate the contract first |
| TQ-12 Ordered quote [A3] | Q-00744 | ✅ | 1,000.00 | 1,000.00 | 00001670 | migrated as a new RCA quote (D-100). Since Phase 37 (D-156) it is not listed; see finding 3 |
| TQ-13 24-month subscription [A2] | Q-00767 | ✅ | 1,000.00 | 1,000.00 | 00001671 | |
| TQ-14 Annual ramp + one-time fee [B2] | Q-00768 | ✅ | 1,000.00 | 1,000.00 | 00001672 | |
| TQ-15 Ramp with a discount in year 2 [B3] | Q-00769 | ✅ | 470.00 | 470.00 | 00001673 | |
| TQ-16 Two ramp series + fee [B4] | Q-00770 | ✅ | 1,500.00 | 1,500.00 | 00001674 | |
| TQ-17 Group ramp, one group per year [B5] | Q-00771 | ✅ | 500.00 | 500.00 | 00001675 | |
| TQ-18 Nested bundle with Discount (%) attribute [C1] | Q-00772 | ✅ | 600.00 | 600.00 | 00001676 | attribute via `QUOTE_ATTRIBUTE_MAPPINGS` |
| TQ-19 Bundle + one-time fee [C3] | Q-00773 | ✅ | 1,100.00 | 1,100.00 | 00001677 | |
| TQ-20 Bundle with a ramped option [D1] | Q-00774 | ✅ | 720.00 | 720.00 | 00001678 | Phase 20 bundle ramp |
| TQ-21 CPQ group with dates and discount [E1] | Q-00775 | ✅ | 180.00 | 180.00 | 00001679 | |
| TQ-22 18-month term [A4] | Q-00776 | ❌ known | 750.00 | — | — | `QUOTE_DATA_NOT_RECONCILABLE`: only whole-year terms (CPQ prorates by month, RCA by day, D-109) |
| TQ-23 Ramp beside a bundle [D2] | Q-00777 | ❌ known | 1,100.00 | — | — | `STRUCTURE_NOT_SUPPORTED`: a ramp and a bundle on one quote need a separate mapping |

Every successful quote has reprice status `Succeeded`, with an exact line-by-line check against CPQ.

### Findings from this run

1. **CPQ can't produce an MDQ with a short last segment** (the first TC-10). CPQ refuses to change a segmented order
   line's end date, and it recalculates the segments as full years. So TC-10 is now a ramped bundle.
2. **A network outage strands quote jobs.** At 16:50 a DNS failure cut the worker off from Salesforce during the
   extract step.
   - The worker couldn't record the failure, so the 23 jobs stayed in "Extracting".
   - The console's **Retry Failed** only takes Failed jobs.
   - Nothing had been written to RCA. The jobs were marked Failed (`UNEXPECTED`, with the reason) and re-run with
     Retry Failed (batch a1MdN0000080NJNUA2).
   - Backlog: let the console fail jobs that have been stuck in progress.
3. **Ordered quotes (D-100).** TQ-12 migrated as a new RCA quote. If its contract is also migrated on the Contracts
   tab, the same business exists twice in RCA.
   - **Fixed in Phase 37 (D-156).** An ordered quote is no longer listed on the Quotes tab.
   - If one is submitted anyway, only its job fails, with `ALREADY_ORDERED`.
   - RCA quotes migrated from ordered quotes before Phase 37 are kept.

### Phase 36 run with custom mappings (9 December 2026)

The whole catalog was re-seeded and run with six test custom mappings active (details in
[Phase 36](phases/Phase-36-Mapping-Review-And-Custom-Mappings.md#10-live-results-cpq2rca)).

- Contracts batch a1MdN00000831arUAA and quotes batch a1MdN00000832jpUAA: every case ended as expected above.
- The custom values were on every RCA record they apply to. The mappings were deactivated afterwards.
- `seed.py` stopped at its 120-round limit before the four amendment quotes (TQ-05/06/07/11) were created.
  `seed.py --loop` finished them in 13 rounds.

### Phase 37 run: ordered quotes not listed (9 December 2026)

- Quotes batch a1MdN00000839erUAA (22 quotes):
  - every case ended as expected above;
  - TQ-12 wasn't listed or submitted.
- TQ-12 submitted anyway together with TQ-01 (batch a1MdN00000839QLUAY): only TQ-12's job failed, with
  `ALREADY_ORDERED`. Its earlier RCA quote 00001817 is kept. Details in
  [Phase 37](phases/Phase-37-Ordered-Quotes-Not-Migrated.md).

### Phase 39 run: contracts migrated in place (11 December 2026)

The service ran with `CONTRACT_REUSE_SOURCE=true` (D-158): no new RCA contract; each CPQ contract carries its own RCA
orders and assets. Details in [Phase 39](phases/Phase-39-Reuse-CPQ-Contract-Design.md).

- First a single test on TC-04 (00000239): Succeeded, 2 RCA orders and 3 assets on the CPQ contract itself. A
  before/after snapshot showed no change to its CPQ orders, CPQ quotes or opportunities (so `Order.OpportunityId` on
  the RCA orders triggers nothing on the CPQ side).
- Then a re-seed and the whole catalog: contracts batch a1MdN00000850R1UAI, quotes batch a1MdN000008555hUAA. Every
  case ended as expected above, with the same totals and *Amount Variance* 0.
- The "RCA contract" of every success is the CPQ contract itself (for example TC-01: 00000251 -> 00000251). Each one
  is marked RCA Managed and shows the RCA page; no separate RCA contract was created.
- Every RCA order has its CPQ order, its CPQ quote and its opportunity (D-159).
- TQ-05/06/07 became RCA amendment quotes of the CPQ contracts themselves (00000260/261/262).
- TQ-11's base contract (00000263) was migrated afterwards from the console (batch a1MdN00000855VVUAY), after TQ-11
  had failed with `CONTRACT_NOT_MIGRATED` as expected.
- Cleanup with `--showcase` deletes a contract migrated in place together with its activated RCA orders (they go to
  the Recycle Bin); the assets stay, as before.

### Phase 41 run: org automation switched off around every batch (15 December 2026)

The service ran with `AUTOMATION_CONTROL_ENABLED=true` (D-167, D-177). Each batch switched off the 5 in-scope
automations for its run, and switched them back on from the snapshot afterwards:
- `Price_Override_Not_Negative`;
- the triggers `RLM_QuoteItemTrigger` and `RLM_QuoteLineItemRampTrigger`;
- the flows `RLM_Order_to_Billing_Schedule_Flow` and `RLM_Update_Quote_Billing_Info_From_Opportunity_Account`.

Details are in [Phase 41 §21](phases/Phase-41-Automation-Control-Design.md).

- **Batches:** contracts MB-00080 (TC-09 and TC-10 only) and quotes MB-00081 (all 33). They shared one automation
  window, AS-00011, which was restored after the reprice.
- **Results:** every case ended as expected above, with the same totals and *Amount Variance* 0, and every reprice
  succeeded. TQ-05/06/07 (with `RLM_QuoteItemTrigger` off) and TQ-14 to TQ-17 (with the ramp trigger off) are
  unchanged. TQ-11 succeeds, because its base contract was migrated in Phase 39 (above).
- **Contracts:** TC-01 to TC-08 and the TQ base contracts were not re-run. They are migrated in place and can't be
  selected again; re-run them after a re-seed.
- **Kill test:** the service was restarted during MB-00082 (TQ-01 to TQ-04). Automation was restored at once, but the
  4 jobs stayed at Extracting. They were closed by hand as `SERVICE_RESTARTED`. Their old RCA quotes had already
  been deleted when that batch started (D-108), so TQ-01 to TQ-04 were migrated again in MB-00083: all Succeeded,
  with variance 0.
- **Pricing regression:** `scripts/phase33/regression.py` on 27 quotes and 1 order found 0 differences between
  automation on and off.

### Phase 43h product migration (16 December 2026)

The partner price book, interrupted Bulk job recovery, and TP-01 quote migration and repricing passed in `cpq2rca`. The product index was still building, so interactive configurator acceptance remains pending. [Phase 43h results](phases/Phase-43-Product-Migration-D1.md#21-phase-43g-deployment-and-43h-acceptance)

## How to demonstrate

**Order matters.** Migrate the contracts before the quotes. If you migrate TQ-05 to TQ-07 before their base
contracts, they fail with `CONTRACT_NOT_MIGRATED`, which is exactly what TQ-11 shows.

1. **Contracts tab** (with *Test cases only* on):
   - Select every `TC-..` row and the three `TQ-05/06/07 base contract` rows. Do **not** select
     `TQ-11 base contract`.
   - Click **Migrate Selected**.
   - The success rows show the RCA contract and *Amount Variance* 0. With `CONTRACT_REUSE_SOURCE=true` that is
     the CPQ contract itself (Phase 39). TC-09 and TC-10 fail with their codes.
2. **Quotes tab** (with *Test cases only* on):
   - The quotes are grouped in one collapsible section per account (Phase 40): "MIGTEST Showcase" and the four
     "MIGTEST Demo" accounts of TQ-24 to TQ-34. Each header shows the counts by migration status; the Account
     lookup keeps one account.
   - Select every row of each section (its header checkbox) and click **Migrate Selected**.
   - The success rows migrate and are repriced. TQ-05 to TQ-07 become RCA amendment quotes of the contracts from
     step 1.
   - TQ-10, TQ-11, TQ-22 and TQ-23 fail with their codes.
   - TQ-12 isn't listed: it is ordered, so it migrates only with its contract (D-156).
3. Open any RCA quote or contract from the result links and compare it with the CPQ record.

## Reset and re-run

A migrated record can't be migrated again (`ALREADY_MIGRATED`). To show the cases again from scratch:

```
migration-service\.venv\Scripts\python.exe scripts\showcase\cleanup.py --delete --showcase   # delete the showcase account's data
migration-service\.venv\Scripts\python.exe scripts\showcase\seed.py                          # re-create every case through CPQ (~45-60 min)
migration-service\.venv\Scripts\python.exe scripts\showcase\preview_quotes.py                # read-only: what each quote will do
migration-service\.venv\Scripts\python.exe scripts\showcase\run_cases.py contracts           # then quotes, or use the console
migration-service\.venv\Scripts\python.exe scripts\showcase\run_cases.py quotes
migration-service\.venv\Scripts\python.exe scripts\showcase\run_cases.py report              # status of every case
```

- `seed.py` (`seed.apex`, `seed_quotes.apex`, then the `advance.apex` / `changes.apex` lifecycle loop) is
  idempotent: a re-run continues where it stopped. If it ends at its 120-round limit before the amendment quotes
  exist, run `seed.py --loop` to finish.
- `run_cases.py` calls the same Apex methods as the console buttons. `run_cases.py wait <batchId>` resumes watching
  a batch.
- Without `--showcase`, `cleanup.py` deletes the data of the other `MIGTEST%` accounts and leaves the showcase alone.

## The cases

Products used:

| Product | What it is |
|---|---|
| `P-CPQ-SUB` | subscription, 100 / unit / year |
| `P-CPQ-ONE` | one-time, 500 |
| `MIG19C-SUB` | subscription, RCA twin can ramp |
| `MIG19C-KIT` → `CONTROLLER` → `MODULE` | nested bundle, with a Discount (%) attribute on the controller |
| `MIG20-CPQ-PARENT` + `MDQ` / `SIBLING` | bundle with an MDQ option (Year dimension) |
| `MIG20-CPQ-MDQ` | MDQ product (Year dimension) |
| `P-CPQ-UNMAPPED` | deliberately has no RCA product |

CPQ billing names:

- `MIGTEST SC Q <case>`: a plain quote.
- `MIGTEST SC O <case>`: ordered only.
- `MIGTEST SC C <case>`: contracted.
- `MIGTEST SC A <case>`: a Draft amendment quote.
- `MIGTEST Demo`: TQ-24 to TQ-34 (`seed_accounts.apex`); found again by their opportunity, `<account> deal <n>`.

### Quotes tab

| Case | CPQ setup | Expected |
|---|---|---|
| TQ-01 | `P-CPQ-SUB` × 10, 12 months from 2027-01-01 | ✅ |
| TQ-02 | `P-CPQ-SUB` × 5 + `P-CPQ-ONE` × 1 | ✅ |
| TQ-03 | `P-CPQ-ONE` × 2 | ✅ |
| TQ-04 | `P-CPQ-SUB` × 10 with a 10 % line discount | ✅ |
| TQ-05 | base contract `P-CPQ-SUB` × 10 (2026); Draft amendment from 2026-07-01 to 15 | ✅ native RCA amendment quote |
| TQ-06 | base × 10; Draft amendment from 2026-09-01: to 7, + `MIG19C-SUB` × 2 + `P-CPQ-ONE` × 1 | ✅ |
| TQ-07 | base × 10; Draft amendment from 2026-09-01 to 0 | ✅ `Cancel` |
| TQ-08 | `MIG20-CPQ-MDQ` 2 yearly segments (5, 8) from 2027 | ✅ RCA line ramp |
| TQ-09 | `MIG20-CPQ-PARENT` with option `MIG20-CPQ-SIBLING` | ✅ |
| TQ-10 | `P-CPQ-UNMAPPED` × 1 | ❌ `PRODUCT_NOT_MAPPED` |
| TQ-11 | as TQ-05, but its base contract is left unmigrated | ❌ `CONTRACT_NOT_MIGRATED` |
| TQ-12 | `P-CPQ-SUB` × 10, ordered in CPQ (Draft order) | not listed (D-156); if submitted, ❌ `ALREADY_ORDERED` |
| TQ-13 | `P-CPQ-SUB` × 5, 24 months | ✅ |
| TQ-14 | `MIG20-CPQ-MDQ` MDQ ramp (Year dimension) 2 → 3 + `P-CPQ-ONE`, 24 months | ✅ |
| TQ-15 | MDQ ramp 2 → 3, 10 % discount in year 2, 24 months | ✅ |
| TQ-16 | two MDQ ramp series (2 → 3, 1 → 4) + fee, 24 months | ✅ |
| TQ-17 | `MIG19C-SUB` ramp 2 → 3 with one CPQ group per year | ✅ |
| TQ-18 | `MIG19C-KIT` → CONTROLLER (Discount (%) 10) → MODULE, 1 / 1 / 2 | ✅ |
| TQ-19 | the TQ-18 bundle + `P-CPQ-ONE` | ✅ |
| TQ-20 | `MIG20-CPQ-PARENT` (24 months) with MDQ option 2 → 3 + SIBLING | ✅ |
| TQ-21 | `P-CPQ-SUB` × 2 in a CPQ group (2027) with a 10 % additional discount | ✅ |
| TQ-22 | `P-CPQ-SUB` × 5, 18 months | ❌ `QUOTE_DATA_NOT_RECONCILABLE` |
| TQ-23 | MDQ ramp 2 → 3 + the TQ-18 bundle on one quote | ❌ `STRUCTURE_NOT_SUPPORTED` |

**Several accounts (Phase 40).** Simple Draft quotes, 12 months from 2027-01-01, one account section each on the
Quotes tab:

| Case | Account (MIGTEST Demo …) | CPQ setup | Expected |
|---|---|---|---|
| TQ-24 | Alpha Retail | `P-CPQ-SUB` × 5 | ✅ |
| TQ-25 | Alpha Retail | `P-CPQ-SUB` × 12 + `P-CPQ-ONE` × 1 | ✅ |
| TQ-26 | Alpha Retail | `P-CPQ-ONE` × 3 | ✅ |
| TQ-27 | Beta Logistics | `P-CPQ-SUB` × 20 | ✅ |
| TQ-28 | Beta Logistics | `P-CPQ-SUB` × 8 + `P-CPQ-ONE` × 2 | ✅ |
| TQ-29 | Gamma Health | `P-CPQ-SUB` × 3 | ✅ |
| TQ-30 | Gamma Health | `P-CPQ-SUB` × 15 | ✅ |
| TQ-31 | Gamma Health | `P-CPQ-ONE` × 1 | ✅ |
| TQ-32 | Gamma Health | `P-CPQ-SUB` × 6 + `P-CPQ-ONE` × 4 | ✅ |
| TQ-33 | Delta Energy | `P-CPQ-SUB` × 10 | ✅ |
| TQ-34 | Delta Energy | `P-CPQ-SUB` × 25 + `P-CPQ-ONE` × 2 | ✅ |

### Contracts tab

All contracts run 12 months from 2026-01-01 unless stated otherwise. Amendments are made with the CPQ Contract
Amender, then ordered, activated and contracted.

| Case | CPQ setup | Expected |
|---|---|---|
| TC-01 | `P-CPQ-SUB` × 10 + `P-CPQ-ONE` × 1 | ✅ |
| TC-02 | × 10, then from 2026-07-01 to 15 | ✅ |
| TC-03 | × 10, then from 2026-07-01 to 7 | ✅ |
| TC-04 | × 5, then from 2026-07-01 + `MIG19C-SUB` × 2 + `P-CPQ-ONE` × 1 | ✅ |
| TC-05 | × 5 + `P-CPQ-ONE`, then from 2026-09-01 to 0 | ✅ |
| TC-06 | × 10; from 2026-04-01 to 15; from 2026-10-01 to 0 | ✅ |
| TC-07 | × 10 from 2026-03-01; from 2027-02-01 to 15 (one month) | ✅ |
| TC-08 | `MIG20-CPQ-MDQ` 10 / 15 / 20 at 100 / 110 / 120 per year from 2025 | ✅ |
| TC-09 | `P-CPQ-SUB` × 5 + `P-CPQ-UNMAPPED` × 1 | ❌ `UNMAPPED_PRODUCT` |
| TC-10 | bundle `MIG20-CPQ-PARENT`, 24 months from 2025: MDQ option 2 then 3 + flat SIBLING | ✅ flattened (D-185) |
| TC-11 | `MIG20-CPQ-MDQ` MDQ ramp (Year dimension) 10 / 15, 24 months from 2026; from 2026-07-01 +2 on both years (12 / 17) | ✅ RCA ramp asset 10 → 12 → 17, change order 300.00 (D-184) |
| TQ-05/06/07 base contract | `P-CPQ-SUB` × 10 | ✅ migrate **before** the amendment quotes |
| TQ-11 base contract | `P-CPQ-SUB` × 10 | not migrated, on purpose |
