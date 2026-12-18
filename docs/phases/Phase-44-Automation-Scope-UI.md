# Phase 44: choose the automation scope in the console, and confirm before migrating (design)

**Status:**
- **44a is done:** the record pages, the tab and the demo script.
- **44b is done** (2026-12-17): the Apex metadata deploy works (section 8).
- **44c is done** (2026-12-17): `GET /v1/automation/preview`, with tests and a live check (section 8a).
- **44d is done** (2026-12-17): the Apex controller, the deploy callback and `Automation_Scope_Change__c`, deployed and checked live (section 8b).
- **44e and 44f are deployed** (2026-12-17, deploy `0AfdN00000Kxz3xSAB`): the Automation settings button and modal, and the confirmation before Migrate Selected and Retry Failed on the Quotes and Contracts tabs. They aren't click-tested yet (section 8c).
- **44g is planned.**
- **Decisions D-206…D-214 are confirmed** (2026-12-17).

**Builds on:** [Phase 41](Phase-41-Automation-Control-Design.md), the automation window. The engine, the safety gate
and the restore are **not changed** by this phase.

**Related pages:**
- [Phase-41-Operations-Guide.md](Phase-41-Operations-Guide.md)
- [Phase-41-Demo-Script.md](Phase-41-Demo-Script.md)
- [DECISIONS.md](../DECISIONS.md), D-206 onwards

---

## 1. Why

On 2026-12-17 the automation window was shown in a dry run before the migration demo. It ran with
`AUTOMATION_CONTROL_ENABLED=true`, on 2 quotes of the Delta Energy account. It worked end to end (section 2). The
manager then asked for three improvements.

| # | Feedback | Today | Wanted |
|---|---|---|---|
| 1 | **Choose the objects in the UI** | The objects whose automation is switched off are the custom metadata `Automation_Scope_Object__mdt`. Only an administrator can change them, in Setup | A Migration Admin picks the objects in the Migration Console and saves |
| 2 | **Explain how to exclude an automation** | The exclusion list `Automation_Exclusion__mdt` is documented only in the Operations Guide (A9) | The list stays in custom metadata, but the UI explains exactly which record to add in Setup, with the Type and Full Name to use |
| 3 | **Show the list before migrating** | The user learns what was switched off only from the yellow panel, after the batch has started | Before a batch starts, the user sees every automation that will be switched off, and every one that stays on and why, and confirms |

---

## 2. Evidence: the dry run of 2026-12-17

| What | Value |
|---|---|
| Batch | **MB-00122**: Migration, 2 quotes, Completed, 2/2 Succeeded, reprice Completed, `Automation Error` empty |
| Window | **AS-00019**: Restored, no error, 22 components in scope |
| Captured → Verified → Deactivated → Restored | 07:03:07 → 07:03:29 → 07:03:46 → 07:07:13 UTC. Automation was off for about **3½ minutes** |
| Switched off and restored | The triggers `RLM_QuoteItemTrigger` and `RLM_QuoteLineItemRampTrigger`; the flows `RLM_Order_to_Billing_Schedule_Flow` and `RLM_Update_Quote_Billing_Info_From_Opportunity_Account` (back to **version 1**); the validation rule `QuoteLineItem.Price_Override_Not_Negative`. All 5 are State **Restored** |
| Kept on | The 4 exclusions: State **Captured**, never touched |
| Journal | 17 steps, all Succeeded: DISCOVER, RETRIEVE ×2, BACKUP, RESTORE_CHECK, GATE, DEACTIVATE ×3, VERIFY_OFF, LEASE_OPEN, LEASE_RELEASE, DRIFT_CHECK, RESTORE ×3, VERIFY_ON |
| Live org afterwards | The triggers are Active, the rule is active, and both flows have active version 1 |

The live "off" state was not observed from outside during the window: the background watcher failed to parse its
query output. The journal step VERIFY_OFF and the Deactivated At timestamp record it.

---

## 3. 44a: record pages, tab and demo script (done 2026-12-17)

Before the demo, the batch record didn't show its window, and the snapshot record showed only Name, Owner and
Currency. These display-only changes were deployed to cpq2rca and are now in the repo.

| Metadata | Change |
|---|---|
| Layout `Migration_Batch__c-Migration Batch Layout` | New section **Org Automation**: `Automation Snapshot` and `Automation Error`, both read-only |
| Layout `Automation_Snapshot__c-Automation Snapshot Layout` | **Sections:** Information, Error, Window and Lease, Timeline, Backup, Deploys, System Information. **Related lists:** Automation Components, Automation Journal, Migration Batches, Files |
| Layout `Automation_Component__c-Automation Component Layout` | **Sections:** Information, Original State, Error. **Related lists:** Automation Versions, Automation Journal |
| CustomTab `Automation_Snapshot__c` | New tab **Automation Snapshots** |
| `Migration_Admin` and `Migration_Console_User` | The tab is Visible |
| Docs | New [Phase-41-Demo-Script.md](Phase-41-Demo-Script.md). Ops Guide A3 and A6 updated, and How-To §15 links the script |

**Notes:**
- Product batches (Product Preview and Product Migration) never open a window (D-193), so their Org Automation
  section stays empty.
- `Deactivated Count` counts the components that are **still** off. It is 5 during a window and 0 once the window is
  Restored.

---

## 4. Design

### 4.1 What stays the same

- **The engine reads the same two lists at every window.** `app/automation/discover.py` `load_config()` reads
  `Automation_Scope_Object__mdt` and `Automation_Exclusion__mdt`. Both stay the only source.
- **The tagging order is unchanged:** Managed → ReportOnly → Excluded → Deactivate.
- **The safety gate is unchanged:** snapshot → backup twice → restore check → switch off → restore. So are the lease,
  recovery and the watchdog (Phase 41, C8).
- **The CLI works as before.** `discover` shows the effect of every change made in the UI.

### 4.2 Scope objects edited in the console (feedback 1)

- **Storage stays custom metadata** (D-207). There is no new object, and the lists keep deploying between orgs, as in
  D-174.
- **Saving.** Custom metadata can't be written with DML. Apex writes it with
  `Metadata.Operations.enqueueDeployment`, an asynchronous metadata deploy, plus a `Metadata.DeployCallback` (D-208).
  - Each row upserts the record `Automation_Scope_Object.<Object>`, with `Object_API_Name__c`, `Active__c` and
    `Reason__c`.
  - **Two calls (D-218, from 44d).** `saveScope` records the changed rows in `Automation_Scope_Change__c` (Queued).
    Then `deployChange` sends that change as one deploy. The two calls are needed because Salesforce won't enqueue a
    metadata deploy in a transaction that also writes a record.
  - The callback records the result on the change. The UI polls `getChange` and shows "Saved, applies to the next
    migration batch", or the deploy error.
  - **Fallback**, if the 44b spike shows the deploy is refused: the service deploys the records as the integration
    user, with its existing Metadata API code (`app/automation/metadata_api.py`).
- **Who can save** (D-209):
  - Only users with `Migration_Admin` can save. This reuses `AutomationWindowController.isAdmin()`.
  - Other console users see the list read-only.
- **Removing an object never deletes anything** (D-209). It sets `Active__c = false`, so the record and its history
  stay.
- **Adding an object:** the API name is checked with `Schema.getGlobalDescribe()`, and a reason is required.
- **No saving while a window is open or waiting** (D-210). Saving is refused when a snapshot is Deactivating, Active
  Window, Restoring, Restore Failed or Drifted. A change would apply only to the next window anyway, and refusing
  avoids "I changed it but nothing happened".

### 4.3 Exclusions: Setup only, explained in the UI (feedback 2)

Exclusions stay in custom metadata and are edited in Setup only (D-211). The UI shows, always:

> To keep an automation **on** during migrations, add a record in **Setup → Custom Metadata Types → Automation
> Exclusion → Manage Records → New**. Set Type = `<type>`, Full Name = `<full name>`, a Reason, and tick Active. It
> applies to the next migration batch.

- **Each Deactivate row in the preview has a Copy name button.** It copies the exact Full Name that the exclusion
  must match, for example `QuoteLineItem.Price_Override_Not_Negative` for a validation rule.
- **A link opens the Setup page.**
- **A warning lists `unmatched_exclusions`.** These are exclusion records whose Type and Full Name match no automation,
  usually a typo. `Discovery.report()` already returns them.

### 4.4 Preview: a new read-only endpoint

`GET /v1/automation/preview`, in `migration-service/app/api/automation.py`, behind the bearer token (D-212).

| Field | Content |
|---|---|
| `enabled` | `AUTOMATION_CONTROL_ENABLED` |
| `report` | `discover(org).report()`: the scope objects, counts by action, and every component (action, type, full name, object, reason). It also includes `unmatched_exclusions` |
| `openWindow` | If a window is open or waiting: its name and status, and its captured Deactivate list from `Automation_Component__c` |

- **It is read-only.** It never writes to the org.
- **Time:** in the dry run, the capture (discovery plus retrieve) took about 16 s. Discovery alone fits easily inside
  an Apex callout, which can wait up to 120 s.
- **Apex:** `AutomationSettingsController.getPreview()` calls it synchronously through
  `callout:Migration_Service/v1/automation/preview`, as `MappingReviewController` already does for `/v1/mappings`.

### 4.5 Confirmation before migrating (feedback 3)

A new `automationConfirmModal` opens when the user clicks **Migrate Selected** or **Retry Failed**, on the Quotes tab
(`migrationConsole.js`: `handleMigrate`, `handleRetry`) and on the Contracts tab (`contractMigrationPanel.js`: the
same two handlers) (D-213).

**What it shows:**
- **When no window is open:**
  - "These **N** automations will be switched off **for the whole org** while this batch runs, about one minute to
    prepare, then for the length of the batch."
  - The Deactivate list, then the Excluded list with reasons.
  - The exclusion note (4.3).
  - The line "The list is read again when the batch starts; the batch record shows what was really switched off."
- **When a window is already open:** "This batch joins the open window **AS-nnnnn**, where these N automations are
  already off." It shows that window's list. The batch doesn't take a new snapshot.

**Buttons:** **Switch off and migrate**, and **Cancel**. Cancel creates no batch.

**Other cases:**

| Case | What happens |
|---|---|
| The switch is off (`enabled = false`) | No modal. The batch starts as today |
| The preview fails (the service can't be reached, or an error) | The error is shown and no batch starts. A batch can't run without the service anyway |
| **Reprice Selected** | No modal: a standalone reprice never opens a window (D-178) |
| A product batch | No modal: product batches never open a window (D-193) |

### 4.6 The settings modal

A new `automationSettingsModal` (a LightningModal, like `mappingReviewModal`), opened by a new console button,
**Automation Settings**.

| Tab | Content |
|---|---|
| **Objects** | One row per scope object: a tick box, the API name, the reason. Below: Add object. For admins only, a **Save** button. A warning when one of today's 15 default objects is unticked (D-214) |
| **What will be switched off** | The preview (4.4), grouped by Deactivate, Excluded, Managed and ReportOnly, with the exclusion note and a Copy name button on each row. It is refreshed after a save |

### 4.7 Permissions

Corrected in 44d (D-219). The earlier statement that read on the custom metadata types "is already given" was
wrong.

- **`Migration_Console_User`:** class access to `AutomationSettingsController` (and `AutomationWindowController`).
  Console users reach the console classes through this set, and admins have it too.
- **Both sets:**
  - `customMetadataTypeAccesses` on `Automation_Scope_Object__mdt`. cpq2rca restricts custom metadata access, and the
    Apex enforces the user's access;
  - read and View All on `Automation_Scope_Change__c`, and read on its 7 fields.
- **Writes to the change record are done in system mode** (`insert as system`, `update as system`), so users keep
  read-only access.
- **Saving additionally needs** the permission that `enqueueDeployment` requires. This is proven for a System
  Administrator only (44b, 44d).

---

## 5. Challenges and risks

| # | Challenge | Mitigation |
|---|---|---|
| 1 | **Custom metadata can't be saved with DML.** An Apex metadata deploy is asynchronous, its result arrives in a callback, and the saving user needs a permission that has not been verified yet | The 44b spike tests it first, as a Migration Admin user. Fallback: the service deploys the records (4.2) |
| 2 | **The preview is not a promise.** The window re-reads the org when it opens, so an automation activated between the preview and the click is still switched off | One line in the modal says so. The snapshot and its components remain the record of what really happened |
| 3 | **Changing the scope changes migration results.** Removing an object such as QuoteLineItem leaves its triggers on during migration, and the Phase 33 regression ran with today's scope. Adding an object can switch off something the migration needs, which is why the 4 exclusions exist | A warning when a default object is unticked. The preview right after saving. After any scope change, run the Phase 33 regression (D-214) |
| 4 | **The impact is org-wide.** Automation is off for every user, not only for this batch | The confirmation says "for the whole org" in its headline |
| 5 | **Production change control.** Editing scope in the UI bypasses a deploy review | Only Migration Admins can save, and the custom metadata records keep LastModifiedBy. **Open question for the manager:** does production need an approval step? |
| 6 | **Concurrent batches.** A second batch joins the open window | Its confirmation shows the open window's list, not a new discovery (4.5) |
| 7 | **Async deploys are awkward to test.** An Apex test can't run a real metadata deploy | The tests cover building the deploy container and the callback separately. The real deploy is proven live in 44b and 44g |

---

## 6. Plan

Stop after each step for review, as in 41c–41h.

| Step | What | Effort |
|---|---|---|
| 44a | Record pages, tab and demo script (section 3) | ✅ Done 2026-12-17 |
| 44b | Spike: as a Migration Admin user, use Apex `enqueueDeployment` to upsert one scope record (for example `AssetContractRelationship`, `Active__c` false and then true). Record the permission it needs, the time it takes and the callback result | ✅ Done 2026-12-17 (section 8) |
| 44c | Service: `GET /v1/automation/preview`, with offline tests on `tests/automation_fakes.py` | ✅ Done 2026-12-17 (section 8a) |
| 44d | Apex: `AutomationSettingsController` (`getScope`, `saveScope`, `deployChange`, `getChange`, `getPreview`), `AutomationScopeDeployCallback`, `Automation_Scope_Change__c`, with tests and permission sets | ✅ Done 2026-12-17 (section 8b) |
| 44e | LWC: `automationSettingsModal` and the console button | ✅ Deployed 2026-12-17 (section 8c) |
| 44f | LWC: `automationConfirmModal` in the 4 handlers (Quotes and Contracts: Migrate Selected and Retry Failed) | ✅ Deployed 2026-12-17 (section 8c) |
| 44g | Live end-to-end check (section 7), then the docs: Ops Guide A6 and A9, How-To §15, and a new demo-script act | About 3 h |

**Total: medium, about 2 working days.**

**Files:**
- **Service:**
  - `migration-service/app/api/automation.py`;
  - a new test `migration-service/tests/test_automation_preview.py`.
- **Apex:** new `classes/AutomationSettingsController.cls` and `AutomationSettingsControllerTest.cls`.
- **LWC:**
  - new `lwc/automationSettingsModal/` and `lwc/automationConfirmModal/`;
  - edit `lwc/migrationConsole/` and `lwc/contractMigrationPanel/`.
- **Metadata:** `permissionsets/Migration_Admin` and `Migration_Console_User`.

---

## 7. Test plan

| # | Test | Expected |
|---|---|---|
| T1 | `pytest`: the preview test, plus the existing automation tests | All pass |
| T2 | The live preview, compared with `cli discover` | The same counts (today 5 / 4 / 10 / 3) |
| T3 | Apex tests in cpq2rca | All pass, with coverage of at least 75% |
| T4 | Settings: untick `AssetContractRelationship`, save | The custom metadata record has `Active__c = false`, and `discover` lists 14 objects. Tick it again and save: 15 |
| T5 | Settings as a non-admin console user | Read-only, no Save button |
| T6 | Settings while a window is open | Save is refused with the reason |
| T7 | Migrate Selected on 1 Delta Energy quote, then **Cancel** | No batch is created |
| T8 | The same, then **Switch off and migrate** | As MB-00122: the snapshot is Restored and the 5 components are Restored |
| T9 | Retry Failed, and the contract Migrate Selected | The same modal |
| T10 | The switch off (`false`) | No modal. The batch starts as before |
| T11 | A second batch while a window is open | The modal says it joins AS-nnnnn |
| T12 | The service is stopped | The modal shows the error, and no batch is created |
| T13 | A typo exclusion record (for example Full Name `RLM_Typo_Flow`) | The settings modal shows it as unmatched. Delete it afterwards |

---

## 8. 44b spike results (run in cpq2rca 17 December 2026)

**Script:** `scripts/phase44/spike_scope_deploy.ps1` with `spike_scope_deploy.apex`. It runs anonymous Apex as the sf
CLI user, polls `DeployRequest`, and reads the record back. The record used is
`Automation_Scope_Object.AssetContractRelationship`. No window was open during the spike.

| Case | What | DeployRequest | Result |
|---|---|---|---|
| A | `Active__c` = false | `0AfdN00000KxeifSAB` Succeeded | The record reads false. `cli discover` lists **14** scope objects, without AssetContractRelationship |
| B | `Active__c` = true | `0AfdN00000KxenVSAR` Succeeded | The record reads true again: back to 15 objects, as before the spike |
| C | A wrong field name, `Activ__c` | `0AfdN00000KxetxSAB` **Failed** | The error is "Automation_Scope_Object__mdt: could not find fields: Activ__c". The record is unchanged (same SystemModstamp) |

**Findings:**
1. **`Metadata.Operations.enqueueDeployment` works for custom metadata records from Apex** in this org. No callback
   is needed to make the change. D-208 holds; the service fallback isn't needed.
2. **Speed.**
   - The enqueue call takes about 4 s, which is mostly the sf CLI.
   - On the server, each deploy starts and completes **within the same second**.
   - The 11–19 s seen end to end was the script's own polling.
   - A UI can expect the change to be visible within a few seconds.
3. **Audit.** Each deploy is a `DeployRequest` with `CreatedBy` = the saving user (Dipti Kalaria here), shown in
   Setup → Deployment Status. This helps challenge 5.
4. **A change takes effect for the next window straight away.** `discover` read the new value at once, as designed.
5. **A failure changes nothing, and the error is precise.**
   - The error is in the deploy result, which Apex can see **only in the callback**: `Metadata.DeployResult`, with its
     component failures.
   - `DeployRequest` is a Tooling object, and console Apex can't query it.
   - So the UI needs the callback to report a failure. Polling the record until it matches tells success, but not why
     something failed.

**Not proven:**
- **A Migration Admin who is not a System Administrator.** The only `Migration_Admin` user in cpq2rca is a System
  Administrator (Customize Application = true), so a lower-privileged saver couldn't be tested. Production needs
  either that test or the rule "savers are administrators".
- **The callback itself.** It needs a deployed class, so it is proven in 44d.

**Where the callback puts the result: D-215, confirmed 2026-12-17.**: a new
custom object, `Automation_Scope_Change__c`, with one record per save.
- **Fields:** requested by, requested at, the requested rows as JSON, the deploy Id, the status (Queued, Succeeded or
  Failed), the error, completed at.
- **How it works:** `saveScope()` creates the record and returns its Id. The callback updates it, and the modal polls
  it.
- **It doubles as the audit trail** of scope changes, for challenge 5.
- **The alternative:** poll the scope records until they match, and treat a 60-second timeout as "check Setup →
  Deployment Status". No new object, but no error message.

The spike left the org exactly as before: AssetContractRelationship is active, with 15 scope objects.

## 8a. 44c results (17 December 2026)

**Built:**
- `GET /v1/automation/preview` in `migration-service/app/api/automation.py`, behind the bearer token. It is read-only.
- `tests/test_automation_preview.py`: 9 tests.
- `tests/conftest.py`: the guard described under the incident below.
- The whole service suite passes: 297 tests.

**The response:**

| Field | Meaning |
|---|---|
| `enabled` | `AUTOMATION_CONTROL_ENABLED` |
| `batchWill` | What the next windowed batch will do, with the same rule as `WindowManager.join()` (see below) |
| `report` | `discover(org).report()`, the same report `cli discover` prints |
| `openWindow` | The open or waiting window (name, status, and every captured component with its action, state and reason), or null |
| `note` | Set only when a window is open (finding 2) |

**`batchWill` values:**
- `open`: a new window will be captured and switched off.
- `join`: this service process holds the window, so the batch joins it.
- `blocked`: another window is open or waiting, so the batch would fail with `AUTOMATION_PREP_FAILED`.
- `automation_on`: the switch is off.

**Errors:** an empty scope returns 422 with the reason. An unreachable org returns 502.

**Live check in cpq2rca (read-only, the function called directly, the running service not restarted):**
- **No window open:** `batchWill` = open, in 4.0 s. Scope 15. Deactivate 5, Excluded 4, Managed 10, ReportOnly 3. No
  unmatched exclusions. This equals `cli discover`.
- **With a window open** (AS-00020, see the incident): `batchWill` = blocked, from a process that doesn't hold the
  window. `openWindow` listed the 5 Deactivated components and the others as Captured.

**Findings:**
1. **`batchWill` is needed, not only `openWindow`** (D-216). Whether a batch joins or is refused depends on whether
   the service process *holds* the window, not only on whether one exists. `join()` joins its own window and refuses
   any other.
2. **While a window is open, the fresh report misses what it switched off** (D-216). Discovery lists active
   automations only, so with AS-00020 open the report said Deactivate **0**. The endpoint now adds a `note`, and the
   console must show `openWindow.components` instead. The fake org's discovery is static, so this is proven live, not
   offline.

**Incident: a test opened a real window (D-217).**
- **What happened:**
  - The service tests were run while `migration-service/.env` had `AUTOMATION_CONTROL_ENABLED=true` (set for the
    demo).
  - `test_mapping_apply.py::test_run_batch_validates_once_and_passes_the_set_to_every_chunk` runs `run_batch`, which
    called the real automation hook.
  - That opened **AS-00020 in cpq2rca**, with holder `"B"`, the test's fake batch Id. It switched the 5 automations
    off at **08:47:41 UTC**. The test then failed without releasing the window.
- **How it was found:** the live preview showed `openWindow` = AS-00020, Active Window, held by `["B"]`, with no
  heartbeat and no batch.
- **The fix:** `cli restore --snapshot AS-00020 --force` (Ops Guide B10) restored all 5 at **08:49:43 UTC**, with
  deploy `0AfdN00000KxevfSAB` and no error. Automation was off for about 2 minutes.
  - Live check afterwards: both triggers Active, the rule active, both flows on version 1.
  - No batch or job record was created; the test's status writes failed, because it has no Salesforce client.
- **The prevention:** the new `tests/conftest.py` sets `AUTOMATION_CONTROL_ENABLED=false` for every test run, whatever
  `.env` says, and asserts it.
  - The whole suite then passed with `.env` still `true`, and no new snapshot was created.
  - Before this, a second test (`test_the_service_starts_recovery_even_with_the_switch_off`) also failed whenever the
    switch was on.

**Not done in 44c:** the running service was not restarted, so it doesn't serve `/preview` yet. It is needed from 44d
on. Restart the API (Ops Guide A5) when no batch is running.

## 8b. 44d results (17 December 2026)

**Deployed to cpq2rca:**
- the object `Automation_Scope_Change__c` (SC-nnnnn) with 7 fields, and its layout;
- `AutomationSettingsController`, `AutomationScopeDeployCallback` and `AutomationSettingsControllerTest`;
- the permission-set lines from 4.7.

Last deploy: `0AfdN00000KxwNpSAJ`. **13/13 tests pass.** Coverage is 177/180 lines for the controller and 18/18 for
the callback.

**The controller:**

| Method | What it does |
|---|---|
| `getScope()` | Every scope row (active and inactive), each with its object label and an `isDefault` flag. Also `canSave`, `blockedBy` (an open or waiting window) and `lastChange` |
| `saveScope(rowsJson)` | Checks the user is an admin (D-209) and no window is open (D-210). Validates the rows: the object exists (exact API name), no duplicates, a reason of at most 255 characters, at least one active row. Records **only the changed rows** in a new `Automation_Scope_Change__c`, Status Queued. Returns its Id |
| `deployChange(changeId)` | The same checks, plus: only the user who saved the change, and only while it is still Queued. Builds one metadata deploy from the rows stored on the change, enqueues it with the callback, and returns the deploy Id. If the enqueue fails, it sets the change Failed with the reason |
| `getChange(changeId)` | The change, for the console to poll |
| `getPreview()` | The service's preview JSON. Errors read as "unreachable", HTTP 401, 404 ("restart it"), or the service's own detail |

**`AutomationScopeDeployCallback`** sets Succeeded or Failed, Completed At and the deploy Id, and on failure the
component problems and the error message.

**Live check, as the admin user (`scripts/phase44/live_save_scope.ps1`, saving then sending in two transactions as
the console will):**

| Change | Saved | Deploy | Callback | Result |
|---|---|---|---|---|
| SC-00002: `AssetContractRelationship` off | 10:34:41 | `0AfdN00000KxvA2SAJ` | **Succeeded** 10:35:08 | `Active__c` false. `cli discover` lists **14** objects |
| SC-00003: back on | 10:35:41 | `0AfdN00000KxpOFSAZ` | **Succeeded** 10:35:50 | `Active__c` true. `cli discover` lists **15**, as before |

- The callback works for real, so the save result and the audit trail work as designed (D-215).
- SC-00001 doesn't exist: the first, rolled-back attempt (finding 1) used up the number, and Salesforce never reuses
  auto-numbers.
- The org's scope is as it was before 44d.

**Findings:**
1. **A metadata deploy can't share a transaction with a normal record write (D-218).**
   - The first design inserted the change record and then enqueued the deploy in one call. Live it failed with
     "DML operation on setup object is not permitted after you have updated a non-setup object (or vice versa):
     DeployRequest, original object: Automation_Scope_Change__c".
   - Nothing was saved or deployed: the transaction rolled back.
   - The Apex tests didn't catch it, because a test can't enqueue a real deploy.
   - The fix is the two calls, `saveScope` then `deployChange`, as described above.
2. **The controller's queries enforce the user's object and field access (D-219).**
   - A user without access couldn't read `Automation_Scope_Object__mdt` ("sObject type … is not supported"), nor
     `Automation_Snapshot__c.Status__c` ("No such column").
   - Hence the permission-set changes in 4.7 and the system-mode writes.
   - In the test, the console user gets a test-only permission set, because `Migration_Console_User` needs a
     Revenue Cloud licence that a test user can't be given.
3. **Salesforce can't reach the service right now.**
   - A direct callout to `callout:Migration_Service/v1/automation/preview` returned **HTTP 503 ERR_DNS_FAIL**: the
     tunnel address in the named credential doesn't resolve. The 07:02 dry run worked, so the address has changed
     since.
   - `getPreview` now reports such a tunnel error page as "not reachable … run Set-ServiceEndpoint" rather than raw
     HTML.
   - **Fixed at 16:15 the same day.** The quick tunnel had expired ("Tunnel not found"). Restarting the API and
     tunnel and running `Set-ServiceEndpoint` (deploy `0AfdN00000KxwR4SAJ`) fixed it. `getPreview` called from Apex
     then returned `enabled=true`, `batchWill=open` and 5 / 4 / 10 / 3 in 5.8 s, through Salesforce end to end.

**Not proven:**
- a Migration Admin who is not a System Administrator saving.

## 8c. 44e and 44f (17 December 2026)

Deploy `0AfdN00000Kxz3xSAB`: 3 new LWC bundles and 2 changed ones.

- **`automationGate`** is a JS-only module. `confirmAutomation(label)` calls `getPreview`.
  - When the switch is off (`enabled` false or `batchWill` `automation_on`), it returns true with no modal.
  - Otherwise it opens the confirmation and returns true only on "Switch off and …".
  - If the preview fails, it throws: the handler's existing catch shows the error, and no batch is created (D-213).
- **`automationConfirmModal`:**
  - The headline depends on `batchWill`. **open:** "N automations will be switched off for the whole org". **join:**
    window AS-n is already open, and its components are listed. **blocked:** the confirm button is disabled, with
    "Cannot start" and the window status.
  - It lists the objects in scope, the Switched off table, and the tables of what stays on with reasons (Excluded,
    Managed, Report only), plus unmatched exclusions, the exclusion note and a Setup link.
  - It says that the window re-reads the org (challenge 2).
- **`automationSettingsModal`**, opened by the new **Automation settings** button in the console's Setup area, next to
  Review mapping:
  - **Objects tab:** a tick box and reason per object, a "default" badge, Add object, and Save (admins only, refused
    while a window is open). Save calls `saveScope`, then `deployChange`, then polls `getChange` every 2 s, up to
    90 s. It warns when a default object is unticked (D-214) and shows the last change.
  - **What will be switched off tab:** the preview grouped by action, with Copy name buttons and the open-window note.
  - The exclusion note is always shown.
- **Fix, deploy `0AfdN00000KxvA3SAJ`:** the first deploy failed on Migrate with "r.groupComponents is not a function".
  This was a circular import: `automationGate` imports the confirm modal, and the modal imported helpers from
  `automationGate`. The display helpers moved to the import-free module `automationViewUtils`. The failure happened
  before any Apex call, so no batch was created.
- **Wired into** `migrationConsole.handleMigrate` / `handleRetry` and `contractMigrationPanel.handleMigrate` /
  `handleRetry`. Reprice and the Products tab are unchanged (D-178, D-193).

## 9. 44g live results

### 9.1 First console batch with the confirmation (17 December 2026)
- TQ-31: Migrate Selected showed the confirmation; after confirming, MB-00123 ran.
- MB-00123: Completed, 1/1.
- AS-00021: Restored, all 5 components Restored.

### 9.2 Sample automations on Account and Contact (17 December 2026)
**What was added to the org.** The samples live in `scripts/phase44/samples/`, not in `force-app`. Deploy
`0AfdN00000Kxn9HSAR`, after a check-only validation:
- `Account.MIGTEST_Sample_Account_VR`: blocks a save when Account Site = `MIGTEST_BLOCK`.
- `Contact.MIGTEST_Sample_Contact_VR`: blocks a save when Department = `MIGTEST_BLOCK`.
- `MIGTEST_Sample_Contact_Flow`: before save, when Department = `MIGTEST_FLOW`, it sets Title.
- An Automation Exclusion for the org's existing `AccountTrigger` (after insert), so that it stays on.

**Scope.** Account and Contact were added through the controller's two-step save (`saveScope`, then `deployChange`):
SC-00004 Succeeded, deploy `0AfdN00000Ky0RRSAZ`.

**Preview through Salesforce.**
- The counts went from 5 / 4 / 10 / 3 to **8 / 5 / 11 / 3**.
- The 3 samples are Deactivate, `AccountTrigger` is Excluded (with its reason), and `SBQQ__AccountBefore` is
  Managed.

**Window AS-00022, opened with the CLI.**
- Order of steps: `snapshot`, `verify`, `deactivate`, `release`.
- `deactivate` was first refused while the snapshot was only Captured. This is the gate, as designed.
- Each behaviour check rolled back what it wrote:

| When | Contact VR | Account VR | Contact flow |
|---|---|---|---|
| Before | on (blocked) | on (blocked) | on (Title set) |
| During the window (deploy `0AfdN00000Ky0knSAB`, 8 switched off) | **off** (save allowed) | **off** | **off** (Title empty) |
| After `release` (restore deploy `0AfdN00000Kxsk3SAB`, 8 Restored) | on (blocked) | on (blocked) | on (Title set) |


To be filled in at 44g.
