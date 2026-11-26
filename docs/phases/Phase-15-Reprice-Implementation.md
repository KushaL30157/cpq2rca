# Phase 15: Reprice migrated quotes (implementation), basic

| | |
|---|---|
| **Status** | ✅ Built and tested live (2026-11-26). The full backfill of the 480 remaining unpriced quotes is **not run yet** (waiting for your OK) |
| **Why** | Bulk-loaded quotes are never priced, so they show "The prices aren't up to date … Refresh" ([Phase 14](Phase-14-Reprice-Research.md), D-74) |
| **Decisions** | D-83…D-88 in [DECISIONS.md](../DECISIONS.md) |
| **Superseded in part by [Phase 16](Phase-16-Reprice-Status-E2E.md)** | The **Opportunity grouping** and the **Quote status check + one re-run** described below were removed in Phase 16 (D-89, D-90). Success now comes from the API response; async responses are followed through their tracker; there is no retry. The rest (endpoint, job fields, automatic run after the batch) still applies |

## 1. Your decisions (2026-11-26)
- **One Salesforce write call per quote:** `POST /services/data/v68.0/connect/rev/sales-transaction/actions/place`, `pricingPref = Force`, `configurationMethod = Skip`, header-only graph.
- **Prices:** keep what the pricing procedure returns. `CPQ_Final_Price__c` in the procedure is for later (B23).
- **Design:** as proposed in Phase 14 §6.
- **When:** as a separate run after the batch.
- **Trigger: both.** Automatic after each batch, plus a manual endpoint.
- **Parallelism:** 5 by default.
- **Backfill:** through the endpoint `POST /v1/reprices`.
- **Tracking:** 3 new job fields.

Besides the place call, the service only uses calls it already had:
- a SOQL read of `Quote.CalculationStatus`, to verify the result
- the sObject Collections PATCH on `Migration_Job__c`, for the tracking fields

## 2. What was built
```mermaid
flowchart LR
  B["run_batch: all chunks<br/>(extract … load A–D)"] --> F["finish_batch<br/>(job/batch status final)"]
  F -->|REPRICE_ENABLED| R["run_reprice(batch)"]
  E["POST /v1/reprices<br/>{batchId | jobIds, onlyUnpriced}"] --> R
  R --> S["select Succeeded jobs with RCA_Quote__c<br/>skip already priced (onlyUnpriced)"]
  S --> P["reprice_quotes: group by Opportunity<br/>5 Opportunities in parallel, serial inside"]
  P --> V["SOQL CalculationStatus check<br/>not priced → wait 5 s → one sequential re-run"]
  V --> W["Migration_Job__c: Reprice_Status__c,<br/>Reprice_Error__c, Repriced_At__c"]
```

| Area | Change |
|---|---|
| Salesforce | New `Migration_Job__c` fields: `Reprice_Status__c` (Not Run / Queued / Succeeded / Failed / Skipped; Not Run deactivated in Phase 17, D-99), `Reprice_Error__c` (Long Text), `Repriced_At__c`. FLS: `Migration_Integration` + `Migration_Admin` edit, `Migration_Console_User` read. Job layout section "Reprice". Deploy `0AfdN00000KRLxrSAH` |
| [app/sf/rca.py](../../migration-service/app/sf/rca.py) | `place_sales_transaction()`: builds the tested body. Success = HTTP 2xx **and** `isSuccess` (D-76). A timeout or HTTP error becomes a failed result instead of an exception |
| [app/migration/reprice.py](../../migration-service/app/migration/reprice.py) | `reprice_quotes()` / `reprice_items()`: Opportunity grouping, thread pool, status check, one re-run. An in-process guard (`try_start` / `finish`) allows one run per target at a time |
| [app/workers/tasks.py](../../migration-service/app/workers/tasks.py) | `run_batch` calls `run_reprice` after the last chunk. `run_reprice`: selects the jobs, skips priced quotes (a job already `Succeeded` is not overwritten), sets `Queued`, writes the results. **It never changes the job `Status__c` or the batch status**, and an exception there is only logged |
| [app/api/main.py](../../migration-service/app/api/main.py) / [schemas.py](../../migration-service/app/api/schemas.py) | `POST /v1/reprices` (bearer): `{batchId?, jobIds? (≤ 2000), onlyUnpriced = true}` → **202** `{requestId, accepted}`; **409** while the same target is running; 422 without a target or with a bad Id; 401 |
| [app/core/config.py](../../migration-service/app/core/config.py), `.env.example` | `REPRICE_ENABLED=true`, `REPRICE_CONCURRENCY=5`, `REPRICE_TIMEOUT_S=60`, `REPRICE_PRICING_PREF=Force`, `REPRICE_CONFIG_METHOD=Skip` |
| [scripts/phase15/Invoke-Reprice.ps1](../../scripts/phase15/Invoke-Reprice.ps1) | Calls the endpoint: `-BatchId`, `-JobIds`, `-AllUnpriced`, `-IncludePriced`. Reads the service credentials from `.env` |

## 3. Tests
| # | Test | Result |
|---|---|---|
| U1 | Offline pytest: request body; 200 + `isSuccess: false` = failure; 400 list body; grouping; first pass OK; stuck quote → exactly one re-run; still failing → status + error text; timeout but priced → success; one Opportunity never in parallel; endpoint 202 / 409 / 422 / 401; `run_reprice` skip rules | ✅ **12 new**, 21 offline in total |
| U2 | Apex tests after the field deploy | ✅ 15/15 |
| L1 | **Backfill via the endpoint**: 10 old unpriced volume jobs (in-process TestClient → real `run_reprice` as the integration user) | ✅ **10/10 Succeeded / `CompletedWithTax` in 25 s.** All 10 are on one Opportunity, so they ran serially, ~2.5 s each |
| L2 | **Automatic after a batch, through the tunnel**: deleted and re-migrated MIGTEST Q1 (batch `a1MdN000007qI9hUAE`) | ✅ Migration done 14:15:26; reprice started on its own, **1/1 Succeeded in 6.6 s**. Q-00046 `CompletedWithTax`, net 90 / 500, **total 950 = CPQ**, tax 95 |
| L3 | `Invoke-Reprice.ps1 -BatchId` on the same batch | ✅ 202; quote already priced → skipped. **Bug found and fixed:** the skip had overwritten the earlier `Succeeded` with `Skipped`. Now a `Succeeded` job is left as is (regression test added; the record was repaired) |

## 4. Throughput and the backfill
- Per quote: **~2.5 s** (serial, measured in L1). Opportunities run 5 in parallel.
- **Real data** (one Opportunity per quote): 500 quotes ≈ 500 × 2.5 s ÷ 5 ≈ **4–5 min**.
- **The MIGTEST volume data is the worst case:** the **480** remaining unpriced migrated quotes are all on **one** Opportunity (`006dN00000HUJugQAH`). They run serially, about **20 min**.
  - The rule comes from D-81 (parallel saves on one Opportunity can hang in `Saving`). Relaxing it would need its own test first.
- **To run the backfill:** `powershell -ExecutionPolicy Bypass -File scripts\phase15\Invoke-Reprice.ps1 -AllUnpriced`. Not run yet.

## 5. Limits of the basic version
- The guard is in-process. A service restart during a reprice leaves jobs in `Queued`; run `Invoke-Reprice.ps1 -BatchId …` again.
- No Celery (B5): the reprice runs in the same BackgroundTask, after the migration's status callbacks.
- No console button and no batch-level reprice counts yet. The job fields are visible on the job record and layout.
- Quotes with more lines than the synchronous limit (async path) are untested. Our quotes have 1–2 lines.
