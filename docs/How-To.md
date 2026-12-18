# How-To: common use cases

Every command runs from the repo root in PowerShell, and every `sf` command targets **`cpq2rca`**. Never point anything at `tvrlmsales`.

## 1. Start the Python service and make it reachable from Salesforce
```powershell
powershell -ExecutionPolicy Bypass -File scripts\phase8\Start-LocalService.ps1        # uvicorn :8000 + Cloudflare tunnel; prints the https URL
powershell -ExecutionPolicy Bypass -File scripts\phase8\Set-ServiceEndpoint.ps1 -BaseUrl <printed url>
```
- The tunnel URL **changes on every start**, so always run `Set-ServiceEndpoint` after `Start-LocalService`.
- Check it: open `<url>/healthz`, which should return `{"status":"ok"}`.
- Logs are in `migration-service\data\uvicorn.log` and `tunnel.log`.

## 2. Stop it, or restart only the API after a code change
```powershell
powershell -ExecutionPolicy Bypass -File scripts\phase8\Stop-LocalService.ps1     # API + tunnel
powershell -ExecutionPolicy Bypass -File scripts\phase8\Restart-LocalApi.ps1      # API only; the tunnel URL stays the same
```

## 3. Migrate quotes from the console
1. App Launcher → **Migration Console**. You need `Migration_Console_User` and the Salesforce CPQ License.
2. Select the CPQ quotes → **Migrate Selected**.
3. Watch the batch panel. It refreshes every 5 s: status, progress bar, and the per-job status, error code and message.
4. The batch ends as **Completed** or **Completed With Errors**. A succeeded row shows its **RCA Quote** link after **Refresh**.

**From Apex instead:**
- `sf apex run --file scripts/apex/phase11_migrate_q1_q5.apex --target-org cpq2rca` migrates MIGTEST Q1–Q5.
- `phase6_manual_dispatch.apex` migrates Q1 only.

## 4. Read the results
| Where | What |
|---|---|
| Console batch panel | Live status per job |
| Tabs *Migration Batches* / *Migration Jobs* | The full records: `Error_Message__c` (every error with its line Id), `Bulk_Job_Ids__c`, `Mapping_Snapshot__c` (the JSON that was loaded), `Attempt__c` |
| RCA Quote record | `Legacy_Quote__c` (= CPQ quote Id), `IsMigrated__c`, `Migration_Job__c`, and the lines with `Legacy_Quote_Line__c`, `CPQ_Final_Price__c`, `CPQ_Discount__c` |

Error codes: see [Data-Flow-and-APIs.md §2](Data-Flow-and-APIs.md) and spec §8.

## 5. Retry failed quotes
- In the console: **Retry Failed** appears once a batch finishes with failures. It moves the failed jobs (the same records, attempt + 1) into a new batch.
- Or start the quote again with **Migrate Selected**: a failed job is reused.
- Fix the cause first. For example, map the product (§7) or start the service (§1).
- Apex: `scripts/apex/phase6_manual_retry.apex` retries the latest Dispatch Failed batch.

## 6. Delete a migrated quote and migrate it again
- **Simplest:** select the migrated quote and click **Migrate Selected**. The console deletes the existing RCA quote and migrates it again as the next attempt of the same job (D-108).
- **There is no console button yet** (backlog B3). Use the Apex method `MigrationConsoleController.deleteMigratedQuote(rcaQuoteId)`, for example through `scripts/apex/phase12_delete_q1.apex`.
- The job becomes `Failed / DELETED_BY_USER`, and the quote can be migrated again; that creates exactly one new RCA quote.
- **Do not undelete** the old quote from the Recycle Bin (D-20).

## 7. Map a new CPQ product to an RCA product
For every CPQ product used on the quotes:
1. The RCA product: `Product2.Legacy_CPQ_Product__c` = the CPQ product's Id (preferred). Otherwise the migration falls back to a **unique** exact name match.
2. Exactly **one default** `ProductSellingModelOption` on the RCA product (`IsDefault = true`). If it is TermDefined/Evergreen, it needs a proration policy.
3. An **active** `PricebookEntry` for the RCA product in the quote's pricebook (or the standard one) and **currency**, with that default selling model.

Missing pieces show up as `PRODUCT_NOT_MAPPED` or `PBE_NOT_FOUND`, with the product name and line Id.

## 8. Re-seed or clean up the test data
```powershell
sf apex run --file scripts/apex/phase4_seed_catalog.apex --target-org cpq2rca     # products, PSMO, PBE, account (idempotent)
sf apex run --file scripts/apex/phase4_seed_quotes.apex  --target-org cpq2rca     # NEW Q1-Q5 (removes the old ones + their RCA quotes/jobs)
#   wait until CPQ has calculated (seconds), then ALWAYS:
sf apex run --file scripts/apex/phase4_post_calc.apex    --target-org cpq2rca     # Q3 Ordered = true (no real Order)
sf apex run --file scripts/apex/phase4_verify.apex       --target-org cpq2rca     # must say ALL PASS
sf apex run --file scripts/apex/phase4_cleanup.apex      --target-org cpq2rca     # remove ALL MIGTEST data
```
Volume / load test ("MIGTEST Volume Account", D-63; 500 quotes measured in D-67):
```powershell
# service + tunnel must be up (section 1)
powershell -ExecutionPolicy Bypass -File scripts\phase12\Seed-Volume.ps1 -Total 500 -Slice 50   # slices of 50, waits for the CPQ calculator
sf apex run --file scripts/apex/phase12_migrate_volume.apex --target-org cpq2rca                # one batch; note the MB-xxxxx
powershell -ExecutionPolicy Bypass -File scripts\phase12\Get-VolumeTiming.ps1 -BatchName MB-xxxxx  # wall time, per chunk, integrity, duplicates
sf apex run --file scripts/apex/phase12_cleanup_volume.apex --target-org cpq2rca                # remove all volume data
```
`phase12_seed_volume.apex` on its own still seeds the original 25 quotes.

## 9. Run the tests
```powershell
sf apex run test --class-names MigrationConsoleControllerTest --class-names MigrationDispatchQueueableTest --code-coverage --result-format human --wait 20 --target-org cpq2rca
cd migration-service
.\.venv\Scripts\python -m pytest                          # offline (gateway, validate, transform)
.\.venv\Scripts\python -m pytest -m live -o addopts=""    # live: JWT, Bulk query/ingest, REST against cpq2rca
cd ..
powershell -ExecutionPolicy Bypass -File scripts\phase3\verify_integration_user.ps1   # integration-user permissions
```

## 10. Rotate secrets
See [Connectivity-and-Auth.md §4](Connectivity-and-Auth.md).

## 11. Troubleshooting
| Symptom | Fix |
|---|---|
| Batch **Dispatch Failed** | Read `Dispatch_Response__c`. **502** → start the service/tunnel (§1). "Isn't fully configured" → `scripts\phase8\Set-ServicePrincipal.ps1`. **401** → the secret differs, so re-run that script |
| Jobs stuck in **Queued** after Submitted | The service crashed or was restarted mid-batch (there are no retries yet, B5). Check `uvicorn.log`; delete the batch (or set its jobs to Failed) and migrate again |
| Job **UNEXPECTED** | The message holds the Python exception. Usually auth (`AUTH_ERROR`: check the `.env` key paths) or the org changed |
| Job **SF_LOAD_ERROR** | `Error_Message__c` shows the Salesforce error for the quote or line. The quote was compensated (deleted) |
| "Migration or reprice still running" | The quote's migration or reprice is still in progress. Wait until it finishes, then select it again. A **Succeeded** quote can be selected again: **Migrate Selected** deletes its RCA quote and migrates it fresh (D-108) |
| CLI `sf` warnings about an update | Harmless (`@salesforce/cli` update available) |
| Quote still shows "The prices aren't up to date … Refresh" | Its job's `Reprice_Status__c` is not `Succeeded`. Read `Reprice_Error__c`, then select it in the console (Reprice Status = Failed) and click **Reprice Selected** (§12), or click Refresh on the quote |
| Jobs left with `Reprice_Status__c = Queued` | The service restarted during a reprice. After 30 min they no longer block: select them and click **Reprice Selected** (or run §12 with `-BatchId`) |
| "Nothing was repriced. n of m selected quotes cannot be repriced: …" | The selection contains quotes that are not migrated or still running. Use the filters (Migration Status = Succeeded) and select again |

## 12. Reprice migrated quotes (Phases 15–17)
- **Automatic:** after every batch, the service reprices the batch's Succeeded quotes (Place Sales Transaction, Force pricing, configuration skipped).
  - The results go to the job fields `Reprice_Status__c` / `Reprice_Error__c` / `Repriced_At__c`.
  - The job and batch status do not change.
  - Turn it off with `REPRICE_ENABLED=false` in `.env`.
- **From the console (Phase 17), for re-runs or any selection:**
  1. Filter the list, e.g. Migration Status = **Succeeded** and Reprice Status = **Failed** (or **None** = never repriced).
  2. Select the quotes and click **Reprice Selected**.
  - Every selected quote is repriced, priced or not.
  - If any of them is not migrated, or still migrating / repricing, nothing happens and an error lists them. Deselect those and try again.
  - The run shows as **Reprice batch MB-…**: reprice progress, counts and "Reprice mm:ss".
  - The jobs move into that batch, so the migration batch they came from shows fewer jobs.
  - A dispatch failure (service down) shows as Completed With Errors, with `DISPATCH_FAILED` on the jobs. Start the service and reprice them again.
- **Manual from a terminal (not needed in normal work), with the service running:**
```powershell
powershell -ExecutionPolicy Bypass -File scripts\phase15\Invoke-Reprice.ps1 -BatchId <Migration_Batch__c Id>
powershell -ExecutionPolicy Bypass -File scripts\phase15\Invoke-Reprice.ps1 -AllUnpriced          # every succeeded job whose quote is not priced
powershell -ExecutionPolicy Bypass -File scripts\phase15\Invoke-Reprice.ps1 -JobIds a1N...,a1N... -IncludePriced
```
- **Progress:** `migration-service\data\uvicorn.log` ("reprice … finished: {…}").
- **Check:** `SELECT Reprice_Status__c, COUNT(Id) FROM Migration_Job__c WHERE Migration_Batch__c = '<id>' GROUP BY Reprice_Status__c`.
- **In the console:** a second progress bar "Reprice" and the timing line "Migration | Reprice | Total"; the job table shows Reprice Status / Reprice Error. Polling stops when the batch reprice status is Completed / Completed With Errors / Skipped.
- **Success rule:** the API response only (`isSuccess: true`, no `errorResponse`). An async response is followed through its `AsyncOperationTracker` (`Reprice_Tracker_Id__c`). **No retry:** re-run failures with the script above.
- **What `Invoke-Reprice.ps1` is for:** not needed in the normal flow (Migrate Selected reprices by itself). It is only for re-runs, or for quotes migrated before Phase 15.
- **Speed:** MB-00023 repriced 500 quotes in 6 min 06 s (5 in parallel, ~3.6 s per call). `REPRICE_CONCURRENCY` sets the parallelism.
- **Re-run the 500-quote end-to-end test:** run `sf apex run --file scripts/apex/phase16_reset_volume.apex --target-org cpq2rca` until it prints DONE, then select the 500 volume quotes in the console (Shift-click, not select-all: MIGTEST Q1 is already migrated) → Migrate Selected.

## 13. Edit migrated quotes in the RCA UI
Editing a migrated quote line in RCA (for example its end date) runs Product Discovery and UI pricing, which the migration and the reprice skip. Without this setup the edit fails with *"We couldn't retrieve the product and price information. Ensure that the Product Discovery is set up correctly, or refresh the Decision Tables"*.
1. Run `sf apex run --target-org cpq2rca --file scripts/apex/rca_migration_catalog.apex`. It adds every mapped RCA product (`Legacy_CPQ_Product__c` set) to the catalog **Migrated Products**, category **Migrated Quote Products**. It is idempotent.
2. Fully refresh the active pricing and qualification decision tables (usage types DefaultPricing, PricingDiscovery, ProductQualification, ProductCategoryQualification). In Setup use **Decision Tables → Refresh**, or call the standard action `POST /services/data/v68.0/actions/standard/refreshDecisionTable` with `{"inputs":[{"DecisionTableApiName":"<name>","isDecisionTableIncremental":false}]}`.
3. Repeat both steps after you add new mapped products or price book entries.

## 14. Add a custom field mapping (Phase 36)
Copy a CPQ field, or write a fixed value, into an RCA field the migration doesn't write yet. Details: [Phase 36](phases/Phase-36-Mapping-Review-And-Custom-Mappings.md).
1. Set `CUSTOM_MAPPINGS_ENABLED=true` in `migration-service\.env` and restart the API (section 2).
2. Give the integration user access to the fields: read on the CPQ field, edit on the RCA field (`Migration_Integration` for quotes, `Contract_Migration_Integration` for contracts). A field it can't see isn't offered.
3. Migration Console → **Review Mapping** → the migration tab → the object tab → **Add Mapping**.
4. Pick **Field copy** (CPQ field → RCA field) or **Constant** (RCA field + value), add a description, click **Validate**, then **Save**.
5. The next migrations write the value. A mapping that becomes invalid is skipped, and a value the field can't hold is left out; neither fails the job (see the job's `Mapping_Snapshot__c`, `customMappingsSkipped`).
6. To stop using one, click **Deactivate** (the record is kept) or **Delete** on its row. Records already migrated keep their values.

## 15. Switch org automation off around migration batches (Phase 41)
The guide for this, including every failure case, is **[Phase-41-Operations-Guide.md](phases/Phase-41-Operations-Guide.md)**.
- **Off by default.** Set `AUTOMATION_CONTROL_ENABLED=true` in `migration-service\.env`, then restart the API (section 2) while no batch runs. Each batch then takes a snapshot, switches the in-scope automations off, migrates, and switches them back on.
- **While a window is open**, the Migration Console shows a yellow panel. Those automations are off for **every user** of the org.
- **A red panel, or the bell alert "Org automation may still be switched off"**: follow Part B of the guide. Migration Admins can click **Restore now**.
- **The service is down and automation is off:** use the manual [restore runbook](phases/Phase-41-Restore-Runbook.md).
- **Planned (Phase 44, not built yet):** choose the scope objects in the console, and confirm the list before a batch starts. See [Phase-44-Automation-Scope-UI.md](phases/Phase-44-Automation-Scope-UI.md). Until then, change the lists in Setup (Ops Guide A9).
- **To show it in a demo:** follow the [demo script](phases/Phase-41-Demo-Script.md). Each batch's record shows its window in the **Org Automation** section, and the **Automation Snapshots** tab lists every window.

## 16. Run product migration through the Python service

Use the Phase 43 tracking metadata and set `PRODUCT_MIGRATION_ENABLED=true` for the approved org. Send the same
service bearer token used for other migration endpoints. The Salesforce Products tab is part of Phase 43g.

1. Save the D1 configuration JSON in `Configuration__c` on a batch of type `Product Preview`. Submit
   `{"batchId":"<preview batch ID>","orgId":"<org ID>","mode":"PREVIEW"}` to `POST /v1/product-migrations`.
   Review the preview File and confirm `canExecute` before proceeding.
2. Create a batch of type `Product Migration` and set `Preview_Batch__c` to the reviewed batch. Submit the
   new batch ID with `mode: EXECUTE` and inspect `D1 Migration Report` after completion.
3. To resume an interrupted run or retry failed work, resubmit the same execution batch ID with `mode: RETRY`.
   For `RECOVERY_REQUIRED`, resume or roll back that batch before starting another execution. For
   `PREVIEW_STALE`, generate a fresh preview. For `SOURCE_CHANGED`, review or roll back the partly applied batch.
4. To roll back that execution, send `{"orgId":"<org ID>","confirm":true}` to
   `POST /v1/product-migrations/{batch_id}/rollback`. Review the attached `D1 Rollback Report` for retained records,
   later edits and any pending refresh.

Use `PRODUCT_REFRESH_ENABLED=true` only with an explicit active decision-table list and an active product snapshot.
For manual refresh, refresh the relevant pricing and qualification decision tables in Setup, synchronize pricing
data where applicable, and rebuild the configured product index. The report keeps runtime readiness pending until
the service can verify both refresh completion and discovery. [Phase 43 configuration and recovery](phases/Phase-43-Product-Migration-D1.md#18-phase-43d-python-preview)
