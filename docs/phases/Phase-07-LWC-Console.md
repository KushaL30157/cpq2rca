# Phase 7: Migration Console LWC (basic)

| | |
|---|---|
| **Status** | ✅ Done (2026-11-24); basic version. You accepted it as the starting level |
| **Target org** | `cpq2rca` (`00DdN000012SXAg`) |
| **Depends on** | Phases 5, 6 |
| **Deploy** | `0AfdN00000KOz25SAD` (58/58); Apex tests still 15/15 after the deploy |
| **Decisions** | D-44, D-45, D-46 in [DECISIONS.md](../DECISIONS.md) |

## 1. Goal
A very simple page where an admin selects CPQ quotes, starts a migration, and watches its progress. It will be extended later.

## 2. Scope
- **In (D-44):**
  - a quote table with checkboxes
  - a **Migrate Selected** button
  - a **Refresh** button
  - 5-second polling of the batch, with a progress bar and a per-job table (status, error code and message, attempt)
  - a **Retry Failed** button, shown once the batch has finished and has failures
  - a toast for every Apex error
- **Later:**
  - filters: CPQ status, account picker, Pending/Migrated/All (the Apex method already accepts them)
  - *Delete migrated quote* with a confirm modal (the Apex method `deleteMigratedQuote` already exists)
  - blocking the selection of ineligible quotes (needs the eligibility check, D-39)
  - Jest tests (D-45: Node.js not installed)

## 3. Components
| File | Purpose |
|---|---|
| [lwc/migrationConsole/](../../force-app/main/default/lwc/migrationConsole/) | The component. It wires `getQuotes`, calls `startMigration` / `retryFailed`, and polls `getBatchStatus` every 5 s until the batch is terminal (Dispatch Failed / Completed / Completed With Errors). The interval is cleared in `disconnectedCallback`. Error toasts use `error.body.message` |
| [flexipages/Migration_Console.flexipage-meta.xml](../../force-app/main/default/flexipages/Migration_Console.flexipage-meta.xml) | App Page that contains the component |
| [tabs/Migration_Console.tab-meta.xml](../../force-app/main/default/tabs/Migration_Console.tab-meta.xml) | Lightning page tab; visible through `Migration_Console_User` |

**Open it:**
- App Launcher → search "Migration Console".
- Or run `sf org open --target-org cpq2rca --path /lightning/n/Migration_Console`.

## 4. Manual test checklist (D-45)
Run these as the admin, who holds `Migration_Console_User`. Until the Python service exists, every dispatch is **expected** to end in *Dispatch Failed* ("external credential isn't fully configured").

| # | Step | Expected | Actual | ✅ |
|---|---|---|---|---|
| M7-1 | Open Migration Console | The page loads; the MIGTEST quotes (Q-00006…Q-00010) are listed with account, status, net amount and line count | Page loaded and Q-00006 could be selected (2026-11-24, you) | ✅ |
| M7-2 | Click **Migrate Selected** with nothing selected | Error toast: "Select at least one quote." | Not reported; covered by the Apex test `startMigrationValidatesInput` | — |
| M7-3 | Select Q-00006 (Q1) → **Migrate Selected** | Success toast. The batch panel appears and reaches **Dispatch Failed** within about 5–10 s; progress 100 %; the job row shows `Failed / DISPATCH_FAILED` with the callout message, Attempt 1 | Batch MB-00004: job **MJ-000005**, Q-00006, `Failed`, `DISPATCH_FAILED`, "System.CalloutException: The external credential isn't fully configured…", **Attempt 1** | ✅ |
| M7-4 | Click **Retry Failed** | A new batch number appears and also ends in Dispatch Failed; the same job now shows **Attempt 2** | New batch MB-00005: the **same job MJ-000005**, same expected error, **Attempt 2** | ✅ |
| M7-5 | Select Q-00006 again → Migrate Selected | Allowed (the Failed job is reused) → Attempt 3 | Not run; covered by the Apex test `startMigrationReusesFailedJob` | — |
| M7-6 | The Migration Status column after a refresh | Q-00006 shows `Failed` | Not reported | — |

Afterwards, test batches MB-00004 and MB-00005 were deleted (0 jobs left). The MIGTEST data is unchanged (5 quotes, 9 lines).

**After the test, clean up the batches** (the jobs cascade):
```powershell
sf data query --target-org cpq2rca -q "SELECT Id FROM Migration_Batch__c" --json | ConvertFrom-Json | % { $_.result.records } | % { sf data delete record --sobject Migration_Batch__c --record-id $_.Id --target-org cpq2rca }
```

## 5. Rollback
1. Remove the `Migration_Console` tab setting from `Migration_Console_User`.
2. Delete the components:
   ```powershell
   sf project delete source --metadata "CustomTab:Migration_Console" --metadata "FlexiPage:Migration_Console" --metadata "LightningComponentBundle:migrationConsole" --target-org cpq2rca
   ```

## 6. Sign-off
- [x] Deployed; Apex tests unchanged (15/15)
- [x] Core manual checks passed: page load, migrate, and retry (M7-1, M7-3, M7-4). M7-2 and M7-5 are covered by the Apex tests; M7-6 was not reported
