<#
.SYNOPSIS
  Read-only timing + integrity report for a volume migration batch (Phase 12 E6/E6b).
  Wall time = batch CreatedDate -> Completed_At__c. Chunks are grouped by Migration_Job__c.Worker_Trace_Id__c.
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\phase12\Get-VolumeTiming.ps1 -BatchName MB-00018
#>
param(
    [Parameter(Mandatory)][string]$BatchName,
    [string]$Account = 'MIGTEST Volume Account',
    [string]$TargetOrg = 'cpq2rca'
)
$ErrorActionPreference = 'Continue'   # sf writes warnings to stderr; failures are checked explicitly and thrown
$env:SF_SKIP_NEW_VERSION_CHECK = 'true'   # the sf 'update available' stderr warning is fatal under Stop in PS 5.1
if ($TargetOrg -ne 'cpq2rca') { throw 'Only the cpq2rca org may be used.' }
function Invoke-Soql([string]$soql) { (sf data query --target-org $TargetOrg -q $soql --json 2>$null | ConvertFrom-Json).result }
function Get-Date2($v) { if ($v) { [DateTimeOffset]::Parse($v).UtcDateTime } }

$b = (Invoke-Soql "SELECT Id, Name, Status__c, CreatedDate, Submitted_At__c, Completed_At__c, Total_Jobs__c, Succeeded_Jobs__c, Failed_Jobs__c FROM Migration_Batch__c WHERE Name = '$BatchName'").records[0]
if (-not $b) { throw "Batch $BatchName not found" }
$created = Get-Date2 $b.CreatedDate; $submitted = Get-Date2 $b.Submitted_At__c; $completed = Get-Date2 $b.Completed_At__c
Write-Output "Batch $($b.Name) [$($b.Status__c)]  total=$($b.Total_Jobs__c) succeeded=$($b.Succeeded_Jobs__c) failed=$($b.Failed_Jobs__c)"
Write-Output "  created   $created UTC"
if ($submitted) { Write-Output ("  submitted $submitted UTC  (+{0:N0} s dispatch)" -f ($submitted - $created).TotalSeconds) }
if ($completed) {
    $wall = ($completed - $created).TotalSeconds
    Write-Output ("  completed $completed UTC  -> WALL {0:N0} s ({1:N1} min), {2:N1} quotes/min" -f $wall, ($wall / 60), ($b.Total_Jobs__c / ($wall / 60)))
}

Write-Output "`nChunks (by Worker_Trace_Id__c):"
$jobs = (Invoke-Soql "SELECT Worker_Trace_Id__c, Started_At__c, Completed_At__c, Status__c, Migrated_Line_Count__c FROM Migration_Job__c WHERE Migration_Batch__c = '$($b.Id)'").records
$jobs | Group-Object Worker_Trace_Id__c | ForEach-Object {
    $s = ($_.Group | ForEach-Object { Get-Date2 $_.Started_At__c } | Where-Object { $_ } | Measure-Object -Minimum).Minimum
    $e = ($_.Group | ForEach-Object { Get-Date2 $_.Completed_At__c } | Where-Object { $_ } | Measure-Object -Maximum).Maximum
    $ok = @($_.Group | Where-Object Status__c -eq 'Succeeded').Count
    $dur = if ($s -and $e) { '{0,5:N0} s' -f ($e - $s).TotalSeconds } else { '    ?' }
    [pscustomobject]@{ Chunk = $_.Name; Jobs = $_.Count; Succeeded = $ok; Start = $s; End = $e; Duration = $dur }
} | Sort-Object Start | Format-Table -AutoSize | Out-String | Write-Output
$jobs | Where-Object Status__c -ne 'Succeeded' | Group-Object Status__c | ForEach-Object { Write-Output "  not succeeded: $($_.Name) x $($_.Count)" }

Write-Output "Integrity ($Account):"
$acc = "Opportunity.Account.Name = '$Account'"
$checks = [ordered]@{
    cpqQuotes      = "SELECT COUNT() FROM SBQQ__Quote__c WHERE SBQQ__Account__r.Name = '$Account'"
    cpqLines       = "SELECT COUNT() FROM SBQQ__QuoteLine__c WHERE SBQQ__Quote__r.SBQQ__Account__r.Name = '$Account'"
    rcaQuotes      = "SELECT COUNT() FROM Quote WHERE $acc AND Legacy_Quote__c != null"
    rcaMigrated    = "SELECT COUNT() FROM Quote WHERE $acc AND IsMigrated__c = true"
    rcaLines       = "SELECT COUNT() FROM QuoteLineItem WHERE Quote.$acc AND Legacy_Quote_Line__c != null"
}
foreach ($k in $checks.Keys) { Write-Output ("  {0,-12} {1}" -f $k, (Invoke-Soql $checks[$k]).totalSize) }
$dupQ = (Invoke-Soql "SELECT Legacy_Quote__c k, COUNT(Id) c FROM Quote WHERE $acc AND Legacy_Quote__c != null GROUP BY Legacy_Quote__c HAVING COUNT(Id) > 1").totalSize
$dupL = (Invoke-Soql "SELECT Legacy_Quote_Line__c k, COUNT(Id) c FROM QuoteLineItem WHERE Quote.$acc AND Legacy_Quote_Line__c != null GROUP BY Legacy_Quote_Line__c HAVING COUNT(Id) > 1").totalSize
Write-Output ("  {0,-12} {1}" -f 'dupQuoteKeys', $dupQ)
Write-Output ("  {0,-12} {1}" -f 'dupLineKeys', $dupL)
