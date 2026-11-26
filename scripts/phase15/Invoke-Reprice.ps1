<#
.SYNOPSIS
  Phase 15: asks the local migration service to reprice migrated quotes (POST /v1/reprices).
  The service runs Place Sales Transaction (Force pricing, configuration skipped) and writes
  Migration_Job__c.Reprice_Status__c / Reprice_Error__c / Repriced_At__c.
.EXAMPLE
  # one batch (e.g. a re-run after failed reprices)
  powershell -ExecutionPolicy Bypass -File scripts\phase15\Invoke-Reprice.ps1 -BatchId a1MdN000007qI9hUAE
.EXAMPLE
  # backfill: every Succeeded job whose RCA quote is not priced yet (at most 2000 per call)
  powershell -ExecutionPolicy Bypass -File scripts\phase15\Invoke-Reprice.ps1 -AllUnpriced
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\phase15\Invoke-Reprice.ps1 -JobIds a1NdN000000qbebUAA,a1NdN000000qe4bUAA
#>
param(
    [string]$BatchId,
    [string[]]$JobIds = @(),
    [switch]$AllUnpriced,
    [switch]$IncludePriced,                      # also reprice quotes that are already priced (onlyUnpriced = false)
    [string]$ServiceUrl = 'http://127.0.0.1:8000',
    [string]$TargetOrg = 'cpq2rca'
)
$ErrorActionPreference = 'Continue'              # sf writes warnings to stderr (fatal under Stop in PS 5.1)
$env:SF_SKIP_NEW_VERSION_CHECK = 'true'
if ($TargetOrg -ne 'cpq2rca') { throw 'Only the cpq2rca org may be used.' }

if ($AllUnpriced) {
    $soql = "SELECT Id FROM Migration_Job__c WHERE Status__c = 'Succeeded' AND RCA_Quote__c != null " +
            "AND RCA_Quote__r.CalculationStatus NOT IN ('CompletedWithTax','CompletedWithPricing') LIMIT 2000"
    $res = (sf data query --target-org $TargetOrg -q $soql --json 2>$null | Out-String) | ConvertFrom-Json
    $JobIds = @($res.result.records | ForEach-Object { $_.Id })
    Write-Output "Unpriced succeeded jobs found: $($JobIds.Count)"
    if ($JobIds.Count -eq 0) { return }
}
if (-not $BatchId -and $JobIds.Count -eq 0) { throw 'Give -BatchId, -JobIds or -AllUnpriced.' }

# Service client credentials from migration-service/.env (never typed or stored elsewhere, D-56)
$envFile = Join-Path $PSScriptRoot '..\..\migration-service\.env'
$cfg = @{}
Get-Content $envFile | Where-Object { $_ -match '^\s*([A-Z_]+)\s*=\s*(.*)$' } | ForEach-Object {
    $m = [regex]::Match($_, '^\s*([A-Z_]+)\s*=\s*(.*)$'); $cfg[$m.Groups[1].Value] = $m.Groups[2].Value.Trim()
}
$tok = Invoke-RestMethod -Method Post "$ServiceUrl/oauth/token" -Body @{
    grant_type = 'client_credentials'; client_id = $cfg['SERVICE_CLIENT_ID']; client_secret = $cfg['SERVICE_CLIENT_SECRET'] }

$body = @{ onlyUnpriced = (-not $IncludePriced) }
if ($BatchId) { $body.batchId = $BatchId }
if ($JobIds.Count) { $body.jobIds = $JobIds }
try {
    $r = Invoke-RestMethod -Method Post "$ServiceUrl/v1/reprices" -ContentType 'application/json' `
        -Headers @{ Authorization = "Bearer $($tok.access_token)" } -Body ($body | ConvertTo-Json -Compress)
    Write-Output "Accepted: $($r.accepted) (request $($r.requestId)). Progress: migration-service\data\uvicorn.log ('reprice ... finished')"
} catch {
    Write-Output "Rejected: $($_.Exception.Message) $($_.ErrorDetails.Message)"
}
