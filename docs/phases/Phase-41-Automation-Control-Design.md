# Phase 41: switch org automation off around migration runs, and restore it from a snapshot (design)

Status: **41a to 41h done, 15 December 2026** (design, spike, Salesforce metadata, capture, restore, switch-off and
batch window, recovery and the console panel, end to end).
- **Follow-up: [Phase 44](Phase-44-Automation-Scope-UI.md).** It adds the record pages and the demo script (44a,
  done 2026-12-17), and plans scope editing in the console and a confirmation before a windowed batch (D-206…D-214).
- 41h: the showcase catalog ran with org automation off. Every case gave the result it gives with automation on, and
  the pricing regression found 0 differences. The service passed the kill test, the drift test and the console's
  "Restore now". Section 21 has the details.
- The 41c metadata is deployed to cpq2rca (`0AfdN00000KrbltSAB`, from validation `0AfdN00000KrQFOSA3`).
- 41e: `AS-00003` was captured, Verified and restored with nothing switched off: no change in the org. The manual
  runbook is tested: [Phase-41-Restore-Runbook.md](Phase-41-Restore-Runbook.md).
- 41f: `AS-00004` (command line) and `AS-00005` (the batch window with two holders) really switched the 5 components
  off and restored them. The org is as captured. `AUTOMATION_CONTROL_ENABLED` stays **false**.
- 41g: `AS-00007` was left open with a 1-minute lease, and recovery restored it once the lease expired. The watchdog
  is scheduled. The console panel and "Restore now" are deployed (`0AfdN00000KsDw1SAF`).
- Results: section 15 (spike), 16 (metadata), 17 (capture), 18 (restore), 19 (switch-off and window), 20
  (recovery and console) and 21 (end to end).
- Decisions: D-165 to D-183 (D-177 accepted). D-182 and D-183 are the 41h follow-ups: recovery fails the jobs of
  dead batches, and the `release` command.
- `AUTOMATION_CONTROL_ENABLED` is **false** again after 41h. Section 21.3 lists the open points.
- **To operate it** (everyday steps, and what to do in every failure):
  [Phase-41-Operations-Guide.md](Phase-41-Operations-Guide.md).

## 1. Why

When the migration writes RCA quotes, orders, contracts and order products, the org's own automation runs too:
validation rules, workflow rules, Apex triggers, record-triggered flows and Process Builders. Today we either accept
what it does (D-4: the address flow overwrites the migrated address) or design around it (D-6: the ramp triggers).

Your request:
- switch the automation in scope off before a migration run;
- first store which automations are active, with all their version details, in a snapshot;
- after the run, switch everything back on from that snapshot.

**Core principle (D-165).** An automation is never deactivated unless all three of these hold:
1. its original state is captured;
2. a restore package for it exists, has passed a test deploy, and is stored in two places;
3. it can be restored without the migration service.

The code enforces this (section 8). It is not only a rule in this document.

**Your choices (14 December 2026):**

| Question | Choice |
|---|---|
| Scope | Unmanaged automation on the objects the migration writes (D-166). CPQ's package setting "Triggers Disabled" was first in scope, then dropped after the spike (D-172) |
| When | **Automatically around every batch**: Migration, Reprice and Contract Migration (D-167) |
| What stays on | **A fixed exclusion list only**, with no review for each run (D-168) |
| Target | **Designed for production, built and proven in cpq2rca** (D-169) |

## 2. The automation in cpq2rca today (read-only, 14 December 2026)

| Type | Unmanaged, active | Managed (SBQQ), active |
|---|---|---|
| Validation rules | 8:<br>• QuoteLineItem: `MIGTEST_Reject_Qty_13` (test, D-29), `Price_Override_Not_Negative`<br>• 6 on the custom object `01IdN000004j9WH`, not yet resolved (41b) | 64, on CPQ configuration objects and on Order, OrderItem and Product2 |
| Apex triggers | 4:<br>• `RLM_QuoteItemTrigger`, `RLM_QuoteLineItemRampTrigger` (QuoteLineItem)<br>• `AccountTrigger`<br>• `ContractRecordTypeTrigger` (ours, Phase 39) | About 50, including Contract, Order, OrderItem, Opportunity, Account |
| Workflow rules | 0 | 0 |
| Process Builders (`ProcessType = Workflow`) | 0 | — |
| Record-triggered flows | • Order: `RLM_Submit_Order_on_Activation`, `RLM_Order_to_Billing_Schedule_Flow`<br>• Asset: `RLM_Update_Asset_Pricing_Source_if_Price_Revision`<br>• Asset Relationship: `RLM_Set_Asset_Parent_From_Relationship`<br>• Quote: `RLM_Update_Quote_Billing_Info_From_Opportunity_Account`<br>• Out of scope: Invoice, Collection Plan, Channel Program Member | — |
| Scheduled and platform-event flows | `RLM_Auto_Renew`, `RLM_OrchestrateUsageManagement`, `RLM_Platform_Event_CreateAssetOrderEvent_Stamp_Asset_Renewal_Info` (report only) | — |

**What the migration writes** (from the code):
- **Quote path:** Quote, QuoteLineItem, QuoteLineGroup, QuoteLineRelationship, QuoteLineItemAttribute, QuoteAction.
  ([load_plan.py](../../migration-service/app/migration/load_plan.py),
  [amendment_quote.py](../../migration-service/app/migration/amendment_quote.py))
- **Contract path:** Contract (including the CPQ contract in place, D-158), Order, OrderItem, OrderAction,
  OrderItemRelationship, AppUsageAssignment.
  ([load.py](../../migration-service/app/contracts/load.py))
- **What RCA creates from those writes:** Asset, AssetRelationship, AssetContractRelationship.
- **CPQ objects (`SBQQ__*`):** never written.

**What the migration needs to stay on** (from the code and docs, to be confirmed in 41b):
- `ContractRecordTypeTrigger`: Phase 39 / D-160 move an in-place contract to the RCA record type through it.
- The RCA Order activation and asset flows: [load.py `_wait_for_assets`](../../migration-service/app/contracts/load.py)
  waits for the assets RCA generates.
- `RLM_QuoteLineItemRampTrigger`: the ramp loader relies on its group handlers (D-6, Phase 20).
- `MIGTEST_Reject_Qty_13`: the compensation test needs it to fire (D-29).

## 3. Apex or Python: Python does the work, Salesforce keeps the state

| Need | Apex | Python |
|---|---|---|
| Switch validation rules, workflow rules and triggers off and on, safely in production | ✗ The Apex `Metadata.Operations` class deploys only layouts and custom metadata records. A callout to the org's own Metadata API runs into the 120 s callout limit and the 6/12 MB heap limit, and Apex has no zip library | ✓ SOAP Metadata API retrieve and deploy, zip files, and polling for minutes |
| Activate a given flow version (Tooling API) | Only through a callout back into its own org | ✓ The JWT client already makes Tooling calls ([scripts/phase24/sfapi.py](../../scripts/phase24/sfapi.py)) |
| Long async work, retries, a local write-ahead journal | Governor limits | ✓ The worker already exists ([tasks.py](../../migration-service/app/workers/tasks.py)) |
| Durable state that users can see and that outlives the service | ✓ Custom objects and Files | Writes them |
| Console display | ✓ LWC and Apex | — |

**Decision (D-165): Python.** A new package `migration-service/app/automation/` does discovery, snapshot, backup,
deactivation, restore and recovery. It also has a **standalone command-line tool**, so a restore never depends on a
batch or on FastAPI.

Salesforce keeps the snapshot and the journal: 4 custom objects plus a File. The console shows the window state. A
scheduled Apex watchdog raises an alert when a window is left open.

## 4. How each type is switched off and back on (D-169)

All validation rules and workflow rules go out in **one Metadata API deploy for each step**. Triggers go in a
**separate deploy**, because a production deploy that contains Apex must run tests. Restore always deploys **the
original retrieved files, unchanged**.

| Type | Discover (Tooling API) | Capture | Switch off | Restore | Check |
|---|---|---|---|---|---|
| Validation rule | `ValidationRule` where `Active = true` and `NamespacePrefix = null`, with its object | Retrieve `ValidationRule:Object.Name`; sha256 of the file | Deploy with `<active>false</active>` (no tests needed, also in production) | Deploy the original file | `Active` matches the snapshot |
| Workflow rule | `WorkflowRule` (`Metadata.active`) | Retrieve `WorkflowRule:Object.Name` | Deploy with `<active>false</active>` | Deploy the original file | Same |
| Apex trigger | `ApexTrigger` where `Status = 'Active'`, unmanaged; API version, body hash | Retrieve the `.trigger` and its `-meta.xml` | Deploy the same body with `<status>Inactive</status>`. Test level `AUTOMATION_APEX_TEST_LEVEL`: RunLocalTests or RunSpecifiedTests in production, NoTestRun in cpq2rca | Deploy the original `.trigger` and meta | `Status = Active`, and the body hash is unchanged |
| Record-triggered flow and Process Builder | Tooling `FlowDefinition` (ActiveVersionId, LatestVersionId) and **every** `Flow` version (Id, VersionNumber, Status, ApiVersion, LastModifiedDate) | Retrieve the active version's flow file, kept for disaster recovery only | Tooling PATCH `FlowDefinition.Metadata.activeVersionNumber = 0` | PATCH back to the **version number in the snapshot**. This restores the exact version that was active, not the latest | `ActiveVersionId` matches the snapshot |
| ~~CPQ "Triggers Disabled"~~ | Dropped (D-172): the protected setting can't be read or written through the API (section 15.3) | — | — | — | — |
| Managed validation rules and triggers; scheduled, platform-event and screen flows | Discovered | Captured | **Not touched** (report only) | — | — |

**CPQ "Triggers Disabled": dropped (D-172).** The spike found it in a protected package setting that the API can't read
or write (section 15.3). CPQ's triggers are reported as Managed.

**Apex triggers are read with the standard REST query**, not the Tooling API, which refuses `ApexTrigger` for the
integration user (section 15.2). Flows and validation rules are read with the Tooling API.

## 5. Discovery scope (D-166, D-168)

- **Objects in scope:** the objects of section 2, kept in the custom metadata type `Automation_Scope_Object__mdt`, so
  the list can change without code.
- **Never in scope:** `Migration_Batch__c`, `Migration_Job__c`, `Migration_Field_Mapping__c` and the 4 objects of
  section 7.
- **Exclusion list:** custom metadata `Automation_Exclusion__mdt` (Type, Full Name, Reason). It is seeded with
  `ContractRecordTypeTrigger` and `MIGTEST_Reject_Qty_13`, plus the flows and triggers that 41b proves the migration
  needs.
- **Every run writes a discovery report.** Each automation found is tagged Deactivate, Excluded, Managed or Report
  only, so nothing is switched off without a trace and nothing in scope is missed silently.

## 6. Snapshot

- **One `Automation_Snapshot__c` for each window.** A window is opened by the first batch and closed by the last one
  (section 9).
- **Immutable once Verified.** A restore reads only the snapshot, never the live org.
- **Integrity:**
  - each component keeps the sha256 of its retrieved file;
  - the snapshot keeps the sha256 of `original.zip` (41e: the restore also checks the backup against the component
    records, section 18.2);
  - a restore refuses to run when a hash does not match.
- **Drift check** (as built in 41e, D-176, section 18.2: by hash, not by LastModifiedDate): before restoring, each
  component's live content is compared with its captured form and its switched-off form. If it is neither, someone
  changed it during the window:
  - the component is marked Drifted and is not overwritten;
  - everything else is restored;
  - the snapshot waits for your decision.

## 7. Data model

All four objects are custom objects in Salesforce. A local SQLite copy of the journal is written first (section 8).

**`Automation_Snapshot__c`** (auto number `AS-{00000}`)

| Field | Content |
|---|---|
| `Status__c` | Capturing, Captured, Verified, Deactivating, Active Window, Restoring, Restored, Restore Failed, Drifted, Abandoned |
| `Org_Id__c`, `Opened_By_Batch__c` (lookup to Migration_Batch__c) | Where the window was opened, and by which batch |
| `Lease_Holders__c` (long text, JSON list of batch Ids), `Lease_Expires_At__c`, `Last_Heartbeat_At__c` | The lease (section 9) |
| `Captured_At__c`, `Deactivated_At__c`, `Restored_At__c` | Timeline |
| `Component_Count__c`, `Deactivated_Count__c` | Counts |
| `Backup_File_Id__c` (ContentVersion), `Backup_Sha256__c` | The backup (section 8) |
| `Restore_Check_Deploy_Id__c`, `Deactivate_Deploy_Ids__c`, `Restore_Deploy_Ids__c` | Deploy evidence |
| `Test_Level__c`, `Service_Version__c`, `Error__c` | Context |

**`Automation_Component__c`** (master-detail to Snapshot)

| Field | Content |
|---|---|
| `Type__c` | ValidationRule, WorkflowRule, ApexTrigger, Flow, ProcessBuilder, CpqTriggerSetting |
| `Full_Name__c`, `Object__c`, `Namespace__c`, `Salesforce_Id__c` | Identity |
| `Action__c` | Deactivate, Excluded, Managed, ReportOnly |
| `Original_Active__c`, `Original_Active_Version__c` (flows) | The state to restore |
| `State__c` | Captured, Deactivated, Restored, Failed, Drifted, Skipped |
| `Original_Sha256__c`, `Deactivated_Sha256__c`, `Original_Last_Modified__c`, `Post_Deactivate_Last_Modified__c` | Integrity and drift |
| `Unique_Key__c` (unique) | `snapshot|type|fullName` |

**`Automation_Version__c`** (master-detail to Component): one row for each flow version, one row for each trigger,
validation rule or workflow rule.
- **Version details:** `Version_Number__c`, `Version_Salesforce_Id__c`, `Status__c`, `Api_Version__c`,
  `Is_Active__c`, `Last_Modified_Date__c`, `Last_Modified_By__c`.
- **File content:** `Metadata_Excerpt__c` (long text, up to 131,072 characters). The full file is in the backup zip.

**`Automation_Execution_Journal__c`** (master-detail to Snapshot)
- **Fields:**
  - `Sequence__c`, `Step__c`, `Status__c` (Started, Succeeded, Failed), `Attempt__c`;
  - `Component__c` (optional), `Batch__c`;
  - `Deploy_Id__c`, `Request__c`, `Response__c`;
  - `Started_At__c`, `Ended_At__c`, `Idempotency_Key__c` (unique).
- **Steps, in order:**
  1. DISCOVER, RETRIEVE, BACKUP;
  2. RESTORE_CHECK;
  3. LEASE_OPEN or LEASE_JOIN;
  4. DEACTIVATE, VERIFY_OFF;
  5. LEASE_RELEASE;
  6. DRIFT_CHECK;
  7. RESTORE, VERIFY_ON;
  8. RECOVER.

**Changes to existing metadata:**
- **`Migration_Batch__c`:**
  - new lookup `Automation_Snapshot__c`;
  - new `Status__c` values "Preparing Org" and "Restoring Org".
- **New batch error codes:** `AUTOMATION_PREP_FAILED` and `AUTOMATION_RESTORE_FAILED`.

**Local SQLite:** `migration-service/data/automation.db`, next to `requests.db`, with the tables `journal` and
`window`.

## 8. Backup, and the gate before anything is switched off (D-170)

**Three copies. Each one can be restored without the service:**
1. **`original.zip`**: the retrieved package, exactly as the org returned it, with its `package.xml`.
   - It can be deployed as-is with `sf project deploy start --metadata-dir`.
   - It also holds `restore_plan.json`, which lists the flow versions to reactivate.
2. **A Salesforce File** (ContentVersion) on the snapshot record, with its sha256 on the record.
3. **A local copy** in `AUTOMATION_BACKUP_DIR/<AS-nnnnn>/`: `original.zip`, `snapshot.json` and the discovery report.

**Manual runbook** (written in 41e): restore by hand with the sf CLI, by deploying the metadata and running
`sf data update record --use-tooling-api` for each FlowDefinition. It covers the case where both the service and the
console are unavailable.

**State machine:**

`DISCOVER → RETRIEVE → BACKUP (File + local, hashes) → RESTORE_CHECK → Verified → DEACTIVATE → VERIFY_OFF → Active Window → … → DRIFT_CHECK → RESTORE → VERIFY_ON → Restored`

**RESTORE_CHECK proves the way back before anything is switched off:**
- a **check-only deploy** of `original.zip` at the production test level;
- a dry run of the flow restore plan, which checks that every version Id still exists.

**The gate.** `engine.deactivate()` changes nothing and raises unless all of these hold:
- the snapshot is Verified;
- the backup is in both stores, with matching hashes;
- RESTORE_CHECK succeeded;
- the component is Captured;
- the local journal row is written.

**Write-ahead journal.** Every step is written to the local SQLite journal **before** the org call, and to
`Automation_Execution_Journal__c` after it. A crash between the two can always be reconciled.

## 9. Around every batch (D-167)

- **Switch:** `AUTOMATION_CONTROL_ENABLED` in [config.py](../../migration-service/app/core/config.py), **default
  false**, like the other switches. When it is off, every batch behaves exactly as today.
- **Hooks:**
  - `run_batch` ([tasks.py](../../migration-service/app/workers/tasks.py)) and `run_contract_batch`
    ([contract_tasks.py](../../migration-service/app/workers/contract_tasks.py)) run inside
    `async with automation_window(batch_id)`.
  - The restore runs **after the reprice**, in the existing `finally`, before `status.finish_batch`.
- **Lease:**
  - The first batch opens the window: snapshot, then switch off.
  - A batch that starts while the window is active **joins** it.
  - Each batch releases its hold when it ends. The **last** one restores.
  - An in-process lock orders open and close. That is enough because the service is one process (D-47). As built
    (41f): a thread lock, because batches run as plain functions in worker threads (section 19).
  - A heartbeat renews `Lease_Expires_At__c` while any batch runs.
- **If preparing the org fails:**
  - whatever was already switched off is restored at once;
  - the batch fails with `AUTOMATION_PREP_FAILED`, and no job is touched;
  - Retry Failed works as before.
- **If restoring the org fails:**
  - the migration results stay;
  - the batch ends Completed With Errors;
  - the snapshot becomes Restore Failed, the console shows a red banner, and the watchdog sends an alert.

**In production, each Apex deploy runs tests**, so every batch spends extra minutes preparing and restoring. The lease
limits this to one deploy pair while batches overlap. RunSpecifiedTests with a configured test list shortens it.

## 10. Python design: `migration-service/app/automation/`

| Module | Responsibility |
|---|---|
| `models.py` | Dataclasses `Component`, `Version`, `Snapshot`, `JournalEntry`; enums |
| `tooling.py` | Tooling query and PATCH, on the existing `SalesforceClient.request` ([auth.py](../../migration-service/app/sf/auth.py)) |
| `metadata_api.py` | SOAP Metadata client on httpx:<br>• `retrieve`, `checkRetrieveStatus`<br>• `deploy(zip, check_only, test_level, tests)`, `checkDeployStatus`<br>• polling like `bulk._wait`<br>It needs a raw URL, because `url()` builds only `/services/data/…` |
| `handlers/base.py` | Protocol `AutomationHandler`: `discover(scope)`, `capture(cmp)`, `deactivate_xml(cmp)`, `restore_ops(cmp)`, `verify(cmp, expected)` |
| `handlers/validation_rule.py`, `workflow_rule.py`, `apex_trigger.py`, `flow.py` (flows and Process Builders), `cpq_setting.py` | One handler for each type (section 4) |
| `discover.py` | Reads the scope and exclusion custom metadata, runs the handlers, writes the discovery report |
| `snapshot.py`, `store.py` | Builds the snapshot and its hashes; writes the 4 objects with `rest.create_records` / `patch_records` ([rest.py](../../migration-service/app/sf/rest.py)) |
| `backup.py` | Zip, sha256, ContentVersion upload, local copy |
| `journal.py` | Local SQLite write-ahead journal, mirrored to `Automation_Execution_Journal__c`; idempotency keys |
| `window.py` | Lease open, join, release, heartbeat; the `automation_window` context manager |
| `engine.py` | The `prepare()` and `restore()` state machine, the gate, compensation |
| `recovery.py` | At startup and on a timer: finds any window that is Active or Restoring whose lease has expired or that has no live holder, and restores it |
| `cli.py` | `python -m app.automation.cli discover \| snapshot \| verify \| deactivate \| restore --snapshot AS-n \| status`. Needs only `.env` and the org |
| `api/automation.py` | `GET /v1/automation/window` and `POST /v1/automation/restore`, with bearer auth like `/v1/mappings` |

**Tests:** pytest with `FakeSF`-style fakes, as in
[test_mapping_api.py](../../migration-service/tests/test_mapping_api.py). They cover:
- each handler's file transforms;
- the gate refusing without RESTORE_CHECK;
- lease join and release;
- recovery from a half-written journal;
- drift.

**Integration user permissions (D-171, section 15.2):**
- **One integration user (your decision).** Its profile is now System Administrator, because flow activation was
  refused with every narrower grant.
- **Decided (D-179):** the permission set `Automation_Control_Integration` is deleted. The profile gives the
  general permissions. Access to the 4 Phase 41 objects, their fields and the 2 batch fields is in
  `Migration_Integration`, the integration user's main permission set.
- **Production:** the test levels for trigger deploys are open (section 15.4).

## 11. Failure handling and recovery

| Failure | Behaviour |
|---|---|
| Retrieve or backup fails | Stop before switching anything off; the batch fails with `AUTOMATION_PREP_FAILED` |
| RESTORE_CHECK fails | Same: nothing is switched off |
| Switching off stops halfway (a deploy is all-or-none, but flows are patched one at a time) | Restore exactly the components the journal shows as Deactivated, then fail the batch |
| The service crashes during the window | At restart, `recovery.py` replays the local and Salesforce journals, re-checks the live org, and restores |
| The service stays down | The watchdog (scheduled Apex, every 15 minutes) sees an expired lease on a snapshot that is not Restored and sends an alert; you restore with the command-line tool or the runbook |
| The restore deploy fails (for example Apex tests in production) | Retry with backoff, 3 times; then Restore Failed, an alert, and "Restore now" in the console |
| Drift: someone edited an automation during the window | That component is Drifted and is not overwritten; everything else is restored; you decide |
| Two batches overlap | They share the window; only the last one restores |

## 12. Steps (stop for your review after each)

**Before 41b:** Phase 40 is committed and work moves to the branch `phase-41`. That needs your go-ahead.

| Step | What | Writes to the org |
|---|---|---|
| 41a | This design and D-165 to D-170 | No |
| 41b | **Spike in cpq2rca** (every change reversible; your OK first):<br>• switch one unmanaged validation rule off and on with a deploy<br>• set one trigger Inactive and back<br>• move one flow to version 0 and back to the same version<br>• find out whether CPQ "Triggers Disabled" can be written<br>• find which RCA flows and triggers the migration needs (one showcase contract and one ramp quote with them off)<br>• resolve the custom object `01IdN000004j9WH`<br>• confirm the integration user's permissions | Yes, after your OK |
| 41c | Salesforce metadata:<br>• the 4 objects<br>• the 2 custom metadata types, seeded from 41b<br>• the batch fields and values<br>• the permission sets<br>• the watchdog and its tests<br>Check-only validation, then deploy | Deploy, after your OK |
| 41d | Python discovery, snapshot and backup only (nothing switched off); the `discover` and `snapshot` commands; unit tests | Snapshot records only |
| 41e | RESTORE_CHECK, the restore engine, the `restore` command, the drift check and the runbook. Test: restoring a snapshot taken with nothing switched off changes nothing | Check-only deploys |
| 41f | Switching off, the gate, the lease, the batch hooks; switch off by default | Yes, behind the switch |
| 41g | Recovery at startup, the heartbeat, the watchdog alert, and on the Quotes and Contracts tabs a window panel, a red banner and "Restore now" | Deploy, after your OK |
| 41h | End to end with the switch on:<br>• showcase contracts first, then quotes<br>• failure tests (kill the service mid-window, a failing deploy, drift)<br>• `scripts/phase33/regression.py`<br>• TEST-CASES.md and the other docs | Yes |

## 13. Impact on what exists

- **Switch off (the default):** quote migration, contract migration, reprice, Retry Failed and the console behave
  exactly as today.
- **Switch on:** some results can change on purpose. For example, the address flow of D-4 no longer overwrites the
  migrated address. 41h lists every change against [TEST-CASES.md](../TEST-CASES.md), and you decide whether to
  accept it.
- **Not touched:** pricing procedure V3, the context definitions and the mappings (they are not automations in scope).
  CPQ data stays read-only; only the switch for CPQ's own triggers is set.

## 14. Verification

- **Unit tests:** pytest (section 10) and Apex tests for the watchdog and the console window methods.
- **Live in cpq2rca:**
  1. `snapshot`, then `restore` with nothing switched off: no change in the org.
  2. One batch with the switch on:
     - during the run, the components are off (Tooling query);
     - after it, every component matches the snapshot: Active flags, flow ActiveVersionId and trigger body hashes.
  3. Kill the service during the window and start it again: recovery restores.
  4. Restore by hand from the File alone, with the runbook.
  5. Showcase catalog and `scripts/phase33/regression.py`: no unexplained difference.

## 15. 41b spike results (14 December 2026)

**What was run:** [scripts/phase41/spike_automation.py](../../scripts/phase41/spike_automation.py), as the migration
integration user (JWT), with the SOAP Metadata API and the Tooling API. Every call is logged to
`scripts/phase41/out/spike.jsonl`.

**Test subjects:**
- the validation rule `QuoteLineItem.MIGTEST_Reject_Qty_13`;
- the trigger `ContractRecordTypeTrigger`;
- the flow `RLM_Update_Quote_Billing_Info_From_Opportunity_Account`.

No migration was running.

### 15.1 Switch-off and restore: proven for all three types

| Step | Result |
|---|---|
| Capture | Tooling state, plus a retrieve of the rule (in `objects/QuoteLineItem.object`) and the trigger (`.trigger` and `-meta.xml`), with a sha256 for each file |
| RESTORE_CHECK | Check-only deploy of the original zip: Succeeded (`0AfdN00000KraOPSAZ`) |
| Switch off | Deploy with the rule's `<active>false</active>` and the trigger's `<status>Inactive</status>`: Succeeded (`0AfdN00000KraWTSAZ`). Flow: Tooling `FlowDefinition` PATCH `activeVersionNumber = 0` returned 204 |
| Check off | Rule `Active = false`, trigger `Inactive`, flow `ActiveVersionId = null` |
| Restore | Deploy of the original zip, unchanged: Succeeded (`0AfdN00000KraY5SAJ`). Flow PATCH back to version 1 returned 204 |
| Check on | State equals the capture. **The flow is back on the same version record `301dN000010lJWSQA2`; no new version was created.** A fresh retrieve is **byte-identical** to the backup (all 4 files) |

Two earlier runs failed partway, because flows were refused (15.2). In both, the `finally` block restored the rule and
the trigger, and the check showed the original state. The automatic restore worked on a real failure.

### 15.2 Integration user access (D-171)

| Finding | Evidence |
|---|---|
| The Tooling API refuses `ApexTrigger` and `ApexClass` for this user ("sObject type is not supported"). The standard REST query reads them (Status, body length, API version) | So trigger state is read with the standard query; the change itself goes through the Metadata API |
| Validation rules and triggers need: Modify Metadata, Customize Application, Author Apex, View Setup, API Enabled | Plus what Salesforce requires with them: View Roles (Author Apex) and Manage Custom Permissions (Customize Application) |
| **Flows:** the `FlowDefinition` PATCH was refused ("You don't have access to create, update, or delete flows of type AutoLaunchedFlow") with the permission set alone, with Activate System Mode Flows, and **even with Modify All Data** | There is no `ManageFlow` permission in this org. The org silently dropped Activate System Mode Flows. A Metadata API deploy of the `FlowDefinition` was refused too. A check-only deploy of the flow file with `<status>Obsolete</status>` passed, but was not used: it could create new versions |
| **Worked:** the integration user's profile changed from *Minimum Access - Salesforce* to **System Administrator** (your decision: one integration user) | The JWT login still works. The full spike passed |

**What was granted in cpq2rca (dev-org rule; recorded here):**
- The permission set `Automation_Control_Integration` was created and assigned to `migration.integration@…`.
  - It holds the permissions above, plus Modify All Data and View All Data, and the 34 permissions Salesforce requires
    with Modify All Data (reports, dashboards, topics, leads, forecasts and others).
  - It was set by direct record update (`0PSdN00000EqUjVWAV`). The Metadata API deploy silently dropped Modify All Data
    until all its dependencies were listed.
- The integration user's profile is now **System Administrator**. That reverses the Phase 12 least-privilege rule
  ("no Modify/View All Data"): your decision on 14 December 2026.
- ~~Open, for 41c: keep or remove the extra permissions~~ **Decided (D-179):** the set is deleted; its object and field
  access moved to `Migration_Integration`.
  Should the set be kept as the documented minimum, or removed?

### 15.3 CPQ "Triggers Disabled": dropped from scope (D-172)

- `SBQQ__GeneralSettings__c` exists but is a protected package setting: "sObject type is not supported" when read
  through the API. Other likely names do not exist.
- `SBQQ.TriggerControl` lasts only one Apex transaction. The migration writes through the REST API, so it can't use it.
- **Your decision:** drop it from scope. CPQ triggers appear in the discovery report as Managed. The migration never
  writes `SBQQ__` objects.

### 15.4 Production: switching off a trigger whose tests rely on it

- A check-only deploy of the switched-off trigger with RunSpecifiedTests `ContractRecordTypeTest` **failed**:
  "Expected: CPQ_Contract, Actual: RCA_Contract". The test relies on the trigger.
- Earlier, while the user had Minimum Access, the same check failed inside `AccountTrigger` on Opportunity field
  access, because tests run as the deploying user. With System Administrator that failure is gone.
- **Consequence:** in production, where a deploy containing Apex must run tests, a trigger can be switched off only if
  the tests run do not rely on it. In cpq2rca (NoTestRun) this doesn't apply.
- **Open, before any production use:** test levels and test lists for each trigger, rehearsed in a sandbox. Not
  blocking 41c to 41h.

### 15.5 What the migration needs to stay on (read from the flows and triggers)

| Automation | What it does | Proposal |
|---|---|---|
| `RLM_Submit_Order_on_Activation` (Order, update, Status) | Calls `createOrUpdateAssetFromOrder` when an order is activated: the assetization the contract migration waits for (`_wait_for_assets`) | **Exclude (keep on)** |
| `RLM_Set_Asset_Parent_From_Relationship` (AssetRelationship, create) | Sets the parent asset from the bundle relationship | **Exclude**: part of the asset structure RCA builds |
| `RLM_Update_Asset_Pricing_Source_if_Price_Revision` (Asset, create/update) | Sets the asset's pricing source after a price revision | **Exclude**: keeps migrated assets the same as native ones for later amendments |
| `ContractRecordTypeTrigger` | Moves an in-place contract to the RCA record type (D-160) | **Exclude** |
| `MIGTEST_Reject_Qty_13` | Test rule for compensation (D-29) | **Exclude** |
| `RLM_Update_Quote_Billing_Info_From_Opportunity_Account` (Quote, create) | Overwrites the migrated billing and shipping address (D-4) | **Switch off**: the migrated address is then kept, as CPQ had it |
| `RLM_Order_to_Billing_Schedule_Flow` (Order, update) | Creates billing schedules (billing, out of scope D-113) | **Switch off** |
| `RLM_QuoteLineItemRampTrigger` (QuoteLineItem, before insert/update) | Copies ramp mode, discount and uplift from the line group. The loader does **not** need it: it works around it (D-6, and it clears the uplift the trigger writes, `load_plan.py:235-246`) | **Switch off**; check the ramp quotes (TQ-14 to TQ-20) in 41h |
| `RLM_QuoteItemTrigger` (QuoteLineItem, before insert) | Copies the constraint-engine node status from the source asset onto amendment lines (Phase 34) | **Switch off**; check the amendment quotes in 41h |
| `Price_Override_Not_Negative` (QuoteLineItem) | Validation | **Switch off** |
| `AccountTrigger`, the 6 `Renewal_Cross_Sell_Rule__c` rules | On objects the migration doesn't write | Out of scope |

**The exclusion list for `Automation_Exclusion__mdt` (41c) is the first five rows above, for your confirmation.**

## 16. 41c: Salesforce metadata (deployed 14 December 2026)

**Deploy.**
- Validation `0AfdN00000KrQFOSA3`: 102 of 102 components, 44 of 44 tests. The tests ran were
  `AutomationWatchdogTest`, `MigrationConsoleControllerTest`, `ContractMigrationControllerTest`,
  `MigrationDispatchQueueableTest` and `MigrationRepriceTest`.
- Quick deploy `0AfdN00000KrbltSAB`.
- `AutomationWatchdog` has 98 % code coverage (5 of 5 tests).

| Item | What was deployed |
|---|---|
| `Automation_Snapshot__c` (`AS-{00000}`, sharing Read) | The fields of section 7, plus:<br>• `Verified_At__c` (when RESTORE_CHECK passed)<br>• `Last_Alert_At__c` (watchdog)<br>• `Component_Count__c` and `Deactivated_Count__c` as **roll-up summaries** (all components; components in State Deactivated), so the counts can't drift from the rows |
| `Automation_Component__c` (`AC-{000000}`, master-detail) | The fields of section 7, plus `Exclusion_Reason__c` and `Error__c`. `Unique_Key__c` is a unique external Id |
| `Automation_Version__c` (`AV-{000000}`, master-detail to Component) | The fields of section 7, plus `Sha256__c`. `Status__c` is text, because flow and trigger statuses differ |
| `Automation_Execution_Journal__c` (`AJ-{0000000}`, master-detail) | The fields of section 7. `Idempotency_Key__c` is a unique external Id |
| `Migration_Batch__c` | • `Automation_Snapshot__c` (lookup)<br>• `Automation_Error__c` (long text, new: where a batch's prepare or restore error is written)<br>• `Status__c` gains Preparing Org and Restoring Org. The console treats only Dispatch Failed, Completed and Completed With Errors as final, so it keeps polling through them |
| `Automation_Scope_Object__mdt` | Fields: Object API Name, Active, Reason. 15 records: Quote, QuoteLineItem, QuoteLineGroup, QuoteLineRelationship, QuoteLineItemAttribute, QuoteAction, Contract, Order, OrderItem, OrderAction, OrderItemRelationship, AppUsageAssignment, Asset, AssetRelationship, AssetContractRelationship |
| `Automation_Exclusion__mdt` (D-174) | Fields: Type, Full Name, Reason, Active. 4 records:<br>• `ContractRecordTypeTrigger`<br>• `RLM_Submit_Order_on_Activation`<br>• `RLM_Set_Asset_Parent_From_Relationship`<br>• `RLM_Update_Asset_Pricing_Source_if_Price_Revision`<br>Admins can change them in Setup, or through a deploy from `force-app/main/default/customMetadata/` |
| Custom notification type `Automation_Window_Alert` | The watchdog's bell notification |
| `AutomationWatchdog` (+ test) | The rules of section 11:<br>• alerts on a Deactivating, Active Window or Restoring snapshot whose lease has expired, and on Restore Failed or Drifted<br>• recipients: the `Migration_Admin` users and the batch requester<br>• at most once an hour per snapshot<br>• alert only; it never restores<br>• `scheduleEvery15Minutes()` makes 4 hourly jobs, because Apex cron has no minute step. **Not scheduled yet: that is 41g** |
| Permission sets | • `Automation_Control_Integration` (**deleted later, D-179**; this access is now in `Migration_Integration`): create, read and edit on the 4 objects, field edit on every field (roll-ups read only), and the 2 batch fields<br>• `Migration_Admin` and `Migration_Console_User`: read only, for the console panel of 41g |

**Checked live as the integration user:**
- it reads both custom metadata types: 4 exclusions and 15 objects;
- it creates a snapshot and a component: the roll-ups show 1 and 1;
- it deletes them again.

**`MIGTEST_Reject_Qty_13` was deleted from cpq2rca, at your request (D-173).** It was deleted by a destructive deploy
through `sf project delete source`. The `test-metadata/` package directory, which held only that rule, went with it:
- removed from `sfdx-project.json` and from the README;
- the spike script now uses `Price_Override_Not_Negative`.

The Phase 4 doc and the `scripts/apex/phase4_*` scripts still mention the rule, as history.

## 17. 41d: discovery, snapshot and backup (run in cpq2rca 14 December 2026)

41d reads automations and writes only the Phase 41 records and one File. **Nothing is switched off.** The code is in
`migration-service/app/automation/`:

| Module | What it does |
|---|---|
| `models.py` | `Component` and `Version`, the type, action and kind constants, `Unique_Key__c` = `snapshot|type|fullName` |
| `org.py` | Queries (REST and Tooling, paginated), retrieve, record create and update, File upload and download |
| `metadata_api.py` | SOAP Metadata API retrieve (`/services/Soap/m/68.0`); a retrieve with problem messages raises `RetrieveIncomplete`. Deploy comes in 41e |
| `handlers.py` | One handler per type (section 4): `discover` and `fingerprint`. A fingerprint is the sha256 of that component's own part of the retrieved file: its `<validationRules>` or `<rules>` block, the `.trigger` with its `-meta.xml`, or the `.flow` |
| `discover.py` | Reads both custom metadata types; classifies each automation, in this order: namespace → Managed; scheduled or platform-event flow → ReportOnly; on the exclusion list → Excluded; otherwise Deactivate. Refuses an empty scope. Lists exclusions that matched nothing |
| `journal.py` | Local SQLite write-ahead journal (`data/automation.db`), each step written **before** the org call, then mirrored to `Automation_Execution_Journal__c` by `Idempotency_Key__c` (a duplicate counts as mirrored) |
| `backup.py` | `restore_plan.json`, the bundle (original.zip untouched, snapshot.json, discovery.json, manifest.json with each file's sha256), local write that never overwrites, read-back check |
| `store.py` | Writes the snapshot, its components and their versions |
| `snapshot.py` | `capture()`: check the org → snapshot Capturing → DISCOVER → RETRIEVE + fingerprints → components and versions → BACKUP (local copy checked, File uploaded, then downloaded again and compared) → Captured. Any failure marks the snapshot **Abandoned** with the error, and re-raises |
| `cli.py` | `python -m app.automation.cli discover [--json] \| snapshot \| status [--snapshot AS-n]` |

Unit tests: `tests/test_automation_capture.py`, 14 tests with a fake org. The whole service suite passes (197).

**Found while running live, and fixed:**
- **A packaged flow's `DurableId` is its name, not an Id** (`runtime_industries_recurrence__Orch`). The first live
  discover put it in the version query and the org refused it (`INVALID_QUERY_FILTER_OPERATOR`). Versions are now
  read only for real `300…` Ids. Packaged flows are Managed and never switched off, so they keep no version rows.
- **The same flow broke the first capture, `AS-00001`:** its namespace (29 characters) didn't fit `Namespace__c`
  (15), and its name-like DurableId didn't fit `Salesforce_Id__c` (18), so the component insert was rejected with
  `STRING_TOO_LONG`. Fixes:
  - `Namespace__c` widened to 80 and deployed to cpq2rca;
  - `Salesforce_Id__c` is written only when the value is an Id;
  - a new test checks every row against the field lengths in `force-app`.

  `AS-00001` stayed as evidence that the failure path works live: it is **Abandoned**, with the error on the record,
  no components, and no File.

**The live capture, `AS-00002`** (`a1UdN000000XmYvUAK`):

| Check | Result |
|---|---|
| Status | Captured, 14 December 2026 16:51 UTC |
| Components | 22 (roll-up). Deactivated count 0 |
| Deactivate (5) | `RLM_QuoteItemTrigger`, `RLM_QuoteLineItemRampTrigger`, flows `RLM_Order_to_Billing_Schedule_Flow` v1 and `RLM_Update_Quote_Billing_Info_From_Opportunity_Account` v1, validation rule `QuoteLineItem.Price_Override_Not_Negative`. Each has its original sha256 and one active version row |
| Excluded (4) | The 4 records of D-174. No exclusion matched nothing |
| Managed (10) | SBQQ triggers `ContractAfter`, `ContractBefore`, `OrderProductTrigger`, `OrderTrigger`; 5 SBQQ validation rules on Order and OrderItem; flow `runtime_industries_recurrence__Orch` |
| ReportOnly (3) | Scheduled flows `RLM_Auto_Renew`, `RLM_OrchestrateUsageManagement`; platform-event flow `RLM_Platform_Event_CreateAssetOrderEvent_Stamp_Asset_Renewal_Info` |
| Journal | DISCOVER, RETRIEVE (retrieve `09SdN0000036JMPUA2`), BACKUP: all Succeeded |
| Backup, Salesforce | File `068dN000007uyn3QAA` on the snapshot, read back identical |
| Backup, local | `migration-service/data/automation/AS-00002/`: original.zip, restore_plan.json, snapshot.json, discovery.json, manifest.json and the bundle zip (`data/` is not committed) |
| `original.zip` sha256 | `0c56ad0d097152ab1f8e9ecafbae0e7f4599464b9694407c783deb7dbdfa14aa`, on the record as `Backup_Sha256__c` |

The manual sf CLI steps in `restore_plan.json` are marked "tested in 41e runbook": they are not proven yet.

## 18. 41e: RESTORE_CHECK, drift check and restore (run in cpq2rca 14 December 2026)

### 18.1 A fix to the 41d backup (D-175)

The 41d `original.zip` also held the flow XML. Deploying it unchanged, as the restore plan said, would have deployed
the flows too, and a flow deploy can create a new flow version. Flows are restored only by reactivating the captured
version number.

**What changed:**
- Capture now makes two retrieves:
  - `original.zip`: validation rules, workflow rules and triggers. This is what a restore deploys, unchanged.
  - `flows.zip`: the flow XML, for disaster recovery only. Never deployed.
- Snapshots record `Service_Version__c = phase-41e`.
- A restore refuses a `phase-41d` snapshot (`AS-00002`). Nothing was ever switched off with it.

### 18.2 How a restore decides (D-176)

A restore reads what to bring back from the backup, never from the live org. It reads the live org only to see each
Deactivate component's present state:

| State | Rule or trigger | Flow | What the restore does |
|---|---|---|---|
| **on** | A fresh retrieve gives the captured sha256 | The captured version is active | Nothing: State Restored |
| **off** | The sha256 equals the switched-off form: the one recorded by the switch-off (41f, `Deactivated_Sha256__c`) or the one computed from the original (`<active>false</active>`, `<status>Inactive</status>`) | No active version | Restores it |
| **drifted** | Anything else: edited, or no longer in the org | Another version active, or the captured version is gone | **Not touched.** State Drifted, the reason in Error; the snapshot ends Drifted |

**This replaces the LastModifiedDate comparison of section 6.** A hash says exactly whether the content is the captured
one; a date does not.

**Restoring:**
- Rules and triggers are deployed from `original.zip`:
  - unchanged when every one of them is off;
  - otherwise as a package cut from it, holding only the ones to restore, so a drifted one is left out.
- The test level is `AUTOMATION_APEX_TEST_LEVEL` (with `AUTOMATION_APEX_TESTS`) when the package holds a trigger.
  Rules alone use NoTestRun.
- Flows: Tooling `FlowDefinition` PATCH to the captured version number.
- Each deploy and each flow is tried up to `AUTOMATION_RESTORE_ATTEMPTS` (3) times, with a wait of attempt ×
  `AUTOMATION_RETRY_BACKOFF_S` (30 s) between tries. Each attempt is in the journal.
- VERIFY_ON then checks every component again.

**Result:**
- Restored: everything is on.
- Drifted: something was left alone, and nothing failed.
- Restore Failed: something could not be brought back.
- Running `restore` again is safe: what is on is skipped.

**Before anything is read from the backup, it is checked:**
- the local copy or the Salesforce File matches its manifest;
- `original.zip` matches the record's Backup SHA-256;
- each component's file matches its sha256;
- the backup's `snapshot.json` agrees with the component records (sha256, flow version).

`--source auto` uses the local copy and falls back to the File, and says so. RESTORE_CHECK needs **both** copies,
valid and identical.

**RESTORE_CHECK (`verify`)** takes the snapshot from Captured to Verified. It requires:
- both backup copies valid and identical;
- every Deactivate component still **on**, as captured (otherwise: take a new snapshot);
- a check-only deploy of `original.zip` at the restore test level;
- every captured flow version still present.

A failure leaves the snapshot Captured, with the reason in Error.

**The journal** continues the snapshot's sequence across runs (capture, check, restores), so `Sequence__c` and the
idempotency keys never repeat.

### 18.3 Code and tests

| Module | What changed |
|---|---|
| `metadata_api.py` | `deploy()` (check-only or real, all or none, test level and tests) and `DeployResult` |
| `org.py` | `deploy()`, `flow_set_active_version()` |
| `handlers.py` | Per type: `paths`, `digest` (the fingerprint, pure), `switch_off` (the transform 41f will deploy); `drop_blocks` cuts an object's file down to some of its rules |
| `backup.py` | `original.zip` and `flows.zip`; `load_local`, `load_bundle`, `components_of`, `deploy_zip`, `package_xml` |
| `journal.py` | `resume()`: a later run continues the snapshot's sequence |
| `restore.py` (new) | `load`, `live_state`, `assess`, `restore_check`, `restore` |
| `cli.py` | `verify --snapshot`, `restore --snapshot [--source auto\|local\|file]`; known refusals print one line |
| `core/config.py`, `.env.example` | `AUTOMATION_APEX_TEST_LEVEL`, `AUTOMATION_APEX_TESTS`, `AUTOMATION_RESTORE_ATTEMPTS`, `AUTOMATION_RETRY_BACKOFF_S` |

**Tests:**
- `tests/test_automation_restore.py`: 19 tests.
- The fake org moved to `tests/automation_fakes.py`. It now keeps a live state that retrieve, deploy and flow
  activation act on.
- Cases covered:
  - check passes; check fails on org change, on a failed deploy, and on one bad copy;
  - restore with nothing off; restore of all three types;
  - a drifted rule; a rule-only restore with no tests; another flow version active; a deleted rule;
  - deploy retry; repeated failure, then a rerun; flow retry;
  - fallback to the File; no usable copy; backup and records that disagree;
  - refused snapshots; the restore plan; the cut package.
- The whole service suite passes (216).

### 18.4 Live in cpq2rca

| Step | Result |
|---|---|
| `snapshot` | `AS-00003` (`a1UdN000000Xn1xUAC`), Captured. Two retrieves (`09SdN0000036JizUAE`, `09SdN0000036JkbUAE`), File `068dN000007uzWDQAY`, `original.zip` sha256 `0b72e1bb…853e` |
| `verify` | Verified. A fresh retrieve gave the captured sha256 for all 5 components. Check-only deploy `0AfdN00000Ks81tSAB` Succeeded (NoTestRun). Both flow versions present |
| `restore --source file`, then `restore` (local copy) | Restored both times. All 5 "already as captured": **no deploy, no flow call, no change in the org** |
| `restore --snapshot AS-00002` | Refused: a 41d snapshot |
| Records | Journal sequence 1 to 9: DISCOVER, RETRIEVE ×2, BACKUP, RESTORE_CHECK, then DRIFT_CHECK and VERIFY_ON twice. 5 components Restored; 17 (Excluded, Managed, ReportOnly) left Captured |

**Runbook** ([Phase-41-Restore-Runbook.md](Phase-41-Restore-Runbook.md)), tested as the admin user with sf CLI 2.155:
- the File was downloaded with `sf api request rest`;
- the hashes matched the record;
- the `--dry-run` deploy of `original.zip` showed all 3 components `Unchanged`;
- the Tooling flow query worked;
- the flow PATCH with the version already active returned 204, with `ActiveVersionId` and `LatestVersionId`
  unchanged;
- the rule and trigger check queries worked.

**Found by testing the runbook:** this sf CLI has no `--metadata-zip` flag. `--metadata-dir` takes the zip. The restore
plan text is fixed. `AS-00003`'s stored `restore_plan.json` still shows the old flag, because backups are never
rewritten; the runbook is the reference.

**Not proven yet: 41f.**
- A real restore deploy and flow reactivation by the engine, after a real switch-off.
- That a live switched-off retrieve gives the same sha256 as the computed switched-off form. 41f records the live one
  in `Deactivated_Sha256__c`, and the restore accepts either.

## 19. 41f: switch-off, the gate and the batch window (run in cpq2rca 14 December 2026)

### 19.1 Switch-off (`deactivate.py`)

**The gate** (`GATE` step). Nothing is switched off unless all of these hold; otherwise it raises `GateClosed` and
changes nothing:
- the snapshot is Verified, with `Verified_At__c`, and a RESTORE_CHECK deploy on record when there are rules or
  triggers;
- both backup copies are valid, identical, and agree with the records;
- every component to switch off is in State Captured and still **on**, exactly as captured;
- no other snapshot is Deactivating, Active Window, Restoring, Restore Failed or Drifted.

**Switching off:**
- **DEACTIVATE:** one deploy of `original.zip` with each rule's `<active>false</active>` and each trigger's
  `<status>Inactive</status>`; then a Tooling PATCH `activeVersionNumber = 0` for each flow.
- **VERIFY_OFF:** checks the org's own flags (`ValidationRule.Active`, `ApexTrigger.Status`, the workflow rule's
  `active`) and each flow's `ActiveVersionId = null`.
- It then records each rule's and trigger's **live** switched-off sha256 in `Deactivated_Sha256__c`, so a restore
  recognises the component as "off". Components go to State Deactivated; the snapshot goes to **Active Window**.

**If anything fails after the first change,** the restore engine runs at once. It brings back what is off and skips
what is still on. Then `PrepFailed` is raised with the outcome ("compensated: snapshot Restored …"). If nothing was
changed yet, the snapshot simply stays Verified, with the reason in Error.

### 19.2 The window (`window.py`) and the batch hooks (`batch.py`)

**`WindowManager.join(batch)`** (the first batch opens the window):
- refuses if another snapshot is still open in the org (for example from a crashed run);
- otherwise runs capture → RESTORE_CHECK → switch-off;
- sets `Opened_By_Batch__c`, `Lease_Holders__c` and `Lease_Expires_At__c` (now + `AUTOMATION_LEASE_MINUTES`), and
  journals LEASE_OPEN;
- a batch that arrives while the window is open joins it (LEASE_JOIN);
- a batch that arrives while the window is **being opened** waits on the lock, so it never writes while automation is
  still on.

**`release(batch)`:**
- journals LEASE_RELEASE;
- the last holder clears the lease and restores.

**Heartbeat:** a background thread renews `Lease_Expires_At__c` and `Last_Heartbeat_At__c` every
`AUTOMATION_HEARTBEAT_S`.

**A thread lock, not asyncio (amends section 9):** `run_batch` and `run_contract_batch` are plain functions that FastAPI
runs in worker threads.

**Hooks** in `run_batch` (quote batches: the chunks, **then the reprice**, are inside the window) and
`run_contract_batch`:

| Step | Batch | Jobs |
|---|---|---|
| `prepare` | Preparing Org → In Progress, `Automation_Snapshot__c` set | – |
| `prepare` fails (window not opened) | `Automation_Error__c` = the reason, then Completed With Errors | Every job **Failed, `AUTOMATION_PREP_FAILED`**, before anything is written to the target. Retry Failed retries them (it retries every Failed job) |
| While the window is open | Stays **In Progress** after the last chunk, until the org is restored (`finish_batch(hold=True)`) | As today |
| `finish` | Restoring Org → final status | – |
| The restore is not clean (Drifted, Restore Failed, or an error) | Completed With Errors, `Automation_Error__c` = what is still off. The migration results stay | – |

**With the switch off (the default):** `prepare` returns at once without reading or writing anything, and every call is
exactly as before. The existing tests prove this unchanged (`test_run_batch_validates_once…`).

**Settings:** `AUTOMATION_CONTROL_ENABLED` (false), `AUTOMATION_LEASE_MINUTES` (30), `AUTOMATION_HEARTBEAT_S` (300).

**Command line:** `deactivate --snapshot AS-n` (the gate, then switch-off) for a manual window.

### 19.3 Tests

`tests/test_automation_window.py`, 17 tests:
- the gate refuses: not Verified, a bad copy, another open window, an org change after the check;
- a round trip of switch-off and restore;
- compensation after a failed deploy, a failed flow, and a switch-off that did not take effect;
- the window: open, join, release, last restores; a window left open blocks a new one; the heartbeat; the lease
  steps in the journal;
- the hooks: off by default, a failed prepare, join and finish, a restore that is not clean;
- every journal step the code writes is a picklist value.

Two guards were broken on purpose and the tests failed: compensation, and "the last holder restores". The whole service
suite passes (233).

### 19.4 Live in cpq2rca

| Run | Result |
|---|---|
| `AS-00004`: `snapshot`, `verify`, `deactivate`, `restore` | Switch-off deploy `0AfdN00000Ks91BSAR` plus 2 flow PATCHes. The sf CLI, as admin, confirmed rule Active false, both triggers Inactive, both flows `ActiveVersionId = null`. Restore deploy `0AfdN00000Ks961SAB` plus 2 PATCHes: rule true, triggers Active, each flow back on **its captured version record** (`301dN000010lJWRQA2`, `301dN000010lJWSQA2`), no new version |
| The switched-off form | For all 3 rules and triggers, the live switched-off sha256 **equals** the one computed from the original. The open point of section 18.4 is closed |
| `AS-00005`: the window, with batches `MB-00076` and `MB-00075` as holders (two completed batches, used only as lookup targets; the batch records were not changed) | Opened by MB-00076; MB-00075 joined. Holders and lease were set, and the heartbeat renewed the lease 40 s later. MB-00076's release left automation off; MB-00075's release restored it. Journal 1 to 19 shows GATE, DEACTIVATE ×3, VERIFY_OFF, LEASE_OPEN, LEASE_JOIN, LEASE_RELEASE ×2, DRIFT_CHECK, RESTORE ×3, VERIFY_ON, with the right batch on each lease step. The org was re-checked as captured afterwards |

**Found and fixed during the live run:**
- **`GATE` was not a value of the restricted `Step__c` picklist.** The row was rejected, and the mirror skipped it
  silently. The local write-ahead journal kept it, so nothing was lost.
  - The value is added and deployed.
  - The stranded row was mirrored from the local journal.
  - A rejected mirror is now logged.
  - A test checks every step name against the picklist.
  - Replaying unmirrored rows automatically is part of 41g recovery.
- **A closed window kept its last lease expiry.** It is now cleared on close.

**Not wired (open, for you):**
- ~~A standalone reprice is not wrapped~~ **Decided (D-178): it stays outside the window**, with org automation on.
  A reprice inside a migration batch is covered.
- **Production test levels** for trigger deploys (section 15.4) remain open.

## 20. 41g: recovery, the restore guard and the console panel (run in cpq2rca 14 December 2026)

### 20.1 Recovery (`recovery.py`, D-180)

The aim is that automation is never left off just because whatever held it went away. A recovery pass runs:
- when the service starts (`main.py` lifespan), **whether or not `AUTOMATION_CONTROL_ENABLED` is on** (D-181);
- then once every `AUTOMATION_HEARTBEAT_S` in a daemon thread;
- on demand, with `python -m app.automation.cli recover`.

A pass looks at the snapshots in Deactivating, Active Window or Restoring and skips the one this process holds. It
restores a window when:

| Case | Why |
|---|---|
| It has no lease | A switch-off or restore stopped part-way |
| Its lease has expired | Nobody renewed it: the service or the command-line holder is gone |
| At startup only: batches held it, and it is not Restoring | Batches run inside the service process (D-47), so they did not survive the restart |

Some windows are left alone:
- A window held from the command line (`manual:<who>`) whose lease is still valid waits until the lease expires.
- A Restoring window whose lease is valid is left alone too, because a command-line restore may still be running.
- Restore Failed and Drifted wait for a person: the watchdog alerts and the console offers "Restore now".

Each recovery first writes a `RECOVER` row to the snapshot's journal, then runs the normal restore with its drift
check. Every pass also mirrors the local journal rows that never reached Salesforce (the open point of section 19.4).
The pass holds the window lock, so it never races a batch that is opening or closing a window.

### 20.2 The restore guard

A restore is refused (`WindowHeld`) in two cases unless it is forced:
- the batches or a person still hold a valid lease;
- another restore is already running (Restoring with a valid lease).

Without the guard, a second migration's `finish`, a command-line restore or "Restore now" could switch automation
back on while a batch is still writing. The last holder's release, compensation and recovery all restore with force,
because by then they know nobody else is writing.

### 20.3 Endpoints and the console panel

| Piece | What it does |
|---|---|
| `GET /v1/automation/window` | Shows what this service process holds: `{open, snapshot, holders}` |
| `POST /v1/automation/restore` | "Restore now". It returns 202 and runs the restore in the background, because a deploy outlasts an Apex callout. It returns 409 while the window is held and force is not set, 404 for an unknown snapshot, 422 for a bad name or a Capturing/Abandoned snapshot, and 403 for another org. The bearer token is required. It works with the switch off, because a window may have been opened from the command line |
| `AutomationWindowController` (Apex) | `getWindow()` reads the open or waiting snapshot straight from Salesforce, so the panel works while the service is down. It returns the status, since when, the lease, the holders (batch names), the components switched off, and whether the window needs attention. `restoreNow()` is for Migration_Admin users only. It calls the service through `callout:Migration_Service`, and a 409 comes back as `{held, detail}` |
| `automationWindowPanel` (LWC) | Placed in `migrationConsole`, after Review Mapping. Shown only while a window is open or waiting. It polls every 20 s. "Restore now" asks for confirmation, and asks again before forcing a held window. If the service is unreachable it points to the runbook |
| `Migration_Console_User` | Has access to the `AutomationWindowController` class |
| Watchdog | `AutomationWatchdog.scheduleEvery15Minutes()` ran in cpq2rca. It created 4 jobs, `Automation Watchdog :00/:15/:30/:45`. The minute in each job name is in the scheduling user's time zone (IST), so ":45" fires at :15 UTC |

The Apex was validated as `0AfdN00000KsDuPSAV` (27 tests passed) and quick-deployed as `0AfdN00000KsDw1SAF`.

### 20.4 Tests

- `tests/test_automation_recovery.py` has 11 tests:
  - recovery after a restart, after an expired lease, and after a switch-off or restore that stopped part-way;
  - recovery never touches this process's own window, a manual window waits for its lease, and Restore Failed and
    Drifted wait for a person;
  - journal replay happens once only;
  - a running restore blocks a second one;
  - "Restore now" on a held window needs force;
  - the endpoints: bearer token, 409, 404, 422, 403, 202.
- `AutomationWindowControllerTest` has 7 tests.
- The whole service suite passes (244).

### 20.5 Live in cpq2rca

| Run | Result |
|---|---|
| `AS-00007`: `snapshot`, `verify` (check-only `0AfdN00000KsDzFSAV`), `deactivate --lease-minutes 1` | Switch-off deploy `0AfdN00000KsE2TSAV` plus 2 flow PATCHes. 5 components were off, and every live switched-off sha256 equals the computed one |
| While the lease was valid | `recover`: "Nothing to recover". A `restore` without force was refused: `WindowHeld: AS-00007 is held by ['manual:LENOVO'] until 18:17:24`. The 18:15 UTC watchdog run did not alert, because the lease was still valid |
| After the lease expired | `recover` restored it: "lease expired … → Restored". The journal reads DISCOVER, RETRIEVE ×2, BACKUP, RESTORE_CHECK, GATE, DEACTIVATE ×3, VERIFY_OFF, **RECOVER**, DRIFT_CHECK, RESTORE ×3, VERIFY_ON. The snapshot is Restored, with holders `[]` and the lease cleared |
| The org afterwards | The sf CLI confirmed: both triggers Active, `Price_Override_Not_Negative` active, both flows on version 1 |

**Not run live:**
- recovery at a real service restart (it is covered offline by the tests);
- "Restore now" from the console through the Named Credential (this needs the service and tunnel running);
- a watchdog bell notification (covered by the Apex tests).

All three were run in 41h (section 21).

~~**Open:** recovery runs only when the switch is on.~~ **Decided (D-181): recovery always runs**, so a command-line
window is restored once its lease expires, even with the switch off. A test checks that the service starts recovery
with the switch off.

## 21. 41h: end to end in cpq2rca (15 December 2026)

For 41h, `AUTOMATION_CONTROL_ENABLED=true` was set in `.env`. The service ran through the Cloudflare tunnel, and the
Named Credential pointed at it. Every run below happened in cpq2rca. 41h was started on 14 December, stopped by a
session break during the kill test, and then run again in full on 15 December. The results below are from the full
run. The first attempt gave the same results.

### 21.1 Runs

| Run | What | Result |
|---|---|---|
| 1 | A contract batch `MB-00080` (TC-09 and TC-10: the only showcase contracts that are not already migrated in place), then 10 s later the full quote batch `MB-00081` (33 quotes) | One window, `AS-00011`. The quote batch joined while the contract batch was opening it, then it held the window alone through its chunks and its reprice. During the window all 5 components were off (sf CLI). After the reprice the batch went Restoring Org, then Completed With Errors, and `AS-00011` was Restored. **Jobs: 30 succeeded, every one with variance 0 and its reprice Succeeded; 5 failed, exactly the expected ones** (TC-09, TC-10, TQ-10, TQ-22, TQ-23). No `Automation_Error__c` |
| 2 | A manual window `AS-00012` (`deactivate --lease-minutes 30`), then the console | `getWindow()` showed the window, its holder `manual:LENOVO` and the 5 components switched off. "Restore now" without force went through the Named Credential and tunnel, got 409, and returned `held: true`. **Drift:** while it was off, `Price_Override_Not_Negative` was redeployed with a changed error message. A forced "Restore now" (202) restored the other 4 components and did **not** touch the rule; the snapshot ended **Drifted**. The watchdog alerted on it (`Last_Alert_At__c` set) and did not alert again on a second run inside the hour. The panel showed "needs attention" with the drift reason. A person's fix (redeploy the captured rule from `original.zip`, runbook) and then a `restore` gave Restored, with all 5 already as captured |
| 3 | **Kill test:** a quote batch `MB-00082` (TQ-01 to TQ-04); the API was restarted once `AS-00013` was Active Window and the batch was In Progress | Startup recovery took over 1 s after the restart: "held by batches of a service that has since restarted". It restored the org 17 s later. Journal: … LEASE_OPEN, **RECOVER**, DRIFT_CHECK, RESTORE ×3, VERIFY_ON. sf CLI: triggers Active, rule active, both flows on version 1 |
| 4 | TQ-01 to TQ-04 again, in a normal batch `MB-00083` | Completed. The reprice completed, all 4 have variance 0, and window `AS-00014` was Restored |
| 5 | **Phase 33 pricing regression** (`scripts/phase33/regression.py`, new sample of 27 migrated quotes and 1 Draft order): reprice and capture with automation on, then again inside the manual window `AS-00015` | `compare h41_on h41_off`: **0 differences over 83 records**. Switching the 5 components off changes no price |
| 6 | The API restarted with the switch back off | The recovery startup pass ran (D-181) |

**Afterwards:**
- No snapshot is open.
- `getWindow()` returns null.
- `AS-00011` to `AS-00015` are all Restored.
- `AUTOMATION_CONTROL_ENABLED` is **false** again in `.env`.

### 21.2 What switching automation off changes

Nothing that the catalog measures:
- The amendment quotes TQ-05/06/07 were migrated with `RLM_QuoteItemTrigger` off (the open point of section 15.5).
  They still equal CPQ and reprice.
- The ramp quotes TQ-14 to TQ-17 were migrated with `RLM_QuoteLineItemRampTrigger` off. They are unchanged.
- TQ-11 succeeds because its base contract was migrated in Phase 39 (TEST-CASES.md). This is not caused by Phase 41.
- The contract happy path (TC-01 to TC-08) was **not** re-run with automation off. Those contracts were migrated in
  place in Phase 39 and can't be selected again (D-158). Re-running them needs a showcase re-seed: `cleanup.py --delete
  --showcase`, then `seed.py`.

### 21.3 Findings

1. **After a restart, the jobs of the dead batch stay at Extracting** (the known gap from the showcase memo). Automation
   is restored, but the batch stays In Progress. In 41h, `MB-00079` and `MB-00082` were closed by hand: jobs Failed /
   `SERVICE_RESTARTED`, batch Completed With Errors. Nothing had been written to the target. **D-108 had already
   deleted the old RCA quotes** when the batch started, so TQ-01 to TQ-04 were left without an RCA quote until run 4.
   **Fixed (D-182):** recovery now fails these jobs (section 21.5).
2. **Closing your own command-line window needs `restore --force`.** A valid `manual:` lease is held against
   everyone, the person who opened it included. **Fixed (D-183):** `release --snapshot AS-n` (section 21.5).
3. The local start scripts block a caller that captures their output, because the API and tunnel inherit the handles.
   This is a tooling note only: run them without capturing.

### 21.4 Not covered

- A restore deploy that fails in the org, with retries and then Restore Failed. This is covered offline only.
- Production test levels for trigger deploys (section 15.4).
- The bell notification itself was not looked at in the UI. The watchdog returned the snapshot and set
  `Last_Alert_At__c`; the Apex tests cover the send.
- A batch that dies while the switch is off. It has no window, so recovery doesn't see it, and its jobs stay stuck
  as before.

### 21.5 Follow-ups: closing dead batches, and `release` (D-182, D-183)

**Recovery closes the batches of a window it restores (`recovery.py`):**
- Before the restore clears the holders, recovery reads the window's batches that are not final: those that hold its
  lease, and those whose `Automation_Snapshot__c` is the window.
- After the restore, even a failed one:
  - each job that is neither Succeeded nor Failed becomes Failed / `SERVICE_RESTARTED`;
  - the batch becomes Completed With Errors, with the reason in `Automation_Error__c`;
  - a reprice in progress becomes Completed With Errors.
- The RECOVER journal row lists the batches.

**`python -m app.automation.cli release --snapshot AS-n [--holder manual:<who>]` (`deactivate.release_manual`):**
- It drops your own command-line hold. The last holder's release restores the window without force.
- It refuses a holder that isn't on the window, a batch holder, and a bad snapshot name.
- The lease expiry stays in place until the restore takes the window, so recovery can't restore it at the same time.

**Tests:** 7 new tests in `tests/test_automation_recovery.py`.
- They check that holders and linked batches are closed, that finished jobs and finished batches are left alone, that
  batches are closed even when the restore fails, that a live window is never touched, and the release cases.
- Two guards were broken on purpose and the tests failed.
- The whole suite passes (251).

**Live in cpq2rca:**

| Run | Result |
|---|---|
| `release` on `AS-00016` (manual window) | `--holder manual:someone-else` was refused ("not held by"). Plain `release` printed "the last holder: restoring" and restored all 5, without force |
| Kill test with the switch on: `MB-00084` (TQ-01 to TQ-04), the API restarted once `AS-00017` was Active Window | Recovery restored `AS-00017` 15 s after the restart, then "batch MB-00084 closed, 4 unfinished job(s) failed". All 4 jobs are Failed / `SERVICE_RESTARTED` ("…while this job was Extracting…"), and the batch is Completed With Errors with the reason |
| Retry Failed on `MB-00084` (`MigrationConsoleController.retryFailed`) | The retry batch completed in window `AS-00018`, and its reprice completed. TQ-01 to TQ-04 succeeded with variance 0 |

The switch is false again, and `AS-00016` to `AS-00018` are Restored.
