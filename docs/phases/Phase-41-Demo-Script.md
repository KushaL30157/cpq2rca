# Org automation control: demo script (Phase 41)

**This page is for:** whoever presents the migration demo. It shows the audience that the migration switches org
automation off for its run, keeps some automations on on purpose, and restores everything exactly as it was.

**Related pages:**
- Everyday use and every failure case: [Phase-41-Operations-Guide.md](Phase-41-Operations-Guide.md).
- The design and the test results: [Phase-41-Automation-Control-Design.md](Phase-41-Automation-Control-Design.md).
- Restoring by hand, without the service: [Phase-41-Restore-Runbook.md](Phase-41-Restore-Runbook.md).

**The story in one line:** before a batch writes anything, the service records every automation, backs it up twice,
proves it can put it back, and only then switches it off. When the batch ends, it puts back exactly what was there.

---

## Contents

1. Before the demo
2. What to say: how the automations are found
3. What to say: why it is safe
4. Act 1: what will be switched off, and why
5. Act 2: exclusion is configuration, not code (optional)
6. Act 3: a real migration with automation off
7. Act 4: the records that prove it
8. Act 5: a proof the business can see (optional)
9. If someone asks "what if it fails?"
10. After the demo
11. Where to find things

---

## 1. Before the demo (10 minutes)

- [ ] The service is running with `AUTOMATION_CONTROL_ENABLED=true` (`migration-service\.env`).
- [ ] `<service url>/healthz` returns `ok`, and the Migration Console opens with **no yellow or red panel**.
- [ ] The watchdog is scheduled: 4 rows WAITING (Operations Guide A4, step 3).
- [ ] Choose **1 small, unmigrated MIGTEST quote**, or a contract. Small means the window lasts a few minutes.
  - **Don't use a product batch** (Product Preview / Product Migration). Product batches never open a window, so
    they show no automation details.
- [ ] Open these browser tabs:
  - App Launcher → **Automation Snapshots** (the list of every window, AS-nnnnn);
  - Setup → **Flows**;
  - Setup → **Apex Triggers**;
  - Object Manager → **Quote Line Item** → **Validation Rules**;
  - Setup → **Custom Metadata Types** → **Automation Exclusion** → **Manage Records**;
  - Setup → **View Setup Audit Trail**;
  - Setup → **Deployment Status**.
- [ ] Open a PowerShell window in `migration-service\` and run:
  ```powershell
  $py = ".venv\Scripts\python.exe"
  ```

**A finished example to fall back on:** if the live batch can't run, open the window **AS-00011** from the
Automation Snapshots tab. During the 41h run it really switched 5 automations off and restored them. Its Migration
Batches list shows the batches that shared it: MB-00080 (a contract) and MB-00081 (quotes).

---

## 2. What to say: how the automations are found

The code is `migration-service/app/automation/discover.py` and `handlers.py`.

1. **Which objects.** The custom metadata list `Automation_Scope_Object__mdt` names the 15 objects the migration
   writes: Quote, QuoteLineItem, QuoteLineGroup, Order, OrderItem, Contract, Asset, and so on. Automations on other
   objects are never touched.
2. **What exists today.** At **every** window, the service reads the live org:
   - the active validation rules and workflow rules;
   - the active Apex triggers;
   - the active flows, including record-triggered flows and Process Builders.

   So an automation someone adds next week is picked up without a code change.
3. **What happens to each one.** Each automation gets one of four tags, checked in this order:

| Tag | Rule | What the window does | Today in cpq2rca |
|---|---|---|---|
| **Managed** | It belongs to a package (it has a namespace, such as SBQQ) | Never touched. Salesforce doesn't allow it | 10 |
| **ReportOnly** | It is a scheduled or platform-event flow | Never touched. It doesn't run on the migration's writes | 3 |
| **Excluded** | It is on the list `Automation_Exclusion__mdt` | **Stays on**, and the reason is recorded | 4 |
| **Deactivate** | Anything else on a scope object | Switched off for the batch, then restored | 5 |

**The 5 that are switched off today:**
- the triggers `RLM_QuoteItemTrigger` and `RLM_QuoteLineItemRampTrigger`;
- the flows `RLM_Order_to_Billing_Schedule_Flow` and `RLM_Update_Quote_Billing_Info_From_Opportunity_Account`;
- the validation rule `QuoteLineItem.Price_Override_Not_Negative`.

**The 4 that are kept on, and why:**

| Automation | Why the migration needs it |
|---|---|
| `ContractRecordTypeTrigger` | It moves a contract migrated in place to the RCA record type |
| `RLM_Submit_Order_on_Activation` | It creates the assets of an activated order. The contract migration waits for them |
| `RLM_Set_Asset_Parent_From_Relationship` | It sets the parent asset of the bundle assets that RCA creates |
| `RLM_Update_Asset_Pricing_Source_if_Price_Revision` | It keeps the pricing source of migrated assets the same as native assets, for later amendments |

---

## 3. What to say: why it is safe

The order is always:

**Snapshot → Backup, twice → Restore check → Switch off → Migrate → Restore**

- **Snapshot:** one record `Automation_Snapshot__c` (AS-nnnnn) for each window. It holds one
  `Automation_Component__c` row for each automation and one `Automation_Version__c` row for each of its versions.
- **Backup, twice:** the Salesforce File `AS-nnnnn-automation-backup.zip` on the snapshot, with its SHA-256 hash, and
  a local folder on the service machine.
- **Restore check:** a check-only deploy proves that the backup can be put back. **If the check fails, nothing is
  switched off.**
- **Restore:** rules and triggers go back to the same content, compared by hash. Flows go back to the **same
  version**.
- **If something goes wrong:**
  - the service renews a lease every 5 minutes while the batch runs;
  - if the service dies, it restores the window when it starts again;
  - a scheduled job in Salesforce (the watchdog) sends a bell alert if a window is left open;
  - Migration Admins have a **Restore now** button;
  - a manual runbook restores with only the sf CLI, without the service.

---

## 4. Act 1: what will be switched off, and why

This act changes nothing in the org.

1. Run:
   ```powershell
   & $py -m app.automation.cli discover
   ```
   It prints the 15 scope objects and the four groups from section 2: Deactivate 5, Excluded 4, Managed 10,
   ReportOnly 3.
2. Walk through the order of the rules: Managed, then ReportOnly, then Excluded, then Deactivate.
3. In the Setup tab **Automation Exclusion → Manage Records**, show the 4 records and their **Reason** field.

---

## 5. Act 2: exclusion is configuration, not code (optional, about 2 minutes)

1. In **Automation Exclusion → New**, add:
   - Label and name: `Demo_Keep_Quote_Billing_Flow`;
   - Type: `Flow`;
   - Full Name: `RLM_Update_Quote_Billing_Info_From_Opportunity_Account`;
   - Reason: `Demo: keep this flow on`;
   - Active: ticked.
2. Run `discover` again. The flow has moved from **Deactivate** (now 4) to **Excluded** (now 5), with your reason.
3. Choose one of these:
   - **Leave it in for Act 3.** The audience then sees this flow stay active while the others go off.
   - **Delete it now.**

   Either way, **delete the record after the demo** (section 10). A change to the list applies only to the next
   window; a window that is already open keeps what it captured.

---

## 6. Act 3: a real migration with automation off

This is the main proof.

1. **Before.** Show that everything is on. In the Setup tabs, the 2 RLM triggers are Active, the 2 flows have an
   active version, and the validation rule is active. Or run the three queries at the end of this section.
2. **Start the batch.** In the Migration Console, select the 1 quote and click **Migrate Selected**.
3. **Watch the batch status:**

| Status | What is happening | About how long |
|---|---|---|
| Preparing Org | Snapshot, the two backups, the restore check, then switching off | 1 minute |
| In Progress | Migrating and repricing, with automation off | Depends on the quote |
| Restoring Org | Putting everything back | 20 seconds |
| Completed | Done. Automation is back on | – |

4. **While the status is In Progress,** the console shows a **yellow panel** above the tabs: "Org automation is
   switched off for migration (AS-nnnnn, Active Window)". Click **Details**. It lists each automation as
   **Deactivated**. On the snapshot record, **Deactivated Count** reads **5**.
5. **Prove it in the org, while the panel is yellow.** Refresh the Setup tabs:
   - Apex Triggers: `RLM_QuoteItemTrigger` and `RLM_QuoteLineItemRampTrigger` are **Inactive**;
   - Flows: the 2 flows have **no active version**;
   - Validation Rules: `Price_Override_Not_Negative` is **inactive**;
   - the excluded automations are **still active**: `ContractRecordTypeTrigger`, and the flow
     `RLM_Submit_Order_on_Activation`. So is the flow from Act 2, if you kept that record.
6. **After Completed.** The yellow panel disappears. Refresh the Setup tabs, or run the queries again: everything is
   active again, and the flows are on **version 1**, the same version as before. On the snapshot record,
   **Deactivated Count** is back to **0**.

**The same checks from PowerShell:**

```powershell
# The triggers
sf data query --target-org cpq2rca --query "SELECT Name, Status FROM ApexTrigger WHERE NamespacePrefix = null"

# The validation rule
sf data query --target-org cpq2rca --use-tooling-api --query "SELECT ValidationName, Active FROM ValidationRule WHERE ValidationName = 'Price_Override_Not_Negative'"

# The flows: an empty version number means no active version
sf data query --target-org cpq2rca --use-tooling-api --query "SELECT DeveloperName, ActiveVersion.VersionNumber FROM FlowDefinition WHERE DeveloperName IN ('RLM_Order_to_Billing_Schedule_Flow','RLM_Update_Quote_Billing_Info_From_Opportunity_Account')"

# The window, as the service sees it
& $py -m app.automation.cli status
```

---

## 7. Act 4: the records that prove it

1. **The batch.** Open the batch record (MB-nnnnn). The section **Org Automation** shows:
   - **Automation Snapshot**: the link to its window, AS-nnnnn;
   - **Automation Error**: empty, which means the window was restored cleanly.
2. **The snapshot.** Click AS-nnnnn, or open it from the **Automation Snapshots** tab.

| Section on the page | What it proves |
|---|---|
| **Information** | Status **Restored**. Component Count is every automation found (22 today). Deactivated Count counts the automations that are **still off**, so it must be **0** after the restore (it read 5 during the window). Opened By Batch |
| **Window and Lease** | Who held the window, and the last heartbeat |
| **Timeline** | Captured At → Verified At → Deactivated At → Restored At: the gate ran in order |
| **Backup** | The Salesforce File Id and its SHA-256 hash |
| **Deploys** | The Ids of the restore-check deploy, the switch-off deploy and the restore deploy |

3. **The related lists on the snapshot:**

| Related list | What to point out |
|---|---|
| **Automation Components** | One row for each automation: its Action (Deactivate, Excluded, Managed or ReportOnly), its State (**Restored** for the 5), Original Active, and Original Active Version. The excluded rows show their reason |
| **Automation Journal** | Every step in order: capture, backup, restore check, switch off, restore, each with its status and deploy Id |
| **Migration Batches** | The batches that shared this window |
| **Files** | `AS-nnnnn-automation-backup.zip`: the backup itself |

4. **One component.** Open a component, for example a flow. Its **Automation Versions** list shows each version that
   was captured, with its number, status and hash.
5. **Evidence from Salesforce itself,** not from our records:
   - **Setup → View Setup Audit Trail:** the trigger, flow and validation rule changes by **Migration Integration**,
     first off and then back on, a few minutes apart.
   - **Setup → Deployment Status:** the check-only deploy, the switch-off deploy and the restore deploy, all by
     Migration Integration.

---

## 8. Act 5: a proof the business can see (optional)

This act shows a rule really stops working while it is off, and works again afterwards. It uses a window opened by
hand, so it doesn't race a batch.

1. Open a window by hand:
   ```powershell
   & $py -m app.automation.cli snapshot                                       # prints the new name, AS-nnnnn
   & $py -m app.automation.cli verify --snapshot AS-nnnnn                     # the restore check
   & $py -m app.automation.cli deactivate --snapshot AS-nnnnn --lease-minutes 30
   ```
2. On a demo RCA quote line, set **Price Override** to **-10** and save. **It saves**, because the rule is off.
3. **Set Price Override back to blank** and save. A validation rule doesn't re-check records saved while it was off.
4. Close the window:
   ```powershell
   & $py -m app.automation.cli release --snapshot AS-nnnnn
   ```
5. Set Price Override to **-10** again. Now the error appears: "Price Override cannot be negative. Leave it blank to
   use normal pricing." The rule is back on.
6. Cancel the edit.

**Always finish with `release`.** A window opened by hand is never renewed. If you forget it, the service restores it
when the 30-minute lease ends, and the watchdog sends an alert.

---

## 9. If someone asks "what if it fails?"

Explain it; don't run it live. It was tested in 41h.

| Question | Answer |
|---|---|
| The service crashes in the middle | The lease stops being renewed. When the service starts again, it restores the window and fails the unfinished jobs, so they can be retried |
| The service never comes back | The watchdog in Salesforce alerts the Migration Admins. The runbook restores with only the sf CLI |
| The business needs automation back now | A Migration Admin clicks **Restore now** in the console |
| Someone edits a switched-off automation during the window | The restore doesn't overwrite their change. The snapshot becomes **Drifted**, and a person decides |
| The backup can't be proven restorable | Nothing is switched off. The batch fails with `AUTOMATION_PREP_FAILED` and migrates nothing |

---

## 10. After the demo

- [ ] Delete the exclusion record from Act 2, if you added one.
- [ ] Check that no window is left open:
  ```powershell
  sf data query --target-org cpq2rca --query "SELECT Name, Status__c FROM Automation_Snapshot__c WHERE Status__c IN ('Deactivating','Active Window','Restoring','Restore Failed','Drifted')"
  ```
  It must return no rows.
- [ ] Undo any Price Override value you changed in Act 5.
- [ ] Decide whether to leave `AUTOMATION_CONTROL_ENABLED=true`, or set it back to `false` and restart the API
      (Operations Guide A5).

---

## 11. Where to find things

| What | Where |
|---|---|
| Every window | App Launcher → **Automation Snapshots** |
| A batch's window | The batch record → **Org Automation** → Automation Snapshot |
| What a window switched off | The snapshot → **Automation Components** |
| Each step of a window | The snapshot → **Automation Journal** |
| The backup | The snapshot → **Files**, and `migration-service\data\automation\AS-nnnnn\` |
| The lists that decide what is switched off | Setup → Custom Metadata Types → **Automation Scope Object** and **Automation Exclusion** |
| More queries | Operations Guide C6 |
