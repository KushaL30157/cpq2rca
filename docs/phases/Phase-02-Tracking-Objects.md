# Phase 2: Tracking Objects (Migration Batch / Migration Job)

| | |
|---|---|
| **Status** | ✅ Done (2026-11-24) |
| **Target org** | `cpq2rca` (`00DdN000012SXAg`) |
| **Depends on** | Phase 1 |
| **Deploy** | dry run `0AfdN00000KOltVSAT` (failed: layout element order, fixed) → dry run `0AfdN00000KOj8YSAT` Succeeded → deploy `0AfdN00000KOlwjSAD` (42/42, Succeeded) |
| **Decisions** | D-10, D-13, D-15, D-18, D-21 in [DECISIONS.md](../DECISIONS.md) |

## 1. Goal
Create the objects that track every migration in Salesforce:
- **one batch** per "Migrate Selected" click
- **one job** per CPQ quote, reused across retries

These give the traceability chain CPQ quote ↔ job ↔ RCA quote ↔ Bulk job ids (spec §9).

## 2. Scope
- **In:**
  - `Migration_Batch__c` and `Migration_Job__c`, with all §4.2 fields
  - the `Quote.Migration_Job__c` back-link
  - roll-ups, layouts, list views and tabs
  - `Migration_Admin` permission set extended to cover them
- **Out:** Apex and LWC (Phases 5–7); the spec permission sets (Phase 3).

## 3. Data model

```
SBQQ__Quote__c (CPQ, read-only)
      ▲ CPQ_Quote__c (Lookup, SetNull)
      │
Migration_Batch__c 1 ───< * Migration_Job__c ── RCA_Quote__c (Lookup, SetNull) ──► Quote (RCA)
  (MB-00000)   Master-Detail,       (MJ-000000)                                       │
               reparentable                ▲                                          │
                                           └──── Quote.Migration_Job__c (Lookup, SetNull)
```

### 3.1 `Migration_Batch__c` (key prefix `a1M`)
| Property | Value |
|---|---|
| Name | Auto Number `MB-{00000}` ("Batch Number") |
| Sharing | Internal **Public Read/Write**, external Private (D-13) |
| Features | Reports, Search, Bulk API, Sharing, Streaming API enabled; no activities, feeds or history |

| Field | Type | Details |
|---|---|---|
| `Status__c` | Picklist (restricted) | **Draft** (default), Submitted, Dispatch Failed, In Progress, Completed, Completed With Errors |
| `Total_Jobs__c` | Roll-up COUNT | all child jobs |
| `Succeeded_Jobs__c` | Roll-up COUNT | filter `Status__c = Succeeded` |
| `Failed_Jobs__c` | Roll-up COUNT | filter `Status__c = Failed` |
| `Requested_By__c` | Lookup(User) | who clicked Migrate |
| `Submitted_At__c` | DateTime | service returned 202 |
| `Completed_At__c` | DateTime | all jobs terminal |
| `Dispatch_Response__c` | Long Text(32768) | callout status and body |
| `Service_Request_Id__c` | Text(64) | `requestId` from the service |

### 3.2 `Migration_Job__c` (key prefix `a1N`)
| Property | Value |
|---|---|
| Name | Auto Number `MJ-{000000}` ("Job Number") |
| Sharing | Controlled by Parent |
| Features | Same as the batch |

| Field | Type | Details |
|---|---|---|
| `Migration_Batch__c` | **Master-Detail** | `reparentableMasterDetail = true` (D-18); child relationship `Migration_Jobs` |
| `CPQ_Quote__c` | Lookup(SBQQ__Quote__c) | SetNull; child relationship `Migration_Jobs` |
| `Idempotency_Key__c` | Text(18) | **Required, Unique, External ID**, case-insensitive; equals the CPQ quote Id |
| `Status__c` | Picklist (restricted) | **Queued** (default), Extracting, Validating, Transforming, Loading, Succeeded, Failed |
| `RCA_Quote__c` | Lookup(Quote) | SetNull; child relationship `Migration_Jobs` |
| `Source_Line_Count__c` | Number(18,0) | |
| `Migrated_Line_Count__c` | Number(18,0) | |
| `Attempt__c` | Number(18,0) | default **1** |
| `Error_Code__c` | Text(80) | spec §8 codes |
| `Error_Message__c` | Long Text(32768) | every error, with line Ids |
| `Started_At__c` | DateTime | |
| `Completed_At__c` | DateTime | |
| `Worker_Trace_Id__c` | Text(64) | |
| `Bulk_Job_Ids__c` | Long Text(32768) | audit |
| `Mapping_Snapshot__c` | Long Text(131072) | transformed JSON |

### 3.3 Other components
| Component | Notes |
|---|---|
| `Quote.Migration_Job__c` | Lookup(Migration_Job__c), SetNull; child relationship `RCA_Quotes` |
| Layout `Migration Batch Layout` | Information section (status, counts, timestamps), Dispatch section, Jobs related list |
| Layout `Migration Job Layout` | Information, Errors and Audit sections |
| List views `All` | On both objects |
| Tabs | `Migration_Batch__c` (Wrench), `Migration_Job__c` (Building); visible through `Migration_Admin` |
| `Migration_Admin` | CRUD + View All + Modify All on both objects; FLS on every field (roll-ups read-only); tab visibility. The master-detail field and the required `Idempotency_Key__c` take no FLS entries; they are always accessible |

**Source files**
- [force-app/main/default/objects/Migration_Batch__c/](../../force-app/main/default/objects/Migration_Batch__c/)
- [force-app/main/default/objects/Migration_Job__c/](../../force-app/main/default/objects/Migration_Job__c/)
- [force-app/main/default/layouts/](../../force-app/main/default/layouts/)
- [force-app/main/default/tabs/](../../force-app/main/default/tabs/)

## 4. Deploy steps
```powershell
sf project deploy start --source-dir force-app --target-org cpq2rca --dry-run --wait 15
sf project deploy start --source-dir force-app --target-org cpq2rca --wait 15
sf org assign permset --name Migration_Admin --target-org cpq2rca   # "Duplicate PermissionSetAssignment" = already assigned, OK
```

## 5. Test cases

| ID | Test | How | Expected | Actual | ✅ |
|---|---|---|---|---|---|
| T2-1 | Deploy validates and deploys | dry run, then deploy | Succeeded | `0AfdN00000KOlwjSAD` 42/42 | ✅ |
| T2-2 | Schema and sharing | `sf sobject describe`; EntityDefinition query | 9 batch and 15 job custom fields; ReadWrite / ControlledByParent | 9 and 15 fields; `Idempotency_Key__c` ext=True uniq=True nillable=False; Batch ReadWrite, Job ControlledByParent | ✅ |
| T2-3 | Batch defaults | [phase2_verify.apex](../../scripts/apex/phase2_verify.apex) | Name `MB-…`, Status Draft | `MB-00000`, Draft | ✅ |
| T2-4 | Job defaults | same script | Name `MJ-…`, Status Queued, Attempt 1 | `MJ-000000`, Queued, 1 | ✅ |
| T2-5 | Roll-ups with 3 new jobs | same script | 3 / 0 / 0 | 3 / 0 / 0 | ✅ |
| T2-6 | Roll-up filters | 1 job → Failed, then 1 → Succeeded | 3 / 0 / 1, then 3 / 1 / 1 | as expected | ✅ |
| T2-7 | Idempotency key is unique | Insert the same key in lower case | `DUPLICATE_VALUE` | `duplicate value found: Idempotency_Key__c …` | ✅ |
| T2-8 | Idempotency key is required | Insert with no key | rejected | `REQUIRED_FIELD_MISSING` | ✅ |
| T2-9 | Reparent for retry (D-18) | Move the failed job to a new batch with Attempt 2 | Old batch 2 jobs / 0 failed; new batch 1 job | as expected | ✅ |
| T2-10 | Trace links | Quote with `Migration_Job__c`; job with `RCA_Quote__c`, `CPQ_Quote__c`, `Bulk_Job_Ids__c`, `Mapping_Snapshot__c` | links resolve | 1 Quote found through the back-link | ✅ |
| T2-11 | Delete the RCA quote | `delete` the quote | job's `RCA_Quote__c` = null | null | ✅ |
| T2-12 | Delete the batch | `delete` the batch | its jobs are deleted (cascade) | 0 jobs remain | ✅ |

The verification script runs inside a savepoint and rolls back. After the run: `Migration_Batch__c` count = 0 and Quote count = 4 (baseline).
```powershell
sf apex run --file scripts/apex/phase2_verify.apex --target-org cpq2rca
```
The debug log ends with `PHASE 2 VERIFY: ALL PASS`.

**Manual UI check (optional):** App Launcher → *Migration Batches*. Create a batch, add a job from the related list, and check that the counts update.

## 6. Rollback
Roll back in reverse dependency order:
1. Remove the Phase 2 entries from `Migration_Admin`, or redeploy the Phase 1 version of the file.
2. Delete the components:
   ```powershell
   sf project delete source --metadata "CustomField:Quote.Migration_Job__c" --metadata "CustomTab:Migration_Batch__c" --metadata "CustomTab:Migration_Job__c" --metadata "CustomObject:Migration_Job__c" --metadata "CustomObject:Migration_Batch__c" --target-org cpq2rca
   ```

Deleted objects stay in **Setup → Object Manager → Deleted Objects** for 15 days. Erase them there before recreating the same API names.

## 7. Sign-off
- [x] All test cases pass
- [x] No test data left in the org
- [x] Ready for Phase 3 (permission sets and credentials) and Phase 4 (test data)
