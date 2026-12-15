# Phase 41 runbook: switch org automation back on by hand

> This page is the last-resort path, with no migration service. For every other case, start with the
> [operations guide](Phase-41-Operations-Guide.md), Part B.

Use this page when a snapshot's automation may still be switched off and the migration service cannot restore it.
For example, the watchdog sent "Org automation may still be switched off", and the service is down.

**Use the service first if it runs.** From `migration-service/`, run:

```
.venv\Scripts\python.exe -m app.automation.cli restore --snapshot AS-nnnnn
```

It does the same steps, skips what is already on, and leaves a drifted component alone.

**When this was tested:** 14 December 2026, in cpq2rca, with snapshot `AS-00003`, from Windows PowerShell with
sf CLI 2.155. That run:
- downloaded the File;
- checked the hashes;
- ran the check-only deploy;
- sent the flow PATCH with the version that was already active;
- ran the checks.

Nothing was switched off at the time, so the real deploy (step 4 without `--dry-run`) was not run here. It is the same
command without that flag. The Metadata API deploy and the flow PATCH themselves were proven in the 41b spike (design
§15.1).

## What you need

- The sf CLI, logged in to the org as an administrator (`sf org login web --alias <org>`).
- The snapshot name (`AS-nnnnn`). It is on the alert and on the batch (`Automation_Snapshot__c`). Or query:
  `sf data query --target-org <org> --query "SELECT Name, Status__c, Backup_File_Id__c, Backup_Sha256__c FROM Automation_Snapshot__c ORDER BY CreatedDate DESC LIMIT 5"`.
- The snapshot's backup, from either copy:
  - the Salesforce File `AS-nnnnn-automation-backup.zip` on the snapshot record (its Id is in `Backup File Id`);
  - the service machine's folder `migration-service/data/automation/AS-nnnnn/`.

## Steps

### 1. Get the backup

From the Salesforce File (`068…` is the snapshot's Backup File Id):

```powershell
sf api request rest "/services/data/v68.0/sobjects/ContentVersion/068.../VersionData" --stream-to-file AS-nnnnn-automation-backup.zip --target-org <org>
Expand-Archive AS-nnnnn-automation-backup.zip -DestinationPath bundle
```

The folder holds the following files:

| File | What it is |
|---|---|
| `original.zip` | The validation rules, workflow rules and triggers, exactly as they were before the switch-off. **This is what you deploy.** |
| `restore_plan.json` | The flows to reactivate: definition Id and version number |
| `flows.zip` | The flow XML. For reference only. **Never deploy it:** deploying flow XML can create a new flow version. Flows come back by version number (step 5) |
| `snapshot.json`, `discovery.json` | Everything captured, and what each automation was tagged |
| `manifest.json` | The sha256 of each file |

### 2. Check that the backup is intact

```powershell
(Get-FileHash bundle\original.zip -Algorithm SHA256).Hash.ToLower()
(Get-Content bundle\manifest.json -Raw | ConvertFrom-Json).'original.zip'
```

Both values must be equal to the snapshot record's **Backup SHA-256**. If they differ, stop: use the other copy.

### 3. See what is off now

```powershell
sf data query --use-tooling-api --target-org <org> --query "SELECT ValidationName, Active FROM ValidationRule WHERE EntityDefinition.QualifiedApiName = 'QuoteLineItem'"
sf data query --target-org <org> --query "SELECT Name, Status FROM ApexTrigger WHERE NamespacePrefix = null"
sf data query --use-tooling-api --target-org <org> --query "SELECT Id, DeveloperName, ActiveVersionId, LatestVersionId FROM FlowDefinition WHERE Id IN ('300...','300...')"
```

Take the flow Ids from `restore_plan.json` → `flows[].definition_id`.

**If an automation was changed during the window**, ask its owner before you continue. Step 4 would overwrite their
change.

### 4. Deploy the rules and triggers back

Check first. This saves nothing:

```powershell
sf project deploy start --metadata-dir bundle\original.zip --single-package --target-org <org> --test-level NoTestRun --dry-run --wait 30
```

Then the same command without `--dry-run`.

- **Use `--metadata-dir`.** This CLI has no `--metadata-zip` flag; `--metadata-dir` takes a zip file.
- **In production**, a deploy that holds a trigger must run tests: use `--test-level RunLocalTests`, or
  `RunSpecifiedTests --tests <Class>`. A test that depends on another trigger that is still off can fail (design
  §15.4).
- **What to expect:** in the dry run, a component that is already back on shows as `Unchanged`.

### 5. Reactivate each flow at its captured version

For each entry in `restore_plan.json` → `flows`, write the body file once for each version number, then send it:

```powershell
'{"Metadata":{"activeVersionNumber":1}}' | Out-File -Encoding ascii flow-v1.json
sf api request rest "/services/data/v68.0/tooling/sobjects/FlowDefinition/300..." --method PATCH --body "@flow-v1.json" --include --target-org <org>
```

- The answer is `HTTP/1.1 204`.
- The same version record becomes active again; no new version is created. If the PATCH is refused, activate that
  version number in Setup → Flows.

### 6. Check

Run the step 3 queries again:
- every rule shows `Active = true`;
- every trigger shows `Active`;
- every flow's `ActiveVersionId` equals `version_id` in `restore_plan.json`.

Then set the snapshot record's **Status** to `Restored`, and put in **Error** what you did. That stops the watchdog alert.

## If something is in the way

| Problem | What to do |
|---|---|
| A deploy fails on a test | Fix it, or deploy at a level whose tests pass. Never leave the trigger off without telling the migration owner |
| A component in `original.zip` no longer exists in the org | Deploying it would create it again. Remove it from the zip only with its owner's agreement |
| The flow version no longer exists | Activate the version its owner chooses. `flows.zip` shows what the captured version did |
