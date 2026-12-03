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
