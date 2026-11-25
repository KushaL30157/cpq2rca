# Phase 5: Apex Controller (basic)

| | |
|---|---|
| **Status** | ✅ Done (2026-11-24); basic version |
| **Target org** | `cpq2rca` (`00DdN000012SXAg`) |
| **Depends on** | Phases 2, 3 |
| **Deploy** | `0AfdN00000KOz3eSAD` (55/55, together with Phase 6) |
| **Decisions** | D-39, D-40, D-42, D-43 in [DECISIONS.md](../DECISIONS.md) |

## 1. Goal
The server side of the Migration Console LWC (Phase 7): list CPQ quotes, start a migration, poll its status, retry failures, and delete a migrated quote. It is **deliberately simple**, and it will be extended later.

## 2. Scope
- **In:** [MigrationConsoleController.cls](../../force-app/main/default/classes/MigrationConsoleController.cls) and [MigrationConsoleControllerTest.cls](../../force-app/main/default/classes/MigrationConsoleControllerTest.cls).
- **Out (backlog):** the eligibility service / §2 checks (D-39). Until it exists, every quote is returned as eligible, and the worker rejects bad ones.

## 3. Methods (`with sharing`)
| Method | Behaviour |
|---|---|
| `getQuotes(statusFilter, accountId, migrationFilter)`, cacheable | Up to 200 `SBQQ__Quote__c` with Type = Quote, filtered by status and account. Joins the job by `Idempotency_Key__c`. Returns `QuoteRow` {id, name, accountName, status, netAmount, lineCount, **eligible = true**, ineligibleReason = null, migrationStatus, rcaQuoteId}. `migrationFilter`: `Pending` (no Succeeded job), `Migrated`, or `All`/blank |
| `startMigration(List<Id>)` | Rejects 0 or more than 2000 Ids. Rejects quotes whose job is Queued…Loading or Succeeded. Inserts 1 batch (Draft, `Requested_By__c`). New quote → new job (Queued, Attempt 1). **Failed job → the same record moves to the new batch**, Queued, Attempt + 1, errors cleared. Enqueues the dispatch and returns the batch Id |
| `getBatchStatus(batchId)` | The batch (status, roll-up counts, timestamps, request id, response) plus its jobs. Not cacheable, because it is polled |
| `retryFailed(batchId)` | Moves the batch's Failed jobs into a new batch (Attempt + 1) and dispatches it. Errors if nothing has failed. The old batch is left empty (D-43) |
| `deleteMigratedQuote(rcaQuoteId)` | CRUD check (`isDeletable`), then the job → `Failed / DELETED_BY_USER` with `RCA_Quote__c` cleared, then the RCA Quote is deleted |

Errors are thrown as `AuraHandledException` with a readable message (`setMessage`), so the LWC can show them in a toast.

Access: class access was added to `Migration_Console_User`.

## 4. Test cases
`MigrationConsoleControllerTest`: 8 tests, **all pass**. Coverage of **`MigrationConsoleController` is 100 % (104/104)** (run `707dN00000bfdpv`).

| Test | Proves |
|---|---|
| `getQuotesReturnsRowsAndFilters` | Rows, `eligible = true`, account name, the status filter, and the Pending/Migrated filters |
| `startMigrationCreatesBatchJobsAndDispatches` | Batch + 2 jobs (Queued, Attempt 1); with a 202 mock → Submitted, request id stored, roll-up 2 |
| `startMigrationRejectsActiveOrMigratedQuotes` | A second start for the same quotes → "Already queued or migrated…"; still only 1 batch |
| `startMigrationValidatesInput` | Empty list → error; 2001 Ids → "at most 2000" |
| `startMigrationReusesFailedJob` | A Failed job is reused (same record), Attempt 2, error cleared, no duplicate |
| `retryFailedMovesFailedJobsToNewBatch` | New batch, same job, Attempt 2, Submitted |
| `retryFailedWithNothingToRetry` | Error message |
| `deleteMigratedQuoteResetsJob` | RCA quote deleted; job `Failed / DELETED_BY_USER`, `RCA_Quote__c` null; second delete → "RCA quote not found" |

**Manual end-to-end check (real org, real Named Credential):** see [Phase 6 §4](Phase-06-Dispatch-Queueable.md#4-test-cases).

```powershell
sf apex run test --class-names MigrationConsoleControllerTest --class-names MigrationDispatchQueueableTest --code-coverage --result-format human --wait 20 --target-org cpq2rca
```

## 5. Known limitations (basic version)
- No eligibility checks (D-39).
- `getQuotes` applies the Pending/Migrated filter after the 200-row limit.
- The quote Ids passed to `startMigration` are not checked to be CPQ quotes; a wrong Id fails on the `CPQ_Quote__c` lookup.

## 6. Rollback
`sf project delete source --metadata "ApexClass:MigrationConsoleController" --metadata "ApexClass:MigrationConsoleControllerTest" --target-org cpq2rca`. Remove the class access from `Migration_Console_User` first.

## 7. Sign-off
- [x] Tests pass with ≥ 85 % coverage
- [x] Kept simple, as you asked; the backlog item is recorded (D-39)
