# Phase 16: Reprice status in the console, response-based success (sync + async), 500-quote end-to-end

| | |
|---|---|
| **Status** | ✅ Done (2026-11-26). **MB-00023: 500/500 migrated + 500/500 repriced in 8 min 49 s**, started from the console with **Migrate Selected** |
| **Builds on** | [Phase 15](Phase-15-Reprice-Implementation.md) (reprice after each batch, `POST /v1/reprices`) |
| **Decisions** | D-89…D-93 in [DECISIONS.md](../DECISIONS.md) (they supersede D-85 and D-87) |

## 1. Your decisions (2026-11-26)
- See the **reprice status like the migration status** in the console.
- Run the **whole process from the LWC** (Migrate Selected → migrate → reprice) for 500 quotes and measure it.
- **No Opportunity grouping:** every quote is repriced independently, 5 in parallel.
- **Success comes from the API response:**
  - `isSuccess: true` + no `errorResponse` → success
  - only for an **async** response (tracker) do we keep checking, until the tracker finishes
  - **no retry**
- **Logging** (Python / Salesforce): deferred, left as it is for now.
- **What `Invoke-Reprice.ps1` is for:** not part of the normal flow. It is a terminal shortcut to `POST /v1/reprices` for re-runs, or for quotes migrated before Phase 15. A console button for it is later work (custom reprice).

## 2. What changed
| Area | Change |
|---|---|
| `Migration_Batch__c` | `Reprice_Status__c` (Not Started / In Progress / Completed / Completed With Errors / Skipped), `Reprice_Started_At__c`, `Reprice_Completed_At__c`, roll-ups `Repriced_Jobs__c` / `Reprice_Failed_Jobs__c`; layout section "Reprice"; FLS in the 3 permission sets |
| `Migration_Job__c` | `Reprice_Status__c` gets **In Progress** (async running); new `Reprice_Tracker_Id__c` (the async `AsyncOperationTracker` Id); layout + FLS |
| Controller | `getQuotes` up to 2000 quotes (was 200); `repriceStatus` per row; `getBatchStatus` returns the reprice fields; re-queue / delete clears the old reprice result; Apex tests extended |
| LWC `migrationConsole` | **Reprice Status** column (quotes and jobs), **Reprice Error** (jobs); a second progress bar "Reprice: {status} (n repriced, n failed of n migrated)"; the line "Migration mm:ss \| Reprice mm:ss \| Total mm:ss"; **polling continues until the reprice is final** |
| [app/sf/rca.py](../../migration-service/app/sf/rca.py) | `parse_response`: sync success / async (tracker) / failure (table below); `find_tracker` |
| [app/migration/reprice.py](../../migration-service/app/migration/reprice.py) | No Opportunity grouping; **no quote status check, no re-run**; async trackers polled together on `AsyncOperationTracker` |
| [app/workers/tasks.py](../../migration-service/app/workers/tasks.py) | Writes the batch reprice fields. Each job's final result is written as soon as it arrives, in groups of 25 (moving progress bar); async jobs are written `In Progress` + tracker Id |
| Config | `REPRICE_POLL_S=5`, `REPRICE_ASYNC_TIMEOUT_S=600` (the async path only) |
| [scripts/apex/phase16_reset_volume.apex](../../scripts/apex/phase16_reset_volume.apex) | Removes the 500 RCA volume quotes (in slices of 100) and their batches and jobs; keeps the CPQ quotes, so they can be migrated again from the console |

### 2.1 How one reprice call is judged (D-90)
| Response | Job result |
|---|---|
| HTTP 2xx, `isSuccess: true`, `errorResponse` empty, no tracker reference | **Succeeded** at once (sync) |
| The same + an `AsyncOperationTracker` reference (URL `…/sobjects/AsyncOperationTracker/<Id>` or a `16P…` Id) | **In Progress** → tracker polled every 5 s: `Completed` → Succeeded; `CompletedWithFailures` / `Failure` → Failed (with the tracker `Response`); still running after 600 s → Failed `ASYNC_TIMEOUT` |
| `isSuccess` false, errors, HTTP 4xx/5xx, 60 s timeout, network error | **Failed**, `Reprice_Error__c` = `HTTP <status>: <errorCode>: <message>`. No retry |

## 3. Runs
### 3.1 MB-00022: first 500-quote run, with the old quote check (D-87)
- **Migration:** 500/500 in 4 min 34 s.
- **Reprice:** 7 min 12 s, 497 Succeeded, **3 Failed (false)**: Q-00209, Q-00056, Q-00059.
- **Cause:**
  - the calls had succeeded, but at the extra SOQL check those quotes were still `TaxCalculationWaiting`
  - the re-run restarted the tax step
  - seconds later all 3 were `CompletedWithTax`
- **Fixed:** the check was removed (D-90), and the 3 job records were corrected to Succeeded.
- 1 of the 503 calls returned HTTP 400; its text was not logged then. Failed calls are now logged, and their error is stored on the job.

### 3.2 A16-1: can the reprice go async? (live, as the integration user)
| Test quote (MIGTEST Account, P-RCA-ONE lines) | Response | Tracker created? | Quote after |
|---|---|---|---|
| 300 lines | HTTP 201 in 4.0 s, `isSuccess: true` | no | `TaxCalculationInProcess` → `CompletedWithTax` within 5 s |
| 1000 lines (the API limit) | HTTP 201 in 9.1 s, `isSuccess: true` | no | `TaxCalculationWaiting` → `CompletedWithTax` within 10 s |

- **Async can't be triggered in this org:** `enableLargeTransaction = false` and `enableLargeTransactionPricing = false`.
- So the async path is built and covered by offline tests. The response key of the tracker is still unconfirmed, so the code accepts any tracker URL or `16P` Id (D-92).
- Both test quotes were deleted.

### 3.3 MB-00023: end-to-end from the console (the final result)
**Setup:**
- `phase16_reset_volume.apex` → 0 RCA volume quotes, 0 jobs
- you selected the 500 "MIGTEST Volume Account" quotes and clicked **Migrate Selected**

| Step | Start → end (UTC) | Time |
|---|---|---|
| Batch created → submitted to the service | 12:39:35 → 12:39:37 | 2 s |
| Migration (3 chunks: 200 / 200 / 100) | 12:39:37 → 12:42:20 | **2 min 43 s** |
| Reprice (500 calls, 5 in parallel) | 12:42:20 → 12:48:26 | **6 min 06 s** (~3.6 s per call, ~0.73 s per quote overall) |
| **Total: Migrate Selected → everything priced** | | **8 min 49 s** |

**Results:**
- jobs: **500 Succeeded / 500 reprice Succeeded**, 0 failed
- batch: `Completed`, reprice `Completed`, roll-ups 500 / 0
- 500 × **HTTP 201**, all synchronous, no trackers
- quotes: **500 / 500 `CompletedWithTax`**, so no Refresh banner (you checked in the UI)
- prices: Σ RCA `Subtotal` = **926,000** = Σ CPQ `SBQQ__NetAmount__c` (926,000); tax 92,600 (mock tax 10 %)

The migration was faster than in MB-00022 (2:43 vs 4:34). That comes from Bulk API queue times varying between runs (D-58 / B8), not from a code change.

## 4. Tests
- pytest offline **24/24**. The new tests cover: the success rule; the 400 text; async detection from a URL and from an Id; tracker Completed / Failure / timeout / not readable; no retry; 5 in parallel; the batch fields; the skip rules.
- Apex: controller + dispatch **13/13** in the deploy (the getQuotes reprice status, the roll-ups, requeue clearing the reprice result).

## 5. Limits / later
- **No retry:** failed reprices are re-run with `Invoke-Reprice.ps1 -BatchId …` or `-AllUnpriced` (later a console button: custom reprice).
- **The async path is untested live:** the tracker key is still to be confirmed on an org where large-transaction pricing is on.
- **Logging:** a proper Python log (structured, rotated) and Salesforce-side logging were deferred by you.
- **Tunnel:** the Cloudflare quick tunnel dropped twice today (local DNS timeouts). Each time it needs `Stop/Start-LocalService.ps1` + `Set-ServiceEndpoint.ps1`; stable hosting is B14.
