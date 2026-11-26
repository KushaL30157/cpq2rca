# Phase 17: "Reprice Selected" button and status filters in the Migration Console, basic

| | |
|---|---|
| **Status** | ✅ Done (2026-11-26). Live: **MB-00024**, a Reprice batch started from the console, Completed in 5 s. Apex **22/22**; pytest offline **25/25** |
| **Builds on** | [Phase 16](Phase-16-Reprice-Status-E2E.md) (reprice status in the console, response-based success) and [Phase 15](Phase-15-Reprice-Implementation.md) (`POST /v1/reprices`) |
| **Decisions** | D-94…D-99 in [DECISIONS.md](../DECISIONS.md) |
| **Backlog** | Closes **B21** (custom reprice from the console) |

## 1. Goal
- A user can **reprice selected quotes from the Migration Console**, without the terminal script `Invoke-Reprice.ps1`.
- The quote list can be **filtered by Migration Status and Reprice Status**, so the right quotes are easy to find (for example, migrated quotes whose reprice failed).

## 2. Your decisions (2026-11-26)
| # | Question | Decision |
|---|---|---|
| 1 | Reprice an already-priced quote again? | **Yes: every selected quote is repriced**, priced or not (no opt-out) |
| 2 | What if some selected quotes can't be repriced? | **Reject the whole selection**, with an error that lists them (the same as Migrate Selected) |
| 3 | Filters? | **Migration Status + Reprice Status**, showing the **real picklist values**, plus **None** for blanks. No RCA Calc Status column or filter |
| 4 | How is a manual reprice tracked? | As a **Reprice batch**: a `Migration_Batch__c` with `Type__c = Reprice`. The selected jobs move into it |
| 5 | `Reprice_Status__c` had both "None" (filter) and "Not Run" (picklist). Keep both? | **No.** "Not Run" was never written, so it is **deactivated**; "None" stays |

## 3. How it works
```mermaid
flowchart LR
  U["Console: select quotes →<br/>Reprice Selected"] --> A["Apex startReprice<br/>all-or-nothing check"]
  A -->|any not migrated / running| E["Error toast:<br/>'n of m … cannot be repriced: …'"]
  A -->|all OK| B["New batch Type__c = Reprice<br/>jobs moved in, Reprice_Status__c = Queued"]
  B --> Q["MigrationRepriceQueueable<br/>POST callout:Migration_Service/v1/reprices<br/>{batchId, onlyUnpriced: false}"]
  Q -->|202| S["Python run_reprice (batch mode)<br/>Place Sales Transaction per quote"]
  Q -->|other / exception| F["Batch reprice: Completed With Errors<br/>jobs Failed: DISPATCH_FAILED"]
  S --> W["Batch + job reprice fields<br/>(console polls getBatchStatus)"]
```

**Eligibility.** All or nothing: one bad quote rejects the request, and nothing is changed.

| Selected CPQ quote | Result |
|---|---|
| No job, job not `Succeeded`, or `Succeeded` without an RCA quote | **Rejected:** "not migrated" |
| Job `Queued` / `Extracting` / `Validating` / `Transforming` / `Loading` | **Rejected:** "migration in progress" |
| Job `Reprice_Status__c` = `Queued` / `In Progress`, last modified < 30 min ago | **Rejected:** "reprice in progress" |
| The same, but last modified > 30 min ago (stuck, e.g. the service restarted) | Accepted |
| Migrated (priced or not) | **Accepted and repriced** |

- The error lists up to 20 quotes, sorted, with their reason, plus the total count, for example "Nothing was repriced. 1 of 3 selected quotes cannot be repriced: Q-00017: not migrated".
- Limit: 2000 quotes per request.

**The Reprice batch:**
- `Type__c = Reprice` and `Status__c = Completed`: there is no migration work, so the migration status is final at once.
- `Reprice_Status__c`: Not Started → (service) In Progress → Completed / Completed With Errors.
- `Requested_By__c`, `Submitted_At__c` and `Service_Request_Id__c` come from the 202 response; `Reprice_Started_At__c` / `Reprice_Completed_At__c` come from the service.
- The jobs **move** into it, like Retry Failed (D-18 / D-43), so their original migration batch's counts go down.
- A reprice never changes a job's migration `Status__c`.

**Filters** (`getFilterOptions`, cacheable):

| Filter | Options | Meaning |
|---|---|---|
| Migration Status | All, **None**, then the active `Migration_Job__c.Status__c` values: Queued, Extracting, Validating, Transforming, Loading, Succeeded, Failed | None = no job (never migrated) |
| Reprice Status | All, **None**, then the active `Reprice_Status__c` values: Queued, In Progress, Succeeded, Failed, Skipped | None = empty (never repriced, or no job) |

The values after All / None are read from the picklist definitions, so a new status appears in the dropdown without a code change.

## 4. What changed
| Area | Change |
|---|---|
| `Migration_Batch__c` | New `Type__c` picklist: **Migration** (default) / **Reprice**; on the layout; FLS in the 3 permission sets. Migrate Selected and Retry Failed now set `Type__c = Migration` explicitly |
| `Migration_Job__c.Reprice_Status__c` | Value **Not Run deactivated** (`isActive = false`): never written, and the same as an empty value |
| `Migration_Console_User` | Class access to `MigrationRepriceQueueable`. **Edit** (was read) on the batch reprice fields and on the job fields `Reprice_Status__c` / `Reprice_Error__c` / `Repriced_At__c` / `Reprice_Tracker_Id__c`, so the console user's request can set Queued and record dispatch failures. Edit on `Type__c` |
| [MigrationConsoleController.cls](../../force-app/main/default/classes/MigrationConsoleController.cls) | `getQuotes(statusFilter, accountId, migrationFilter, repriceFilter)` with All / None / exact-value matching; new `getFilterOptions()`; new `startReprice(cpqQuoteIds)`; `getBatchStatus` returns `Type__c` |
| New [MigrationRepriceQueueable.cls](../../force-app/main/default/classes/MigrationRepriceQueueable.cls) | `POST callout:Migration_Service/v1/reprices` `{"batchId", "onlyUnpriced": false}`, 20 s timeout. **202** → `Submitted_At__c`, `Service_Request_Id__c`, `Dispatch_Response__c`. **Anything else / exception** → batch `Reprice_Status__c = Completed With Errors` + `Reprice_Completed_At__c` + `Dispatch_Response__c`; jobs `Failed`, `Reprice_Error__c = "DISPATCH_FAILED: <status> <body>"` |
| LWC [migrationConsole](../../force-app/main/default/lwc/migrationConsole/) | **Reprice Selected** button; the two filter comboboxes and "*n* quotes shown, *m* selected"; a filter change clears the selection; for a Reprice batch, the panel title "Reprice batch MB-…", no migration bar, the reprice bar "*n* repriced, *n* failed of *n* selected", and "Reprice mm:ss"; polling also waits while the batch reprice status is `Not Started` (up to ~2 min) |
| Python | **No code change.** `/v1/reprices` batch mode with `onlyUnpriced=false` already does everything; a new test covers it |

## 5. Tests
| # | Test | Result |
|---|---|---|
| U1 | Apex `MigrationRepriceTest` (new, 9 tests): all eligible → Reprice batch, jobs moved + Queued, 202 stored; 1 not migrated → whole selection rejected, nothing created; running reprice / running migration rejected; stuck reprice allowed; dispatch 500 and callout exception → Completed With Errors + `DISPATCH_FAILED`; empty selection; the filters (All / None / values / combined); filter options = the picklist values | ✅ |
| U2 | Apex `MigrationConsoleControllerTest` + `MigrationDispatchQueueableTest` (regression; filter values updated to Succeeded / None) | ✅ **22/22** in total. Coverage: controller **100 %**, `MigrationRepriceQueueable` **95 %** |
| U3 | pytest offline: `onlyUnpriced=false` on a batch reprices priced jobs too | ✅ **25/25** |
| L1 | **Live: Reprice Selected from the console** (your run) | ✅ **MB-00024** (`a1MdN000007qXiDUAU`): `Type = Reprice`, 1 quote; created 13:29:08 → submitted 13:29:09 (service request `f62ebf95…`) → reprice 13:29:09 → 13:29:14 Completed (API 2.6 s); job `Succeeded`, quote `CompletedWithTax` |
| L2 | Live: filters show the picklist values; "Not Run" gone after the deactivation | ✅ checked by you in the console; `filterOptionsComeFromThePicklists` passes against the org |
| L3 | Live: rejected selection (a not-migrated quote in the selection) | Not run live. Covered by U1 (`oneUnmigratedQuoteRejectsTheWholeSelection`) |
| L4 | Live: dispatch failure (service down) | Not run live. Covered by U1 (`dispatchFailureFailsTheReprice`, `calloutExceptionFailsTheReprice`) |

## 6. Limits / later
- **Jobs move out of their migration batch** on a manual reprice (decision 4). The migration batch keeps its own reprice fields, but its job counts drop. The job's history across batches is not kept.
- **No timing per quote:** the Reprice batch stores start and end; per-job `Repriced_At__c` only.
- **No retry:** a failed reprice is repriced again by selecting it (Reprice Status = Failed) and clicking Reprice Selected.
- `Invoke-Reprice.ps1` / `POST /v1/reprices` with job ids stay available for terminal use, but are no longer needed in normal work.
- Logging (B24) and stable hosting (B14) are still open.
