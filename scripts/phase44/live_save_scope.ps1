# Phase 44d live check. Usage: live_save_scope.ps1 -Active false|true
# Saves through AutomationSettingsController.saveScope, then deployChange (two transactions), as the sf CLI user; polls the Automation_Scope_Change__c
# record until the deploy callback sets Succeeded or Failed, and reads the scope record back.
param([Parameter(Mandatory)][ValidateSet('true','false')][string]$Active)
$ErrorActionPreference = 'Continue'   # sf prints an update warning on stderr
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$tmp = Join-Path $env:TEMP "live44d.apex"
$text = (Get-Content "$here\live_save_scope.apex" -Raw).Replace('__ACTIVE__', $Active)
[IO.File]::WriteAllText($tmp, $text, (New-Object System.Text.UTF8Encoding $false))   # no BOM: Apex refuses it
$t0 = Get-Date
$out = sf apex run --target-org cpq2rca --file $tmp 2>$null | Out-String
$id = [regex]::Match($out, 'LIVE_CHANGE_ID=(\w+)').Groups[1].Value
if (-not $id) { Write-Output ($out -split "`n" | Select-String 'Error|Exception|FATAL' | Select-Object -First 5); throw "saveScope failed" }
Write-Output ("saved: change {0} in {1:n1}s" -f $id, ((Get-Date) - $t0).TotalSeconds)
# second transaction, as the console's second call (D-218: no deploy in the transaction that wrote the change)
$send = "String jobId = AutomationSettingsController.deployChange('$id'); System.debug(LoggingLevel.ERROR, 'LIVE_JOB_ID=' + jobId);"
[IO.File]::WriteAllText($tmp, $send, (New-Object System.Text.UTF8Encoding $false))
$out = sf apex run --target-org cpq2rca --file $tmp 2>$null | Out-String
$job = [regex]::Match($out, 'LIVE_JOB_ID=(\w+)').Groups[1].Value
if (-not $job) { Write-Output ($out -split "`n" | Select-String 'Error|Exception|FATAL' | Select-Object -First 5); throw "deployChange failed" }
Write-Output ("sent: deploy {0} at {1:n1}s" -f $job, ((Get-Date) - $t0).TotalSeconds)
for ($i = 0; $i -lt 30; $i++) {
    Start-Sleep -Seconds 2
    $c = (sf data query --target-org cpq2rca --json --query "SELECT Name, Status__c, Deploy_Id__c, Error__c, Completed_At__c FROM Automation_Scope_Change__c WHERE Id = '$id'" 2>$null | ConvertFrom-Json).result.records[0]
    if ($c.Status__c -ne 'Queued') { break }
}
Write-Output ("change {0}: {1} after {2:n1}s, deploy {3}, completed {4}, error {5}" -f $c.Name, $c.Status__c, ((Get-Date) - $t0).TotalSeconds, $c.Deploy_Id__c, $c.Completed_At__c, $c.Error__c)
$r = (sf data query --target-org cpq2rca --json --query "SELECT Active__c FROM Automation_Scope_Object__mdt WHERE DeveloperName = 'AssetContractRelationship'" 2>$null | ConvertFrom-Json).result.records[0]
Write-Output ("scope record now: Active__c={0}" -f $r.Active__c)
