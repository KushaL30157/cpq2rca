# Phase 23 — CPQ contract fixtures and source profile

| | |
|---|---|
| Status | ✅ Done (2026-12-03). 12 fixtures + 7 current-dated extras seeded; `phase23_verify` 16/16 PASS; profile generated |
| Target | `cpq2rca` only (`00DdN000012SXAg`), Salesforce API v68.0 |
| Design | [Phase 22 contract migration design](Phase-22-Contract-Migration-Design.md) |
| Decisions | D-114 (seed through CPQ), D-119 … D-126 in the [decision log](../DECISIONS.md) |
| Next | Phase 24: native feasibility spike |

## 1. Goal
Phase 23 builds a known set of **real CPQ contracts** to test the contract migration against. Each fixture is created through the same CPQ flow a user follows (D-114):

quote → CPQ calculation → ordered → order activated → contracted → amended / renewed

Before this phase the org had one CPQ contract (#00000100). The phase also delivers a **read-only lineage profile** script. It walks each contract with the Phase 22 discovery rules (R1–R8) and serves as the first prototype of the Phase 26 discovery.

## 2. Deliverables

| Deliverable | Purpose |
|---|---|
| [`scripts/apex/phase23_catalog.apex`](../../scripts/apex/phase23_catalog.apex) | Adds two products, each with an RCA counterpart: the monthly subscription `MIG23-SUB-M` (→ `MIG23-RCA-SUB-M`, Term Monthly), and the mixed bundle `MIG23-SUITE` (recurring) with options `MIG23-LIC` (recurring) and `MIG23-DEV` (one-time) (→ RCA bundle + ProductRelatedComponent). Reuses `P-CPQ-SUB`, `P-CPQ-ONE` and the Phase 19 `MIG19C-*` products. Idempotent |
| [`scripts/apex/phase23_seed_quotes.apex`](../../scripts/apex/phase23_seed_quotes.apex) | Creates account `MIGTEST Phase 23` and, per fixture, an opportunity and a primary CPQ quote labelled `MIGTEST P23 Kxx …` (`SBQQ__BillingName__c`). CPQ triggers stay on. Idempotent |
| [`scripts/apex/phase23_advance.apex`](../../scripts/apex/phase23_advance.apex) | One lifecycle step per run: `recalc` → `order` → `redate` → `activate` → `contract` |
| [`scripts/apex/phase23_changes.apex`](../../scripts/apex/phase23_changes.apex) | Amendments through CPQ `ContractAmender`, and the K11 renewal through `SBQQ__RenewalQuoted__c`. One action per run |
| [`scripts/phase23/seed_contracts.py`](../../scripts/phase23/seed_contracts.py) | Runs the two scripts above in a loop until both are idle. Retries network errors only |
| [`scripts/apex/phase23_verify.apex`](../../scripts/apex/phase23_verify.apex) | Read-only checks per fixture, ending in `P23 VERIFY pass=… fail=…` |
| [`scripts/phase23/Get-ContractProfile.ps1`](../../scripts/phase23/Get-ContractProfile.ps1) | Read-only lineage profile (Markdown) of any contract or of the whole fixture account |
| [`scripts/apex/phase23_relabel_today.apex`](../../scripts/apex/phase23_relabel_today.apex) | One-off: relabelled the first, wrongly dated run as `MIGTEST P23 TODAY …` (D-120) |
| [Phase-23-Contract-Profile.md](Phase-23-Contract-Profile.md) | Generated profile of every fixture contract and of #00000100 (evidence) |

## 3. Fixtures

All fixtures are on account `MIGTEST Phase 23`. They are 12-month contracts from 2026-01-01 unless shown otherwise.

| Fixture | v4 Id | CPQ shape | Expected CPQ result | Migration phase |
|---|---|---|---|---|
| K01 ANNUAL | F01 | `P-CPQ-SUB` qty 10, 10 % discount | 1 contract, subscription qty 10, net 900 | First release (28) |
| K02 MONTHLY | F02 | `MIG23-SUB-M` qty 5 (monthly billing) | 1 contract, subscription qty 5 | First release (28) |
| K03 ONETIME | F05 | `P-CPQ-ONE` qty 2 only | **No contract**: CPQ contracts only subscriptions. Asset qty 2 | Not a contract (see §6) |
| K04 MIXED | — | `P-CPQ-SUB` 5 + `P-CPQ-ONE` 1 | Subscription 5; asset 1 on a line **without** `SBQQ__Contract__c` (D-118) | First release (28) |
| K05 BUNDLE-MIXED | F21 | `MIG23-SUITE` → `LIC` 5 (recurring) + `DEV` 1 (one-time) | Subscriptions SUITE 1 + LIC 5; asset DEV 1 | First release (29) |
| K06 BUNDLE-NESTED | F22 + F23 | `MIG19C-KIT` 2 → `CONTROLLER` 2 (bundled, **0 price**) → `MODULE` 4, + `P-CPQ-SUB` 1 | Subscription 1; assets KIT 2, CONTROLLER 2, MODULE 4 | First release (29) |
| K07 AMEND-UP | F08 | `P-CPQ-SUB` 10, amended to 15 from 2026-07-01 | Amendment order +5 | Phase 30 |
| K08 AMEND-DOWN | F09 | `P-CPQ-SUB` 10, amended to 7 from 2026-07-01 | Amendment order −3 | Phase 30 |
| K09 AMEND-NEW | F12 | `P-CPQ-SUB` 5, amendment adds `MIG19C-SUB` 2 + `P-CPQ-ONE` 1 from 2026-07-01 | New entitlements on the amendment | Phase 30 |
| K10 CANCEL | F10 | `P-CPQ-SUB` 5 + `P-CPQ-ONE` 1, subscription amended to 0 from 2026-09-01 | Cancellation (−5) | Phase 30 |
| K11 RENEWAL | F13 / F14 / F37 | `P-CPQ-SUB` 3, 2025-12-01 … 2026-11-30 (expired), then renewed | K11 contract with an **excluded** renewal; the renewal contract (`K11 RENEWAL-Q`, 2026-12-01 …) originates from a renewal (F14) | 26 (exclusion), B29 |
| K12 SHARED | F15 | `P-CPQ-SUB` 2 (12 months) + `MIG19C-SUB` 2 (6 months), one order | "By Subscription End Date" contracting gives **two contracts from one order**, so it is a shared order | 26 (`SHARED_ORDER`) |
| #00000100 | — | Existing UI-created contract: original #102 + same-day amendment #103 (+4) + one-time asset | See [Phase 22 §3.1](Phase-22-Contract-Migration-Design.md) | Phase 30 |
| `MIGTEST P23 TODAY K01…K07` | F36-like | The first run's fixtures, dated from 2026-12-03 (D-120) | Current-dated contracts | Extra, optional |

## 4. How to run
```powershell
sf apex run --file scripts/apex/phase23_catalog.apex --target-org cpq2rca              # catalog (idempotent)
sf apex run --file scripts/apex/phase23_seed_quotes.apex --target-org cpq2rca          # fixture quotes (idempotent)
migration-service\.venv\Scripts\python.exe scripts\phase23\seed_contracts.py           # lifecycle loop; re-run to continue
sf apex run --file scripts/apex/phase23_verify.apex --target-org cpq2rca               # -> "P23 VERIFY pass=… fail=0"
powershell -ExecutionPolicy Bypass -File scripts\phase23\Get-ContractProfile.ps1 -OutFile docs\phases\Phase-23-Contract-Profile.md
powershell -ExecutionPolicy Bypass -File scripts\phase23\Get-ContractProfile.ps1 -ContractId 800dN00000WjcjRQAR   # any contract
```
`seed_contracts.py --seed` runs the first two steps as well. Every script runs as the `cpq2rca` sf CLI user (an admin with a CPQ licence), never as the integration user. The lifecycle loop took about 31 min on 2026-12-03 (10:21–10:52) for 7 re-seeded and 5 remaining fixtures, 4 amendments and 1 renewal, because the CPQ calculator has to go one quote at a time (D-121). The profile script takes about 10 min for 19 contracts: each `sf` query call costs about 4–5 s.

## 5. Test cases

| Id | Test | Expected | Actual | ✅ |
|---|---|---|---|---|
| T23-1 | Catalog seed | 4 CPQ + 4 RCA products, PSMO, PBE, options, components; re-run adds nothing | `P23 CATALOG` created all; the RCA bundle accepted mixed Term Annual / One-Time components | ✅ |
| T23-2 | Contract dates follow the quote | Every historical fixture contract runs 2026-01-01 … 2026-12-31 | PASS after the redate step (D-119); K12's 6-month contract ends 2026-06-30; K11 2025-12-01 … 2026-11-30 | ✅ |
| T23-3 | First-release fixtures K01–K06 | Subscriptions, assets and quantities as in §3 | `phase23_verify`: all PASS | ✅ |
| T23-4 | One-time-only order (K03) | Order contracted, asset qty 2, no contract | As expected | ✅ |
| T23-5 | Line without contract link (K04) | `P-CPQ-ONE` line has `SBQQ__Contract__c` = null and an asset | As expected (D-118 case) | ✅ |
| T23-6 | Amendments K07–K10 | Amendment orders contracted on the dates in §3; quantities 15 / 7 / 5+2 / 0 | PASS. Orders #139 (+5, 250), #140 (−3, −150), #141 (net-new), #142 (Cancel −5, −166.65); revision links set | ✅ |
| T23-7 | Renewal K11 | K11 contract 2025-12-01 … 2026-11-30 qty 3; renewal contract from 2026-12-01 qty 3 | PASS. K11 #00000134 lists renewal quote Q-00697 as **excluded**; renewal contract #00000137 (order #143, Type Renewal) | ✅ |
| T23-8 | Shared order K12 | 1 order → 2 contracts | PASS. Order #138 → #00000135 (12 months) + #00000136 (6 months); the profile flags `SHARED_ORDER` on both | ✅ |
| T23-9 | Profile script on #00000100 | Same tree as the Phase 22 hand trace | 2 orders, 3 lines, 2 subscriptions, 1 asset, flag "D-118 line" | ✅ |
| T23-10 | No change outside the fixture account | Only `MIGTEST Phase 23` records and `MIG23-*` products created | All writes scoped by account and label | ✅ |

## 6. Findings (for Phases 24–30)
1. **CPQ dates a generated order TODAY**, not on the quote start date. The first run produced contracts from 2026-12-03 instead of 2026-01-01. The seeder now copies the quote-line effective dates onto the Draft order and its lines before activation, as a user would edit the order (D-119). For migration this means the **order and order-line dates** are the historical truth, not the quote dates. Phase 26 reads dates from `OrderItem`.
2. **One-time-only orders produce no contract** (K03). One-time products are only in a contract's scope when they sit on an order that also has the contract's subscriptions (K04, #00000100). This confirms that D-118 is needed. Assets alone stay out of scope.
3. **CPQ calculator bursts fail.** Inserting 12 quotes at once made 3 of the 4 `QueueableCalculatorService` jobs fail with "Something went wrong while processing the API call. Please try again later.". The `recalc` step re-saves the lines of one uncalculated quote at a time, and only while no calculation is running (D-121).
4. **Org duplicate rules** flag the fixture Account / Contact / Opportunity. The seed inserts them with `DuplicateRuleHeader.allowSave` (D-122).
5. **The antivirus blocked a PowerShell orchestrator** as "malicious content" (a false positive on an `sf` loop). The loop is in Python instead (D-122). The read-only profile script is not affected.
6. **CPQ amendments are created by CPQ's own "Platform Integration User"**, and contracts appear about 15–20 s after `SBQQ__Contracted__c`. Both run asynchronously, which is why the seeder polls.
7. **`Contract.SBQQ__Order__c` points to the latest order** on every amended fixture (K07 → #139, K08 → #140, K09 → #141, K10 → #142). This confirms Phase 22 R3: only `Contract.SBQQ__Quote__c` identifies the original.
8. **CPQ-created contracts stay `Draft`.** Every fixture contract is Draft; #00000100 is Activated only because a user activated it. Source status is therefore not an eligibility rule; the target RCA contract is activated by the migration (D-124).
9. **Amendment lines carry prorated prices, by month.** K07 +5 is priced at 50 for 6 of 12 months (total 250). K10's cancellation credits −5 × 33.33 = −166.65 for 4 months. RCA prorates by days (D-109). Phase 30 must decide how a replayed amendment reconciles to the CPQ amount (D-125).
10. **A cancellation** is an amendment line with `SBQQ__ContractAction__c = Cancel` and a negative quantity. The original subscription gets `SBQQ__TerminatedDate__c` = the day before the cancellation.
11. **A renewal line revises the previous contract's line.** Renewal order #143's line has `SBQQ__RevisedOrderProduct__c` pointing at K11's line (action `Renew`). Discovery must not follow `REVISES` out of the selected contract. For a renewal-origin contract, the `Renew` line is the initial sale (D-126).
12. **Order types** in this org are `New`, `Amendment` and `Renewal`; contract actions are `New`, `Quantity Increase`, `Quantity Decrease`, `Cancel` and `Renew`.

## 7. Cleanup
The fixtures are kept for Phases 24–30. Contracted CPQ data is not deleted automatically. To remove it later:
1. Turn CPQ triggers off.
2. Delete subscriptions and assets.
3. Delete the contracts.
4. Set the orders back to Draft and delete them.
5. Delete the quotes and opportunities.

All of these records are on account `MIGTEST Phase 23`.

## 8. Sign-off
- [x] Fixtures seeded through the real CPQ flow, tagged `MIGTEST P23`, isolated on one account
- [x] First-release fixtures verified
- [x] Amendment, renewal and shared-order fixtures verified (`P23 VERIFY pass=16 fail=0`)
- [x] Profile evidence generated: [Phase-23-Contract-Profile.md](Phase-23-Contract-Profile.md)
