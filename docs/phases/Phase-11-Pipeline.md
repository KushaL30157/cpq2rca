# Phase 11: Pipeline (extract → validate → transform → load A–D → callback), basic

| | |
|---|---|
| **Status** | ✅ Done (2026-11-25): **basic, positive flow**; the end-to-end run against cpq2rca matched every expected outcome |
| **Code** | [extract.py](../../migration-service/app/migration/extract.py), [load.py](../../migration-service/app/migration/load.py), [status.py](../../migration-service/app/migration/status.py), [workers/tasks.py](../../migration-service/app/workers/tasks.py), and `query()` in [sf/rest.py](../../migration-service/app/sf/rest.py) |
| **Decisions** | D-58…D-61 in [DECISIONS.md](../DECISIONS.md) |

## 1. What was built
`migrate_chunk(batch_id, chunk_id, jobs)` runs inside the FastAPI background task (D-47):

| Step | Behaviour |
|---|---|
| Start | Batch → `In Progress`; jobs → `Extracting` with `Started_At__c` and `Worker_Trace_Id__c` (= chunk id) |
| 1. EXTRACT | 7 Bulk API 2.0 queries, **one after another** (D-58): (a) quotes, (b) lines, (c) existing RCA quotes, (d) Product2 by legacy link or name, (e) PBEs, (f) PSMOs, (g) the std pricebook → `Catalog` |
| 2. VALIDATE | Jobs → `Validating`; `validate_quote` (Phase 10). Failures → `Failed` with the first code and every error, finalized immediately |
| 3. TRANSFORM | Jobs → `Transforming`; `transform_quote` + the snapshot |
| 4. LOAD | Jobs → `Loading`. **A:** upsert Quote on `Legacy_Quote__c`. **B:** upsert QLI on `Legacy_Quote_Line__c` (only for quotes that loaded in A). **C:** Bulk delete of quotes with any failed/unprocessed line (`COMPENSATION_FAILED` if the delete fails). **D:** update `IsMigrated__c = true` |
| 5. CALLBACK | sObject Collections PATCH. Success → `Succeeded`, `RCA_Quote__c`, `Migrated_Line_Count__c`. Failure → `Failed` + code + messages. All jobs get `Source_Line_Count__c`, `Bulk_Job_Ids__c` (query + ingest ids), `Mapping_Snapshot__c` and `Completed_At__c` |
| End | `finish_batch`: all jobs terminal → `Completed` / `Completed With Errors` + `Completed_At__c` |
| Errors | Any unexpected exception → every still-open job in the chunk → `Failed / UNEXPECTED` with the exception text (D-59; no retries yet) |

Other changes:
- The integration user got FLS on `SBQQ__Quote__c.SBQQ__SubscriptionTerm__c`, which D-54 needs (deploy `0AfdN00000KPQztSAH`).
- The offline gateway test now stubs `run_batch`, so `pytest` never calls the org.
- New: [scripts/phase8/Restart-LocalApi.ps1](../../scripts/phase8/Restart-LocalApi.ps1) restarts only uvicorn, so the tunnel URL is kept.
- New: [scripts/apex/phase11_migrate_q1_q5.apex](../../scripts/apex/phase11_migrate_q1_q5.apex).

## 2. End-to-end result (2026-11-25, batch **MB-00010**, request `229d9049-…`)
Path: anonymous Apex `startMigration(Q1–Q5)` → Queueable → Named Credential → Cloudflare tunnel → service → Bulk API → callback.

| Quote | Job | Result | ✅ |
|---|---|---|---|
| **Q1** | MJ-000008 | **Succeeded.** RCA Quote `0Q0dN000003LbxJSAS` "Quote for MIGTEST Account - Q-00006", `IsMigrated__c = true`, USD, std pricebook, Net 30, BillingName "MIGTEST Q1", Email set, `Migration_Job__c` = MJ-000008, no `Adjustment__c`. Lines 2 → 2: **P-RCA-SUB** (PSM Term Annual from the PBE) Qty 5, UnitPrice 90, Final 90, CPQ Discount 10, std Discount 0, 2026-12-01 → **2027-11-30**, Annual / Anniversary / 12; **P-RCA-ONE** (One-Time) Qty 1, 500, no billing fields. `Bulk_Job_Ids__c` has 11 ids; snapshot 1,694 characters | ✅ |
| **Q2** | MJ-000007 (attempt 2, reused) | `Failed / PRODUCT_NOT_MAPPED`: "Product 'P-CPQ-UNMAPPED': no RCA product … [line a0vdN00000CCUl2QAH]"; no RCA quote | ✅ |
| **Q3** | MJ-000009 | `Failed / ALREADY_ORDERED` | ✅ |
| **Q4** | MJ-000010 | `Failed / MULTI_YEAR` [segment-2 line] | ✅ |
| **Q5** | MJ-000011 | `Failed / SF_LOAD_ERROR`: "Line a0vdN00000CCUl6QAH: FIELD_CUSTOM_VALIDATION_EXCEPTION: MIGTEST: quantity 13 is rejected…" + "Compensation: RCA quote 0Q0dN000003LbxKSAS deleted". 0 active RCA quotes, 1 in the Recycle Bin | ✅ |
| **Batch** | MB-00010 | **Completed With Errors**; 5 total / 1 succeeded / 4 failed; `Completed_At__c` set | ✅ |
| **Re-run Q1** | — | Rejected by `startMigration` (job Succeeded). No new batch, still exactly 1 RCA quote for the Q1 key. From anonymous Apex the rejection shows as "Can only throw this exception type from VisualForce or Aura context" (D-60); the console shows the normal toast | ✅ |

**Service log:**
```
accepted batch a1MdN000007oxGzUAI (5 jobs) as request 229d9049-…
chunk …-1 extracted 5 quotes, 9 lines; query jobs [7 ids]
chunk …-1 validation: 2 ok, 3 failed
load done: 1 ok, 1 failed; ingest jobs ['750dN00000Hf0QTQAZ' (A), '750dN00000HeyuwQAB' (B), '750dN00000Hf0ThQAJ' (C), '750dN00000Hf0blQAB' (D)]
batch a1MdN000007oxGzUAI status -> Completed With Errors
```
The whole run took about 1 minute; each Bulk job takes a few seconds.

As you asked, **all of the results were kept** for your review: the Migration Console, batch MB-00010, and the RCA Quote Q-00006. `phase4_seed_quotes.apex` or `deleteMigratedQuote` removes them later.

## 3. Deliberately not built yet (basic version)
- concurrent extract queries
- Celery / retries with backoff for transient errors
- `Sforce-Limit-Info` logging
- respx-mocked tests for `load` / `extract`
- the 500-quote volume run and kill-a-worker recovery (Phase 12)
- cosmetic: the MULTI_YEAR message says "Segment index 2.0"

## 4. How to run it again
```powershell
powershell -ExecutionPolicy Bypass -File scripts\phase8\Start-LocalService.ps1                     # if not running
powershell -ExecutionPolicy Bypass -File scripts\phase8\Set-ServiceEndpoint.ps1 -BaseUrl <tunnel url>
sf apex run --file scripts/apex/phase4_seed_quotes.apex --target-org cpq2rca   # fresh Q1-Q5 (removes old RCA quotes and jobs), then wait for CPQ calc + phase4_post_calc.apex
sf apex run --file scripts/apex/phase11_migrate_q1_q5.apex --target-org cpq2rca
```
Or use the Migration Console: select the quotes → **Migrate Selected**.
