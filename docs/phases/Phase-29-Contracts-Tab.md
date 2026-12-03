# Phase 29 — Contracts tab in the Migration Console (first release complete)

| | |
|---|---|
| Status | ✅ Built and deployed (2026-12-03). Operator click-through in the browser pending (§3) |
| Depends on | Phase 25 Apex (`ContractMigrationController`), Phases 26–28 pipeline |
| Bundles | Already done in Phases 26–28 (K05 mixed bundle, K06 nested bundle with a zero-price component) |

## 1. What changed
- **`migrationConsole`** now has a `lightning-tabset`:
  - **Quotes tab:** the existing quote UI. Same grid, filters, Migrate / Reprice / Retry, batch panel and JavaScript. The three buttons moved from the card header into the tab, so they don't show on the Contracts tab.
  - **Contracts tab:** the new `contractMigrationPanel`.
- **`contractMigrationPanel`** (new, not exposed on its own):
  - **List:** CPQ contracts with number, account, start and end, status, Migration Status, Stage, Reason (error code) and an RCA contract link. The Migration Status filter (All / None / statuses) reuses `getFilterOptions`.
  - **Migrate Selected:** at most 20 contracts (enforced by the grid and by Apex). Then the batch panel shows status, succeeded / failed / total, a progress bar and elapsed time, and the job grid shows stage, reason, message, RCA contract link, asset count and attempt.
  - **Retry Failed:** shown when the finished batch has failures (`retryContractFailed`).
  - **Polling:** every 5 s until the batch is terminal. Never waits for a reprice. Polls don't overlap, responses from an older batch are ignored, and polling stops when the tab's component is removed.
- **No Jest:** no Node.js locally (D-45). The deploy compiles both components, and the Apex behind them is covered by the 34 Apex tests.

## 2. How to use
Open the Migration Console app page, then the **Contracts** tab. Select CPQ contracts and press **Migrate Selected**:
- **Blocked contracts** end Failed with a reason, and nothing is written. The reasons are `HAS_AMENDMENTS`, `SHARED_ORDER`, `RENEWAL_ORIGIN_NOT_SUPPORTED`, `MDQ_NOT_SUPPORTED`, `EVERGREEN_NOT_SUPPORTED`, `PARTIAL_TERM_NOT_SUPPORTED` and `UNMAPPED_*`.
- **Migrated contracts** show Succeeded / Done with a link to the new RCA contract.
- A migrated contract can't be started again.

The service must be running with `CONTRACT_MIGRATION_ENABLED=true`, with the Named Credential pointing at the current tunnel (`scripts/phase8`).

## 3. Operator acceptance (to do in the browser)

| Check | Suggested data | Expected |
|---|---|---|
| Quotes tab unchanged | Any quote | Migrate / Reprice / Retry, filters and batch panel behave as before |
| Contracts tab migrates | `MIGTEST P23 TODAY` contracts #00000119–#00000123 (current-dated K01, K06, K02, K04, K05 copies; not migrated yet) | Succeeded, an RCA contract link, assets = number of lines |
| Blocked contract shows its reason | #00000136 (K12, 6-month part) or #00000132 (K09) | Failed, `SHARED_ORDER` / `HAS_AMENDMENTS`, no RCA records |
| Already migrated is refused | #00000128 (K01) | Error toast "Nothing was started. #00000128: already migrated" |
| Retry | Any failed batch | A new batch with attempt + 1 |

## 4. CPQ and RCA contract views (29b, 2026-12-03)
**Why:**
- Every contract opened the same RCA-oriented page. In the Revenue Cloud app that's `RLM_Contract_Record_Page`; the org default is `Contract_Record_Page2`.
- Its *Managed Assets* viewer reads RCA `AssetContractRelationship` rows. RCA creates those for RCA contracts, so RCA assets showed. CPQ never creates them, so CPQ contracts always looked empty.
- CPQ data hangs off the contract differently:
  - subscriptions and contracted order lines point to the contract;
  - CPQ orders have no `ContractId`;
  - one-time assets have no contract link.

**What was built (D-134):**

| Piece | CPQ contract | RCA contract |
|---|---|---|
| Record type | `CPQ_Contract`: has `SBQQ__Quote__c` and is not a migration target | `RCA_Contract`: everything else, including migrated RCA contracts |
| Page layout | **CPQ Contract View**: the CPQ layout plus a *Migration to RCA* section (`Migrated_To_RCA_Contract__c`). Related lists: Subscriptions, Order Products, Amendment Quotes, Renewal and Amendment Opportunities, Contracted Prices, Contract Migration Jobs | **RCA Contract View**: the RLM layout without CPQ Subscriptions, plus *Migrated from CPQ* (`Legacy_CPQ_Contract__c`). Related lists: Managed Assets, pricing, Quotes, Orders, usage, Migrated From CPQ Contracts, Contract Migration Jobs |
| Lightning page | **CPQ Contract Record Page**: Related / Details / Activity tabs driven by the CPQ layout, with no RCA asset viewer | **RCA Contract Record Page**: the RLM page (Managed Assets, Orders, Quotes and so on), a *Migrated from CPQ* field section, and a **Migration & All Related** tab driven by the RCA layout |
| Assignment | Per record type, for System Administrator and RLM Sales Representative, in the Revenue Cloud, Sales, Salesforce Contracts and Revenue Cloud Operations Console apps (desktop) | same |

- **Automatic typing:** `ContractRecordTypeTrigger` / `ContractRecordType` set the record type on every insert and update, so CPQ contracting and the migration's RCA contracts are typed automatically. `ContractRecordTypeTest` covers it.
- **Backfill:** all 41 contracts updated, with CPQ triggers off: 20 CPQ, 21 RCA. Apex tests 35/35.
- **Regenerating:** `scripts/phase29/build_contract_views.py` builds the record types, layouts, pages, profile and app files from the org's own retrieved layouts, pages and apps.
- **Standard related lists only (your decision):** CPQ orders and one-time CPQ assets have no link to the contract, so they don't appear on the CPQ view. Their trail is the Order Products list and the original quote.
- **Fix (same day):** in apps without their own assignment (for example *Product Catalog Management*), contracts still opened the old org-default page `Contract_Record_Page2`, which shows Managed Assets only. The org default for desktop and mobile is now **`Contract_Unified_Record_Page`**: Related and Details tabs (layout-driven, so the CPQ layout shows for CPQ contracts and the RCA layout for RCA ones), a Managed Assets tab, and an Activity sidebar. `objects/Contract/Contract.object-meta.xml` keeps all 39 existing Contract overrides; only the two default View entries changed.
