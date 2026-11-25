<#
.SYNOPSIS
  Seeds N CPQ-calculated volume quotes on "MIGTEST Volume Account" (D-63) in slices, then waits for the CPQ calculator.
  Each slice is one anonymous Apex run of scripts/apex/phase12_seed_volume.apex with START/COUNT/RESET rewritten
  (RESET only on the first slice, so earlier volume data is replaced once). Stops on the first failed slice; no retries.
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\phase12\Seed-Volume.ps1 -Total 500 -Slice 50
#>
param(
    [int]$Total = 500,
    [int]$Slice = 50,
    [int]$CalcTimeoutMin = 20,
    [string]$TargetOrg = 'cpq2rca'
)
$ErrorActionPreference = 'Continue'   # sf writes warnings to stderr; failures are checked explicitly and thrown
$env:SF_SKIP_NEW_VERSION_CHECK = 'true'   # the sf 'update available' stderr warning is fatal under Stop in PS 5.1
if ($TargetOrg -ne 'cpq2rca') { throw 'Only the cpq2rca org may be used.' }
$template = Get-Content (Join-Path $PSScriptRoot '..\apex\phase12_seed_volume.apex') -Raw
$tmp = Join-Path ([IO.Path]::GetTempPath()) 'cpq2rca_seed_volume_slice.apex'
$sw = [Diagnostics.Stopwatch]::StartNew()

for ($start = 1; $start -le $Total; $start += $Slice) {
    $count = [Math]::Min($Slice, $Total - $start + 1)
    $reset = if ($start -eq 1) { 'true' } else { 'false' }
    $apex = $template `
        -replace 'final Integer START = \d+;', "final Integer START = $start;" `
        -replace 'final Integer COUNT = \d+;', "final Integer COUNT = $count;" `
        -replace 'final Boolean RESET = \w+;', "final Boolean RESET = $reset;"
    [IO.File]::WriteAllText($tmp, $apex, (New-Object Text.UTF8Encoding($false)))   # no BOM: Apex rejects it
    $t = [Diagnostics.Stopwatch]::StartNew()
    $res = (sf apex run --file $tmp --target-org $TargetOrg --json 2>$null | Out-String) | ConvertFrom-Json
    $r = if ($res.result) { $res.result } else { $res.data }   # on failure sf puts the details in .data
    if (-not $r.success) {
        throw "Slice $start..$($start + $count - 1) FAILED: $($r.compileProblem) $($r.exceptionMessage) $($r.exceptionStackTrace)"
    }
    $line = ($r.logs -split "`n" | Select-String 'USER_DEBUG.*VOLUME seeded' | Select-Object -First 1)
    Write-Output ("slice {0,4}..{1,4}: {2,5:N1} s  {3}" -f $start, ($start + $count - 1), $t.Elapsed.TotalSeconds, ($line -replace '^.*\|ERROR\|', ''))
}
$seedSec = $sw.Elapsed.TotalSeconds
Write-Output ("Seed done: {0} quotes in {1:N1} s. Waiting for the CPQ calculator..." -f $Total, $seedSec)

$calc = [Diagnostics.Stopwatch]::StartNew()
$q = "SELECT COUNT() FROM SBQQ__Quote__c WHERE SBQQ__Account__r.Name = 'MIGTEST Volume Account' AND SBQQ__Uncalculated__c = false"
do {
    Start-Sleep -Seconds 15
    $done = (sf data query --target-org $TargetOrg -q $q --json 2>$null | ConvertFrom-Json).result.totalSize
    Write-Output ("  calculated {0}/{1} after {2:N0} s" -f $done, $Total, $calc.Elapsed.TotalSeconds)
} while ($done -lt $Total -and $calc.Elapsed.TotalMinutes -lt $CalcTimeoutMin)

if ($done -lt $Total) { throw "CPQ calculation incomplete after $CalcTimeoutMin min: $done/$Total" }
Write-Output ("CPQ calculation done: {0}/{1} in {2:N0} s (seed {3:N1} s, total {4:N0} s)" -f $done, $Total, $calc.Elapsed.TotalSeconds, $seedSec, $sw.Elapsed.TotalSeconds)
