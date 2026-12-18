# Phase 44b spike. Usage: spike_scope_deploy.ps1 -Active false|true [-Field Active__c]
# Enqueues the deploy as the sf CLI user, then polls DeployRequest and the custom metadata record, and prints timings.
param([Parameter(Mandatory)][ValidateSet('true','false')][string]$Active, [string]$Field = 'Active__c')
$ErrorActionPreference = 'Continue'   # sf prints an update warning on stderr
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$tmp = Join-Path $env:TEMP "spike44b.apex"
$text = (Get-Content "$here\spike_scope_deploy.apex" -Raw).Replace('__ACTIVE__', $Active).Replace('__FIELD__', $Field)
[IO.File]::WriteAllText($tmp, $text, (New-Object System.Text.UTF8Encoding $false))   # no BOM: Apex refuses it
$t0 = Get-Date
$out = sf apex run --target-org cpq2rca --file $tmp 2>$null | Out-String
$job = [regex]::Match($out, 'SPIKE_JOB_ID=(\w+)').Groups[1].Value
if (-not $job) { Write-Output $out; throw "no job id" }
Write-Output ("enqueued {0} in {1:n1}s (Active {2}, field {3})" -f $job, ((Get-Date) - $t0).TotalSeconds, $Active, $Field)
for ($i = 0; $i -lt 40; $i++) {
    Start-Sleep -Seconds 3
    $r = sf data query --target-org cpq2rca --use-tooling-api --json `
        --query "SELECT Status, StartDate, CompletedDate FROM DeployRequest WHERE Id = '$job'" 2>$null | ConvertFrom-Json
    $st = $r.result.records[0].Status
    if ($st -in 'Succeeded', 'SucceededPartial', 'Failed', 'Canceled') { break }
}
Write-Output ("deploy {0} after {1:n1}s" -f $st, ((Get-Date) - $t0).TotalSeconds)
sf project deploy report --target-org cpq2rca --job-id $job --json 2>$null | ConvertFrom-Json |
    ForEach-Object { $_.result.details.componentFailures, $_.result.errorMessage } | Where-Object { $_ } |
    ForEach-Object { Write-Output ("error: " + ($_ | ConvertTo-Json -Compress -Depth 4)) }
$rec = sf data query --target-org cpq2rca --json `
    --query "SELECT Active__c, SystemModstamp FROM Automation_Scope_Object__mdt WHERE DeveloperName = 'AssetContractRelationship'" 2>$null | ConvertFrom-Json
Write-Output ("record now: Active__c={0} SystemModstamp={1}" -f $rec.result.records[0].Active__c, $rec.result.records[0].SystemModstamp)
