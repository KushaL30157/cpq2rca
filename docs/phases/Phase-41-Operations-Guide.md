# Org automation control: operations guide (Phase 41)

**This guide is for:** whoever runs migrations, and the Salesforce administrators of the org.
- Part A covers the everyday work.
- Part B covers what to do when something goes wrong.
- Part C is a reference.

**Related pages:**
- The design and the test results: [Phase-41-Automation-Control-Design.md](Phase-41-Automation-Control-Design.md).
- Switching automation back on by hand, without the migration service:
  [Phase-41-Restore-Runbook.md](Phase-41-Restore-Runbook.md).
- Showing the feature in a demo: [Phase-41-Demo-Script.md](Phase-41-Demo-Script.md).
- Planned: choosing the scope in the console, and a confirmation before migrating:
  [Phase-44-Automation-Scope-UI.md](Phase-44-Automation-Scope-UI.md). A9 below stays the way to change the lists
  until it is built.

> **Why this matters to the whole org.** While a window is open, the automations listed in section A1 are off for
> **everyone** in the org, not only for the migration. Every user's quote lines skip the validation rule, and every
> order and quote skips the two flows and the two triggers. Keep windows short, run them out of hours in production,
> and never leave one open.

---

## Contents

- **Part A: everyday use**
  - A1. What it does
  - A2. Words used in this guide
  - A3. Who can do what
  - A4. One-time setup checklist
  - A5. Switching it on and off
  - A6. Running a migration with it on
  - A7. Checking whether org automation is on right now
  - A8. Switching automation off by hand, and back on
  - A9. Changing what is switched off
  - A10. Production cutover checklist
  - A11. The watchdog, and long migrations
- **Part B: when something goes wrong**
  - B0. First: is automation off right now?
  - B1. A batch failed with `AUTOMATION_PREP_FAILED`
  - B2. The snapshot is Restore Failed
  - B3. The snapshot is Drifted
  - B4. The service stopped or crashed during a batch
  - B5. The service can't be started again
  - B6. Alert "lease expired", but the service is running
  - B7. A restore seems stuck in Restoring
  - B8. "Restore now" shows an error
  - B9. The business needs automation back during a migration
  - B10. A command-line window was left open
  - B11. A backup copy is missing or damaged
  - B12. No alerts arrive, or the watchdog isn't running
  - B13. Production: a trigger deploy fails on tests
  - B14. Last resort: both backup copies are lost
  - B15. A batch died while the switch was off
- **Part C: reference**
  - C1. Snapshot statuses
  - C2. Component states
  - C3. Batch statuses and error codes
  - C4. Command line
  - C5. Settings
  - C6. Useful queries
  - C7. Where the backups are
  - C8. Rules that are never broken

---

# Part A: everyday use

## A1. What it does

When the switch `AUTOMATION_CONTROL_ENABLED` is on, every Migration and Contract Migration batch runs inside an
**automation window**:

1. **Snapshot.** The current state of every automation in scope is recorded, and the automations are backed up
   twice: as a Salesforce File and in a local folder.
2. **Restore check.** A check-only deploy proves that the backup can be put back. This step saves nothing.
3. **Switch off.** The automations tagged *Deactivate* are switched off.
4. **Migrate.** The batch runs, including its reprice.
5. **Restore.** Every automation is put back exactly as it was. Flows go back to the same version, and rules and
   triggers to the same content.

Batches that run at the same time share one window. The last one to finish restores.

**Today, in cpq2rca, 5 automations are switched off:**
- the validation rule `QuoteLineItem.Price_Override_Not_Negative`;
- the triggers `RLM_QuoteItemTrigger` and `RLM_QuoteLineItemRampTrigger`;
- the flows `RLM_Order_to_Billing_Schedule_Flow` and `RLM_Update_Quote_Billing_Info_From_Opportunity_Account`.

**What is never switched off:**
- **Excluded automations:** the migration needs them, for example the asset flows.
- **Managed (SBQQ) automations:** Salesforce doesn't allow it.
- **Scheduled and platform-event flows.**
- **Automations on objects the migration doesn't write.**

Every window re-reads the org, so a new automation is picked up automatically. To see the current list, run
`discover` (C4).

**What happens when the switch is off:** batches run with org automation on, exactly as before Phase 41. Recovery,
the watchdog, "Restore now" and the command line work whether or not the switch is on.

## A2. Words used in this guide

| Word | Meaning |
|---|---|
| **Snapshot** | One record `Automation_Snapshot__c`, named `AS-nnnnn`. It holds what was captured, the backup and the outcome. There is one per window |
| **Window** | The time between switching off and restoring |
| **Holder** | Who keeps the window open: a batch (its Id), or a person at the command line (`manual:<user>`) |
| **Lease** | How long the holders keep the window (`Lease Expires At`). The service renews it every 5 minutes while batches run. A lease that expires means nobody is looking after the window |
| **Restore** | Putting back what is switched off. A component that is already as captured is left alone |
| **Drift** | Somebody changed a switched-off automation during the window. The restore never overwrites that change; a person decides |
| **Recovery** | The service checks every 5 minutes, and at every start, for windows nobody holds any more, and restores them |
| **Watchdog** | A scheduled Apex job, every 15 minutes. It sends a bell notification ("Automation Window Alert") when a window may be stuck |

## A3. Who can do what

| Who | Can |
|---|---|
| `Migration_Console_User` | See the automation panel in the Migration Console, and read the snapshot records (the **Automation Snapshots** tab) |
| `Migration_Admin` | Also click **Restore now**, and receive the watchdog alerts |
| System Administrator | Also edit a snapshot record by hand (B3, B5) and change the custom metadata lists (A9) |
| A person with the service machine | Run the command line (C4) |
| A person with the sf CLI and admin rights | Run the manual runbook (B5), with no service needed |

The integration user `migration.integration@…` has the System Administrator profile (D-171) plus the
`Migration_Integration` permission set (D-179). That is what lets it deploy and switch flows.

## A4. One-time setup checklist

Run these from the repo root in PowerShell, against the target org (`cpq2rca` here). Each line says what you must
see.

1. **The metadata is deployed:** the 4 objects, the custom metadata and the watchdog.
   - Check: the `discover` command (C4) prints the scope objects and the lists.
2. **The integration user has `Migration_Integration`.**
   - Check: `discover` and `snapshot` run without an access error.
3. **The watchdog is scheduled.**
   - Check:
     `sf data query --target-org cpq2rca --query "SELECT CronJobDetail.Name, State, NextFireTime FROM CronTrigger WHERE CronJobDetail.Name LIKE 'Automation Watchdog%'"`.
     You must see **4 rows, WAITING**.
   - To schedule it: run `AutomationWatchdog.scheduleEvery15Minutes();` as anonymous Apex
     (`sf apex run --target-org cpq2rca`).
4. **The Migration Admins are assigned `Migration_Admin`.** They receive the alerts and can click "Restore now".
5. **The service is reachable from Salesforce,** for "Restore now":
   - start the service;
   - run `Set-ServiceEndpoint` ([How-To §1](../How-To.md));
   - check that `<url>/healthz` returns `ok`.
6. **The scope and exclusion lists are right** (A9).

## A5. Switching it on and off

The switch is in `migration-service/.env`:

```
AUTOMATION_CONTROL_ENABLED=true      # batches switch org automation off for their run
AUTOMATION_CONTROL_ENABLED=false     # batches run with automation on (the default)
```

After a change, restart the API:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\phase8\Restart-LocalApi.ps1
```

**Before you switch it on:**
- No window is open: the panel shows nothing, or use query Q1 (C6).
- The watchdog is scheduled (A4).

**Change the switch, or any setting, only when no batch is running.** The restart stops running batches. Recovery
then restores org automation and fails their unfinished jobs (B4), but the jobs have to be migrated again.

## A6. Running a migration with it on

Start batches as usual: **Migrate Selected** or **Retry Failed**. Here is what you will see.

| Where | What |
|---|---|
| The batch status | **Preparing Org**: capture, check and switch off, about 1 minute. Then **In Progress**: migrating and repricing. Then **Restoring Org**: about 20 seconds. Then the final status |
| The panel above the tabs | Yellow: "Org automation is switched off for migration (AS-nnnnn, Active Window)". **Details** lists each automation that is off. The panel disappears once the window is restored |
| The batch record | The section **Org Automation**: `Automation Snapshot` links to its window, and `Automation Error` is empty when everything went well. Product batches never open a window, so the section stays empty for them |
| The snapshot record | Open it from the batch, or from the **Automation Snapshots** tab. Its related lists show the components (with Action and State), the journal of every step, the batches that shared the window, and the backup File. `Deactivated Count` counts the automations that are still off: it must be 0 once the window is Restored |

**Batches at the same time:** a second batch that starts while a window is open joins it. It doesn't take a new
snapshot. The last batch to finish restores.

**A batch ends Completed With Errors and `Automation Error` is filled in:** the migration results are kept, but the
org was not fully restored. Go to B2 or B3, depending on the snapshot's status.

## A7. Checking whether org automation is on right now

From quickest to most thorough:

1. **The Migration Console:** no panel means no window is open or waiting.
2. **The command line:**
   `cd migration-service; .venv\Scripts\python.exe -m app.automation.cli status` shows the latest snapshot and the
   state of each of its components.
3. **The org itself:** queries Q3 to Q5 (C6) show the live flags. This is the only check that doesn't depend on the
   snapshot records.

## A8. Switching automation off by hand, and back on

Use this for a data load that isn't a migration batch, or to test. Work from `migration-service/`:

```powershell
$py = ".venv\Scripts\python.exe"
& $py -m app.automation.cli snapshot                                       # prints the new name, AS-nnnnn; nothing is switched off
& $py -m app.automation.cli verify --snapshot AS-nnnnn                     # the restore check
& $py -m app.automation.cli deactivate --snapshot AS-nnnnn --lease-minutes 60   # switches off; you are the holder
# ... do your work ...
& $py -m app.automation.cli release --snapshot AS-nnnnn                    # drops your hold and restores
```

- **`--lease-minutes`** is how long you keep the window. **It is not renewed while you work**: batches have a
  heartbeat, a command-line window doesn't. When the lease expires, the running service restores it without you
  (recovery), and the watchdog alerts. Choose a lease longer than your work (A11).
- **`release`** is the normal way to finish. It closes only a window you hold.
- `restore --snapshot AS-nnnnn` closes a window that is still held only with `--force`.

## A9. Changing what is switched off

Both lists are custom metadata. Change them in **Setup → Custom Metadata Types**, with no code change:

| List | What it does |
|---|---|
| `Automation_Scope_Object__mdt` | The objects the migration writes. Only automations on these objects are considered |
| `Automation_Exclusion__mdt` | Automations that stay **on** in every window: Type, Full Name, and the Reason |

- **To keep an automation on:** add it to the exclusion list, with the reason.
- **To check your change:** run `discover`. The automation must appear under *Excluded*, with your reason.
- **The 4 exclusions today:** `ContractRecordTypeTrigger`, `RLM_Submit_Order_on_Activation`,
  `RLM_Set_Asset_Parent_From_Relationship` and `RLM_Update_Asset_Pricing_Source_if_Price_Revision`. The migration
  depends on all of them (D-174). Don't remove one without testing the contract migration.
- **Changes apply to the next window.** An open window keeps what it captured.

## A10. Production cutover checklist

**Before:**
- [ ] Everything in A4 is done in production.
- [ ] Production test levels are agreed for trigger deploys (B13): `AUTOMATION_APEX_TEST_LEVEL`, and
      `AUTOMATION_APEX_TESTS` if needed.
- [ ] Users are told when automation will be off. Plan out of hours.
- [ ] `discover` has been run in production, and the list it prints has been reviewed and approved.
- [ ] One dry window has been run: `snapshot`, `verify`, `deactivate`, then `release`, with the result checked (A7.3).
- [ ] The switch is on and the API restarted (A5).

**After:**
- [ ] All batches are final, and no panel is shown.
- [ ] Queries Q3 to Q5 show everything as it was (A7.3).
- [ ] The switch is off again, unless the next run follows straight away.

## A11. The watchdog, and long migrations

### What the watchdog is for

Recovery is what restores a window nobody holds any more, and it lives **inside the migration service**. If the
service machine is off, or the service crashed and nobody started it again, nothing in the service is running to
notice that automation is still off. It could stay off for the whole org indefinitely.

The watchdog is the safety net for that case:
- It is a scheduled Apex job **inside Salesforce**, running every 15 minutes. It does not depend on the service, the
  machine or the tunnel.
- It **only alerts. It never switches anything on or off.** Restoring triggers and rules needs a Metadata API deploy
  of the backup zip, which Apex can't do reliably (D-165). So when the service is down, the watchdog's job is to get
  a person to act.

### What it checks, every 15 minutes

| Situation | Why it alerts |
|---|---|
| A window is open (Deactivating, Active Window or Restoring) and its **lease has expired** | Nobody has renewed the window for `AUTOMATION_LEASE_MINUTES` (30). The service has probably stopped |
| A snapshot is **Restore Failed** | Some automation may still be off, and a person has to fix the cause (B2) |
| A snapshot is **Drifted** | Someone changed an automation during the window, and a person has to decide what to keep (B3) |

It does **not** alert for a healthy open window. It does not look at how long a window has been open, only at whether
its lease is still valid.

### What it does when one is found

- It sends the bell notification **"Org automation may still be switched off (AS-nnnnn, status)"** (type "Automation
  Window Alert"):
  - to every active user with `Migration_Admin`;
  - and to the user who started the batch that opened the window.
- The notification body says how to restore, and points to this guide. Clicking it opens the snapshot record.
- It alerts **at most once an hour** for each snapshot. `Last Alert At` on the snapshot shows the last alert.
- It repeats every hour until the snapshot is Restored. A System Administrator setting the Status by hand (B3, B5)
  also stops it.

### How it splits the work with recovery

| | Recovery (in the service) | Watchdog (in Salesforce) |
|---|---|---|
| Runs when | The service is running: at start, then every `AUTOMATION_HEARTBEAT_S` (300 s) | Always, every 15 minutes, even when the service is dead |
| Does | Restores the window itself, and closes the dead batches | Alerts people |
| Covers | A crash followed by a restart, an expired lease, a forgotten command-line window | A service that stays down, Restore Failed, Drifted |

### Long migrations: what the watchdog does in a 2-hour or 10-hour run

**Nothing, as long as the service is alive.** The length of the migration doesn't matter:
- While any batch holds the window, the service renews the lease every 5 minutes (the heartbeat).
- Each renewal sets the expiry 30 minutes ahead. The lease is therefore always at least about 25 minutes in the
  future, and the watchdog sees a valid lease.
- **Seen in 41h:** a 33-quote batch ran for about 20 minutes, and the heartbeat renewed the lease throughout (last
  beat 18:41, lease until 19:11). The watchdog ran during the window and stayed quiet.

**When it does alert during a long run:**

| Case | What happens | Go to |
|---|---|---|
| The service crashes | The renewals stop, and the watchdog alerts at its first run after the lease expires: about 25 to 45 minutes after the crash. When the service restarts, recovery restores the org and fails the stuck jobs | B4 |
| The org is unreachable for more than 30 minutes (network, DNS, tunnel) while the batch is still alive | The renewals fail, so the watchdog alerts even though the batch may continue. When the connection returns, the next renewal fixes the lease. **Don't run `recover` by hand in that case** | B6 |

**Three things to watch for long migrations:**
1. **A window opened by hand from the command line is never renewed.** There is no heartbeat for it. Its lease is
   fixed by `--lease-minutes`, which defaults to 30. If your work takes longer, the running service's recovery
   restores automation under you, and the watchdog alerts. For long manual work, give a generous lease (for example
   `--lease-minutes 240`) and finish with `release` (A8).
2. **Automation is off for the whole org for the whole run.** A 2-hour migration means 2 hours in which every user's
   quotes and orders skip the automations listed in A1. That is the real risk of a long run, and the watchdog doesn't
   warn about it.
   - Run large migrations out of hours.
   - If you split a migration into several batches, start them together so they share one window. Batches started
     one after another each open their own window, which costs about a minute of preparation each.
3. **Nothing warns that a window has been open "too long".** A healthy run can keep the window open indefinitely.
   Keep an eye on the console panel during long runs. An alert after a set number of hours, even with a valid lease,
   is not built; it could be added as a second watchdog rule.

### Looking after the watchdog

- **Check that it is scheduled:** A4, step 3. There are 4 jobs, `Automation Watchdog :00`, `:15`, `:30` and `:45`.
  The minute in each name is in the time zone of the user who scheduled them. In cpq2rca that is IST, so ":45" runs
  at :15 UTC.
- **If no alerts arrive:** see B12.
- **Deploying Apex while it is scheduled:** unschedule it, deploy, then schedule it again (B12).

---

# Part B: when something goes wrong

## B0. First: is automation off right now?

Answer this question before anything else. Use A7: the panel, then `status`, then queries Q3 to Q5.
- **Something is off and nobody is migrating:** restore it first (B2 to B5), then investigate.
- **Batches are still running:** wait for them. They restore at their end. If the business can't wait, see B9.

**How you can find out that something is wrong:**

| Signal | Where | Go to |
|---|---|---|
| A red panel: "was not fully restored", "restored except changed automations", or "lease expired" | Migration Console | B2, B3 or B6 |
| The bell notification "Org automation may still be switched off (AS-nnnnn, …)" | Salesforce notifications, sent to Migration Admins and to the user who started the batch | Look at the status in the title, then C1 |
| A job with `AUTOMATION_PREP_FAILED` | The batch's jobs | B1 |
| A job with `SERVICE_RESTARTED` | The batch's jobs | B4 |
| A batch that ended Completed With Errors with `Automation Error` filled in | The batch record | B2 or B3 |

## B1. A batch failed with `AUTOMATION_PREP_FAILED`

- **What has happened:** the window could not be opened, so **nothing was switched off and nothing was migrated**.
  Every job of the batch is Failed with this code.
- **Read the reason:** the batch's `Automation Error` field, or a job's error message.

| The reason says | What to do |
|---|---|
| "AS-nnnnn is Active Window / Drifted / Restore Failed … from an earlier run" | An earlier window is still open, and only one is allowed. Resolve that snapshot first (B2, B3 or B10). Then click **Retry Failed** |
| A capture error. The new snapshot is **Abandoned** | Usually access or a limit. Fix the cause, then **Retry Failed**. Nothing is off. An Abandoned snapshot can be left as it is |
| `RestoreCheckFailed`: the check-only deploy failed | The backup could not be proven restorable, so nothing was switched off. Read the deploy errors in the snapshot's journal (Q2). A common cause in production is a test level (B13). Then **Retry Failed** |
| `GateClosed`: "the org changed since RESTORE_CHECK", or "components not in State Captured" | Someone changed an automation during the preparation. Then **Retry Failed** |
| `PrepFailed`: the switch-off failed part-way | What had been switched off was **restored at once**. Check the snapshot: if it is **Restored**, just **Retry Failed**. If it is **Restore Failed**, go to B2 first |

## B2. The snapshot is Restore Failed

- **What has happened:** the restore tried 3 times and failed. **Some automations may still be off.** The snapshot's
  `Error` field and its journal (Q2) give the reason. The Details table on the panel shows which components failed.
- **While it stays this way, every new batch fails with `AUTOMATION_PREP_FAILED`** (B1).

1. Read the error. The common causes are:
   - another deploy is running in the org;
   - a test failed (B13);
   - the org was unreachable;
   - a flow version was deleted.
2. Fix the cause, if it is something you can fix.
3. Restore again, in any one of these ways:
   - **Restore now** in the console, if the service is running;
   - `restore --snapshot AS-nnnnn` from the service machine (C4);
   - the manual runbook (B5), if neither of the other two can be used.
4. Check: the snapshot must be **Restored**, and queries Q3 to Q5 must match (A7.3).

A restore is safe to repeat. It changes only what is still off.

## B3. The snapshot is Drifted

- **What has happened:** someone changed a switched-off automation during the window. Every other automation was
  restored. **The changed one was left exactly as that person left it, which may be off.** The panel's Details table,
  or the snapshot's `Error` field, names it.
- **While it stays this way, every new batch fails with `AUTOMATION_PREP_FAILED`** (B1).

1. Find out who changed it, and why: Setup → View Setup Audit Trail.
2. Choose one of the following.

| The decision | What to do |
|---|---|
| **The change was a mistake: put back what was captured** | Deploy the captured version back: `sf project deploy start --metadata-dir migration-service\data\automation\AS-nnnnn\original.zip --single-package --target-org <org> --wait 10`. In production, add the test level. Then run `restore --snapshot AS-nnnnn`: it reports everything "already as captured", and the snapshot becomes **Restored**. For a flow, activate the captured version number instead (runbook step 5) |
| **Keep the change** (it is the new wanted state) | Make sure the automation is **active**, if it should be. Then a System Administrator sets the snapshot's **Status** to `Restored` and writes the decision in **Error**. That stops the alert and unblocks new batches |

## B4. The service stopped or crashed during a batch

**What has happened, when the service is started again:**
1. Recovery runs straight away at start-up.
2. It restores the window ("held by batches of a service that has since restarted").
3. It closes the dead batches. Every unfinished job becomes Failed with `SERVICE_RESTARTED`, and the batch ends
   Completed With Errors with the reason in `Automation Error`.

**What to do:**
1. Start the service: [How-To §1](../How-To.md).
2. About 1 minute later, check that the snapshot is **Restored** and the panel is gone.
3. Click **Retry Failed** on the batch, or **Migrate Selected** on the records.
   - A quote that was migrated before has already lost its old RCA quote, because starting a batch replaces it
     (D-108). It comes back only when it is migrated again.
   - A job that stopped while Loading may have written part of its records. For a quote, migrating it again replaces
     the earlier attempt (D-108). For a contract, look at the contract's RCA orders before you retry, and remove a
     half-made one with its owner's agreement. This case has not been tested for contracts.
4. If the snapshot ended Restore Failed or Drifted instead, go to B2 or B3.

**If the service is stopped and not started again:** after 30 minutes the lease expires and the watchdog alerts. Go to
B5.

## B5. The service can't be started again

The machine is gone, or the service won't start. Automation may be off.

- **The command line works on another machine that has the repo, `.env`, the key and the backup folder:** run
  `restore --snapshot AS-nnnnn`. Without the local folder it reads the Salesforce File: add `--source file`.
- **Otherwise, use the manual runbook:** [Phase-41-Restore-Runbook.md](Phase-41-Restore-Runbook.md). It needs only
  the sf CLI as an administrator. The steps are:
  1. download the File from the snapshot;
  2. check the hash;
  3. deploy `original.zip`;
  4. reactivate each flow at its version;
  5. check;
  6. a System Administrator sets the snapshot to `Restored` and notes what was done.
- **Afterwards:** the dead batches are still In Progress. When the service runs again, its recovery doesn't close them,
  because their window is already restored. Close them by hand: set the unfinished jobs to Failed with
  `SERVICE_RESTARTED`, and the batch to Completed With Errors. Then use **Retry Failed**.

## B6. Alert "lease expired", but the service is running

- **What has happened:** the service has not renewed the lease for 30 minutes. This usually means the org was
  unreachable (network, DNS, tunnel), or the service is stuck.
- **Do not run `recover` from another terminal while the service may still be running the batch.** It would restore
  automation under a running batch, and fail its jobs.

1. Look at the service log, `migration-service\data\uvicorn.log`.
   - If batches are still loading and the org can be reached again, the next heartbeat renews the lease. The panel
     turns yellow again within 5 minutes, and nothing else is needed.
   - If the service is stuck, restart the API ([How-To §2](../How-To.md)). Recovery then works as in B4.

## B7. A restore seems stuck in Restoring

- **What has happened:** a restore holds the window for up to 30 minutes, which is its own lease. If the process
  running it died, nothing finishes it.
- **What to do:**
  - Wait until `Lease Expires At` has passed. Recovery in the running service then restores it within 5 minutes.
  - Or, if you are sure no restore is running (no service, no command line), use
    `restore --snapshot AS-nnnnn --force`.
- A second restore that is not forced is refused with "a restore is already running". That is intended.

## B8. "Restore now" shows an error

| Message | Meaning, and what to do |
|---|---|
| "Only Migration Admin users can restore org automation" | Ask for the `Migration_Admin` permission set, or ask a Migration Admin |
| "The migration service is not reachable…" | The service or the tunnel is down. Start it and run `Set-ServiceEndpoint` (How-To §1). Or use the command line or the runbook (B5) |
| "…refused the request (HTTP 401)…" | The service credentials differ. Run `scripts\phase8\Set-ServicePrincipal.ps1` |
| "Batches are still running" (a second confirmation) | Batches still hold the window. See B9 before you confirm |
| "Restore not started: … not found / nothing to restore" | The snapshot can't be restored (Capturing or Abandoned). Check its status (C1) |

The click starts the restore in the background. The panel updates within 20 seconds, and disappears once the
snapshot is Restored.

## B9. The business needs automation back during a migration

Click **Restore now**, and confirm both questions. You can also run `restore --snapshot AS-nnnnn --force`.
- The running batches **continue with automation on**. Their records from then on are written with the org's
  automation active, as when the switch is off.
- The next batch opens a new window, if the switch is still on. Turn the switch off first (A5) if you don't want
  that.

## B10. A command-line window was left open

- If the service is running, recovery restores the window once its lease expires.
- If you are the holder, finish it now with `release --snapshot AS-nnnnn` (A8). It must be run as the same Windows
  user, or with `--holder manual:<that user>`.
- If you are not the holder and can't reach them: `restore --snapshot AS-nnnnn --force`.

## B11. A backup copy is missing or damaged

- **What has happened:** each snapshot has two copies of its backup, the local folder and the Salesforce File, with a
  sha256 hash on the record.
- **A restore uses the copy that is intact:**
  - `--source auto` (the default) tries the local copy, then the File;
  - `--source file` uses only the File;
  - `--source local` uses only the local copy.
- **A new window never switches anything off unless both copies are intact and identical.**

| Case | What to do |
|---|---|
| One copy is missing or its hash differs | Restore with the other copy. Keep the bad copy for investigation; don't delete it |
| Both copies are bad | Go to B14 |

## B12. No alerts arrive, or the watchdog isn't running

What the watchdog alerts on, and what it doesn't, is in A11. A long, healthy migration never alerts.

1. Check the schedule (A4 step 3). If it is missing, schedule it again: `AutomationWatchdog.scheduleEvery15Minutes();`.
2. Check that the Migration Admins have `Migration_Admin` and are active users.
3. Check that notifications are on: Setup → Notification Builder → Custom Notifications → "Automation Window Alert".
4. An alert is sent once per hour for each stuck snapshot. `Last Alert At` on the snapshot shows the last one.

**If you must deploy Apex while the watchdog is scheduled:**
1. `AutomationWatchdog.unschedule();`
2. Deploy.
3. `AutomationWatchdog.scheduleEvery15Minutes();`

## B13. Production: a trigger deploy fails on tests

- **What has happened:** in production, a deploy that includes a trigger must run tests. A trigger's own tests can
  fail while that trigger, or another one, is switched off (design §15.4).
- **What to do:**
  - Use `AUTOMATION_APEX_TEST_LEVEL=RunSpecifiedTests`, with `AUTOMATION_APEX_TESTS` set to tests that pass in both
    states.
  - Or exclude the trigger (A9).
  - Agree this before the cutover. A failure here appears either as B1 (the restore check failed, and nothing was
    switched off) or as B2 (the restore failed).

## B14. Last resort: both backup copies are lost

The snapshot records still hold everything that is needed to restore by hand:
- `Automation_Component__c`: what was switched off;
- `Automation_Version__c`: each version, its number and an excerpt of its metadata.

1. List the components: query Q6 (C6).
2. For each one:
   - **validation rule:** activate it in Setup → Object Manager;
   - **trigger:** set it Active, by a deploy or in a sandbox, then deploy;
   - **flow:** activate the version number shown in `Original Active Version`.
3. Check with queries Q3 to Q5, then a System Administrator sets the snapshot to `Restored` with a note.

## B15. A batch died while the switch was off

There is no window, so recovery doesn't see the batch and its jobs stay at Queued, Extracting or a later stage.
1. Set those jobs to Failed (code `SERVICE_RESTARTED`), and the batch to Completed With Errors.
2. Use **Retry Failed**.

Automation was never off, so there is nothing to restore.

---

# Part C: reference

## C1. Snapshot statuses

| Status | Is automation off? | Means | Next |
|---|---|---|---|
| Capturing | No | The backup is being taken | – |
| Captured | No | Backed up | The restore check |
| Verified | No | The restore is proven, and switching off is allowed | Switch off, or leave it (harmless) |
| Abandoned | No | The capture failed | Nothing. See B1 |
| Deactivating | Partly, maybe | The switch-off is under way | The window opens, or is compensated |
| **Active Window** | **Yes** | The migration is running | The last holder restores |
| Restoring | Partly | The restore is running | Restored. If stuck, see B7 |
| Restored | No | Everything is as captured | – |
| **Restore Failed** | **Maybe** | The restore failed. **New batches are blocked** | B2 |
| **Drifted** | **Maybe, for the changed automation** | Someone changed it. **New batches are blocked** | B3 |

## C2. Component states

| State | Meaning |
|---|---|
| Captured | Recorded; still on as captured |
| Deactivated | Switched off by this window |
| Restored | Put back |
| Failed | Its switch-off or restore failed; see its `Error` |
| Drifted | Changed during the window; left as it is |
| Skipped | Not touched. The component's *Action* tells you why: Excluded, Managed or ReportOnly |

## C3. Batch statuses and error codes

**Batch statuses:**

| Status | Meaning |
|---|---|
| Preparing Org | Opening or joining the window |
| In Progress | Migrating and repricing, with automation off |
| Restoring Org | Releasing the hold; the last batch restores |
| Completed / Completed With Errors | Final. Read `Automation Error` if it is filled in |

**Job error codes:**

| Code | Meaning |
|---|---|
| `AUTOMATION_PREP_FAILED` | The window could not be opened; nothing was migrated. See B1 |
| `SERVICE_RESTARTED` | The service stopped while the job ran; recovery failed it. See B4 |

## C4. Command line

Run from `migration-service/` with the service's Python: `.venv\Scripts\python.exe -m app.automation.cli <command>`.
It needs only `.env` and the org; it doesn't need the API to run.

| Command | Changes the org? | What it does |
|---|---|---|
| `discover [--json]` | No | Lists what a window would do, and why |
| `snapshot` | Records only | Captures and backs up. Nothing is switched off |
| `verify --snapshot AS-n` | No (a check-only deploy) | The restore check: Captured becomes Verified |
| `deactivate --snapshot AS-n [--lease-minutes N]` | **Yes** | Checks the gate, then switches off. You become the holder |
| `release --snapshot AS-n [--holder manual:<who>]` | Yes | Drops your hold. The last holder restores |
| `restore --snapshot AS-n [--source auto\|local\|file] [--force]` | Yes | Restores what is off and leaves drifted automations alone. `--force` restores even while the window is held |
| `recover` | Yes | One recovery pass. **Not while the service runs a batch** (B6) |
| `status [--snapshot AS-n]` | No | Shows the snapshot and its components |

## C5. Settings

All settings are in `migration-service/.env`. Restart the API after a change.

Change a setting only when no batch is running (A5).

| Setting | Default | Meaning |
|---|---|---|
| `AUTOMATION_CONTROL_ENABLED` | `false` | Whether batches open windows |
| `AUTOMATION_LEASE_MINUTES` | `30` | The length of a lease. Recovery and the watchdog act after it expires |
| `AUTOMATION_HEARTBEAT_S` | `300` | How often the lease is renewed, and how often recovery checks |
| `AUTOMATION_APEX_TEST_LEVEL` | `NoTestRun` | The test level for deploys that hold a trigger. In production use `RunLocalTests` or `RunSpecifiedTests` |
| `AUTOMATION_APEX_TESTS` | `[]` | The test classes for `RunSpecifiedTests` |
| `AUTOMATION_RESTORE_ATTEMPTS` | `3` | Attempts for each deploy and each flow before Restore Failed |
| `AUTOMATION_RETRY_BACKOFF_S` | `30` | The wait between attempts |

## C6. Useful queries

Run each with `sf data query --target-org <org> --query "…"`. Add `--use-tooling-api` where it is marked.

| # | What | Query |
|---|---|---|
| Q1 | Open or waiting windows | `SELECT Name, Status__c, Lease_Holders__c, Lease_Expires_At__c, Error__c FROM Automation_Snapshot__c WHERE Status__c IN ('Deactivating','Active Window','Restoring','Restore Failed','Drifted')` |
| Q2 | A snapshot's journal | `SELECT Sequence__c, Step__c, Status__c, Deploy_Id__c, Response__c FROM Automation_Execution_Journal__c WHERE Snapshot__r.Name = 'AS-nnnnn' ORDER BY Sequence__c` |
| Q3 | Live: the triggers | `SELECT Name, Status FROM ApexTrigger WHERE NamespacePrefix = null` |
| Q4 | Live: the validation rules (tooling) | `SELECT ValidationName, Active, EntityDefinition.QualifiedApiName FROM ValidationRule WHERE NamespacePrefix = null` |
| Q5 | Live: the flows (tooling) | `SELECT DeveloperName, ActiveVersion.VersionNumber FROM FlowDefinition WHERE DeveloperName IN ('RLM_Order_to_Billing_Schedule_Flow','RLM_Update_Quote_Billing_Info_From_Opportunity_Account')` |
| Q6 | What a snapshot switched off | `SELECT Type__c, Full_Name__c, State__c, Original_Active__c, Original_Active_Version__c, Error__c FROM Automation_Component__c WHERE Snapshot__r.Name = 'AS-nnnnn' AND Action__c = 'Deactivate'` |
| Q7 | Batches of a window | `SELECT Name, Status__c, Automation_Error__c FROM Migration_Batch__c WHERE Automation_Snapshot__r.Name = 'AS-nnnnn'` |

Q5 lists today's 2 flows. For another snapshot, take the names from Q6.

## C7. Where the backups are

Each snapshot `AS-nnnnn` has its backup in two places:
- the local folder `migration-service/data/automation/AS-nnnnn/`, which holds `original.zip`, `flows.zip`,
  `restore_plan.json`, `snapshot.json`, `discovery.json` and `manifest.json`;
- the Salesforce File `AS-nnnnn-automation-backup.zip` on the snapshot record. Its Id is `Backup File Id`, and its
  sha256 is `Backup SHA-256`.

What each file is: [runbook, step 1](Phase-41-Restore-Runbook.md). **Keep both copies for as long as the snapshot
could ever be needed.** Don't delete snapshot records or their Files.

## C8. Rules that are never broken

1. Nothing is switched off unless it is captured, both backups are intact, and the restore has been proven. The code
   enforces this; never bypass it by switching automations off in Setup.
2. **Never deploy `flows.zip`.** Deploying it can create new flow versions. Flows come back by version number.
3. Don't change a switched-off automation while a window is open. If you must, B3 applies afterwards.
4. Don't run `recover`, or a forced restore, while batches may still be writing, unless you mean to (B6, B9).
5. Close every manual window with `release`. Never just walk away from one.
6. After any manual fix, a System Administrator updates the snapshot's Status and Error, so the next person knows
   what happened.
