# Phase 12: End-to-End Acceptance (spec §11), basic

| | |
|---|---|
| **Status** | ✅ Done (2026-11-25). Every in-scope §11 check passed live against cpq2rca; the deviations and skips are listed in §3 |
| **Path tested** | Salesforce (Apex controller → Queueable → Named Credential) → Cloudflare tunnel → Python service (FastAPI → pipeline) → Bulk API 2.0 / REST → back into Salesforce |
| **Decisions** | D-62…D-66 in [DECISIONS.md](../DECISIONS.md) |

## 1. Pre-check
- **Your own testing since Phase 11:** you re-seeded the MIGTEST quotes. They are now Q-00016…Q-00020, and that re-seed removed the earlier RCA quote and jobs, as designed.
- **Re-seed step skipped:** the post-calc step had not been run after that re-seed (Q3 had `Ordered = false`). I ran it, and `phase4_verify.apex` returned **ALL PASS** before testing.
- **Your extra batch:** MB-00013 (your run of the org's original "Workdays" quote) correctly failed with `PRODUCT_NOT_MAPPED`.

## 2. Results
| # | §11 acceptance item | Evidence | Result |
|---|---|---|---|
| E1 | Migrating Q1: batch Submitted → Completed; 1 RCA Quote with `Legacy_Quote__c = Q1.Id` and `IsMigrated__c = true`; 2 QLIs per §6.3; the job shows its Bulk job ids | **MB-00014** (5 quotes, 64 s): job MJ-000014 Succeeded, 2 → 2 lines, RCA Quote "Quote for MIGTEST Account - Q-00016". The line values were verified field by field in Phase 11 and are unchanged | ✅ |
| E2 | Migrating Q1 again is rejected | `startMigration` rejects it ("Already queued or migrated"); no new batch, still 1 quote (Phase 11; D-60 for how it surfaces in anonymous Apex) | ✅ |
| E3 | After deleting the RCA quote, migrating again creates exactly one quote | [phase12_delete_q1.apex](../../scripts/apex/phase12_delete_q1.apex) → `deleteMigratedQuote`: MJ-000014 → `Failed / DELETED_BY_USER` ("RCA quote 0Q0dN000003LcWnSAK deleted by Dipti Kalaria…"), 0 active quotes. The re-migration is E4 | ✅ |
| E4 | Python service down → `Dispatch Failed`; "Retry Failed" works once the service is back | API stopped (tunnel kept up) → **MB-00015 Dispatch Failed** (`502` from the tunnel), job `DISPATCH_FAILED` attempt 2 → API restarted → `retryFailed` → **MB-00016 Completed**, MJ-000014 **Succeeded attempt 3**, new RCA Quote `0Q0dN000003Lca1SAC`. **Exactly 1 active RCA quote** for the Q1 key; the deleted copy in the Recycle Bin does not block (D-20) | ✅ |
| E5 | Q2 → `PRODUCT_NOT_MAPPED` with the product name; Q3/Q4 show their reason; Q5 → `SF_LOAD_ERROR` + compensation | MB-00014: Q2 `PRODUCT_NOT_MAPPED` ("Product 'P-CPQ-UNMAPPED' …"); Q3 `ALREADY_ORDERED`; Q4 `MULTI_YEAR`; Q5 `SF_LOAD_ERROR` (validation rule) → its RCA quote deleted, 0 active | ✅, with a **deviation**: Q3/Q4 can still be *selected* in the console and are rejected by the worker (D-39) |
| E6 | A batch of many eligible quotes completes in chunks with no duplicates | **25 quotes** (D-62) on the separate "MIGTEST Volume Account" (D-63), priced by CPQ, `CHUNK_SIZE = 10` (D-64) → **MB-00017 Completed: 25/25 Succeeded**, 3 chunks (10 / 10 / 5, 3 distinct `Worker_Trace_Id__c`), 25 RCA quotes all `IsMigrated__c = true`, 50 lines, **0 duplicate** `Legacy_Quote__c` / `Legacy_Quote_Line__c`, **132 s** from batch creation to Completed. The volume data was then removed with [phase12_cleanup_volume.apex](../../scripts/apex/phase12_cleanup_volume.apex) | ✅ (25, not 500) |
| E6b | **500 eligible quotes** (load test, 2026-11-25, D-67) | See §2.1 below: **MB-00020 Completed, 500/500 Succeeded in 200 s**, 0 duplicates | ✅ |
| E7 | The LWC shows live progress and a toast on every server error | Checked manually in Phase 7 (M7-1/3/4) | ✅ (manual, basic) |
| E8 | Regression suites | Apex **15/15** (coverage: controller 100 %, Queueable 97 %); pytest offline **9/9**; pytest live **3/3** | ✅ |

### 2.1 E6b: 500-quote load test (MB-00020)
**Setup:**
- "MIGTEST Volume Account".
- 500 CPQ quotes, each with 2 lines (P-CPQ-SUB, quantities 1–25 cycling and never 13, plus P-CPQ-ONE).
- Priced by the CPQ calculator; the total net is **926,000** on both the quotes and the 1000 lines.
- `CHUNK_SIZE = 200`, the default.
- Local service behind a Cloudflare quick tunnel.

| Step | Time |
|---|---|
| Seed: 10 slices × 50 quotes (`Seed-Volume.ps1`) | 65.5 s (5.7–9.1 s per slice) |
| CPQ calculator, 500/500 calculated | ≤ 18 s after the seed (first poll) |
| Batch created → Submitted (Queueable dispatch) | 2 s |
| Chunk 1: 200 quotes / 400 lines | 51 s (extract 28 s, then validate, transform and load) |
| Chunk 2: 200 quotes / 400 lines | 84 s (extract 53 s, the slowest, from Bulk query queueing) |
| Chunk 3: 100 quotes / 200 lines | 55 s (extract 26 s) |
| **Total: batch created → Completed** | **200 s (3.3 min), ~150 quotes/min** |

**Integrity:**
- 500 CPQ quotes / 1000 lines → **500 RCA quotes** (all `IsMigrated__c = true`) and **1000 QLIs**.
- **0** duplicate `Legacy_Quote__c` / `Legacy_Quote_Line__c`.
- 0 failed jobs; 3 distinct `Worker_Trace_Id__c`.

**Compared with 25 quotes (E6, CHUNK_SIZE 10, 3 chunks):** 25 took 132 s, and 500 take 200 s at chunk size 200.
- A chunk costs ~50–85 s whatever its size (100 or 200 quotes). So most of the time is fixed per-chunk overhead, not per-quote work.
- The largest part is the 7 Bulk API query jobs, which run **one after another** (D-58).
- Next speed-ups, by expected gain:
  1. Concurrent extract queries (B8).
  2. Processing chunks in parallel (Celery, B5).
  3. A larger `CHUNK_SIZE`.

**Re-run:** see [How-To §8](../How-To.md).

**Left in the org:**
- MB-00020 and the 500 volume quotes are kept for your review.
- Remove them with `phase12_cleanup_volume.apex`.

**Left in the org for your review (from the original run):**
- MIGTEST Q1–Q5 (Q-00016…20)
- batches MB-00014 / MB-00016
- RCA Quote `0Q0dN000003Lca1SAC` "Quote for MIGTEST Account - Q-00016"

## 3. Not covered / deviations (kept for the future)
| §11 / spec item | Status | Why |
|---|---|---|
| Q3/Q4 *cannot be selected* in the console | Deviation | There is no eligibility check in the console yet (D-39); the worker rejects them instead |
| 500 eligible quotes | ✅ Done later (E6b, D-67) | First reduced to 25 (D-62) |
| Kill a worker mid-chunk, then restart → work completes | Not tested | There is no separate worker process (BackgroundTasks, D-47); this needs Celery with `acks_late` |
| Toast on *every* server error | Partly | The core paths were checked manually; there are no Jest tests (D-45) |

See [Project-Summary.md](../Project-Summary.md) for the whole backlog.

## 4. New scripts
| Script | Purpose |
|---|---|
| `scripts/apex/phase12_delete_q1.apex` | E3: delete Q1's RCA quote through the controller |
| `scripts/apex/phase12_seed_volume.apex` | E6: 25 CPQ-calculated quotes on "MIGTEST Volume Account" (idempotent). `START` / `COUNT` / `RESET` settings allow slicing |
| `scripts/phase12/Seed-Volume.ps1` | E6b: seeds N quotes in slices (default 500 / 50), then waits for the CPQ calculator |
| `scripts/phase12/Get-VolumeTiming.ps1` | E6b: read-only report of wall time, per-chunk time, and integrity / duplicate checks for a batch |
| `scripts/apex/phase12_migrate_volume.apex` | E6: migrate them in one batch |
| `scripts/apex/phase12_cleanup_volume.apex` | E6: remove all the volume data (never touches MIGTEST Account) |
