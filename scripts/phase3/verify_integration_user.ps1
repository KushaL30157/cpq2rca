<#
.SYNOPSIS
  Phase 3 exit tests T3-4..T3-8, run AS the integration user (alias cpq2rca-migint, JWT Bearer).
  Proves the Bulk API 2.0 read/write access the Python worker needs, and that forbidden actions are rejected.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\phase3\verify_integration_user.ps1
  (Prerequisite: sf org login jwt ... --alias cpq2rca-migint ; see docs/phases/Phase-03-Security-Integration.md)
#>
$ErrorActionPreference = 'Continue'
$Alias = 'cpq2rca-migint'
$ExpectedOrg = '00DdN000012SXAg'
$Root = Resolve-Path (Join-Path $PSScriptRoot '..\..')
$Spike = Join-Path $Root 'scripts\spike\phase0'
$Work = Join-Path $env:TEMP ('cpq2rca_phase3_' + (Get-Date -Format 'yyyyMMddHHmmss'))
New-Item -ItemType Directory -Force $Work | Out-Null
$script:fail = 0

function Write-Result([string]$id, [bool]$ok, [string]$detail) {
    if (-not $ok) { $script:fail++ }
    Write-Output ("{0} {1} {2}" -f $(if ($ok) { 'PASS' } else { 'FAIL' }), $id, $detail)
}
function Invoke-SfJson([string[]]$sfArgs) {
    $out = & sf @sfArgs --json 2>$null
    try { return ($out | ConvertFrom-Json) } catch { return [pscustomobject]@{ status = 99; message = ($out -join ' ') } }
}

# --- Guard: alias must be the integration user in cpq2rca ---
$disp = Invoke-SfJson @('org', 'display', '--target-org', $Alias)
if ($disp.status -ne 0 -or -not $disp.result.id.StartsWith($ExpectedOrg)) { throw "Alias $Alias is not connected to cpq2rca ($ExpectedOrg). Aborting." }
Write-Output "Connected as $($disp.result.username) to org $($disp.result.id)"

# --- T3-4: Bulk API 2.0 extract queries from spec section 7 (a)-(g) ---
$queries = [ordered]@{
    'a quotes'  = "SELECT Id, Name, SBQQ__Type__c, SBQQ__Ordered__c, SBQQ__Status__c, SBQQ__Account__r.Name, SBQQ__Opportunity2__c, SBQQ__Opportunity2__r.Pricebook2Id, SBQQ__PricebookId__c, SBQQ__StartDate__c, SBQQ__ExpirationDate__c, SBQQ__PrimaryContact__c, SBQQ__PrimaryContact__r.Email, SBQQ__PrimaryContact__r.Phone, SBQQ__PrimaryContact__r.Fax, SBQQ__PaymentTerms__c, SBQQ__BillingName__c, SBQQ__BillingStreet__c, SBQQ__BillingCity__c, SBQQ__BillingState__c, SBQQ__BillingPostalCode__c, SBQQ__BillingCountry__c, SBQQ__ShippingName__c, SBQQ__ShippingStreet__c, SBQQ__ShippingCity__c, SBQQ__ShippingState__c, SBQQ__ShippingPostalCode__c, SBQQ__ShippingCountry__c, CurrencyIsoCode FROM SBQQ__Quote__c"
    'b lines'   = "SELECT Id, SBQQ__Quote__c, SBQQ__Product__c, SBQQ__Product__r.Name, SBQQ__Product__r.SBQQ__SubscriptionType__c, SBQQ__Quantity__c, SBQQ__EffectiveQuantity__c, SBQQ__NetPrice__c, SBQQ__NetTotal__c, SBQQ__RegularPrice__c, SBQQ__Discount__c, SBQQ__SegmentIndex__c, SBQQ__RequiredBy__c, SBQQ__Bundle__c, SBQQ__StartDate__c, SBQQ__EndDate__c, SBQQ__EffectiveStartDate__c, SBQQ__EffectiveEndDate__c, SBQQ__SubscriptionTerm__c FROM SBQQ__QuoteLine__c"
    'c rcaquote'= "SELECT Id, Legacy_Quote__c, IsMigrated__c FROM Quote"
    'd product' = "SELECT Id, Name, Legacy_CPQ_Product__c FROM Product2"
    'e pbe'     = "SELECT Id, Product2Id, Pricebook2Id, CurrencyIsoCode, ProductSellingModelId, IsActive FROM PricebookEntry"
    'f psmo'    = "SELECT Id, Product2Id, ProductSellingModelId, ProductSellingModel.SellingModelType, IsDefault FROM ProductSellingModelOption"
    'g stdpb'   = "SELECT Id FROM Pricebook2 WHERE IsStandard = true"
    'h jobs'    = "SELECT Id, Idempotency_Key__c, Status__c FROM Migration_Job__c"
}
foreach ($k in $queries.Keys) {
    $file = Join-Path $Work (($k -replace ' ', '_') + '.csv')
    $r = Invoke-SfJson @('data', 'export', 'bulk', '--query', $queries[$k], '--output-file', $file, '--result-format', 'csv', '--wait', '10', '--target-org', $Alias)
    $rows = if (Test-Path $file) { (Get-Content $file | Measure-Object -Line).Lines - 1 } else { -1 }
    Write-Result "T3-4($k)" ($r.status -eq 0) ("rows=$rows jobId=$($r.result.jobId) $($r.message)")
}

# --- T3-5 / T3-6: write path with the Phase 0 spike CSVs (Bulk upsert -> update -> hard-delete rejected -> soft delete) ---
Push-Location $Spike
try {
    $s1 = Invoke-SfJson @('data', 'upsert', 'bulk', '--sobject', 'Quote', '--file', 'quote.csv', '--external-id', 'Legacy_Quote__c', '--line-ending', 'LF', '--wait', '10', '--target-org', $Alias)
    Write-Result 'T3-5(quote upsert)' ($s1.status -eq 0 -and $s1.result.jobInfo.numberRecordsFailed -eq 0) "jobId=$($s1.result.jobInfo.id) $($s1.message)"
    $s2 = Invoke-SfJson @('data', 'upsert', 'bulk', '--sobject', 'QuoteLineItem', '--file', 'lines.csv', '--external-id', 'Legacy_Quote_Line__c', '--line-ending', 'LF', '--wait', '10', '--target-org', $Alias)
    Write-Result 'T3-5(line upsert)' ($s2.status -eq 0 -and $s2.result.jobInfo.numberRecordsFailed -eq 0) "jobId=$($s2.result.jobInfo.id) $($s2.message)"
    $s5 = Invoke-SfJson @('data', 'upsert', 'bulk', '--sobject', 'QuoteLineItem', '--file', 'lines_update.csv', '--external-id', 'Legacy_Quote_Line__c', '--line-ending', 'LF', '--wait', '10', '--target-org', $Alias)
    Write-Result 'T3-5(line update)' ($s5.status -eq 0 -and $s5.result.jobInfo.numberRecordsFailed -eq 0) "jobId=$($s5.result.jobInfo.id) $($s5.message)"
} finally { Pop-Location }

$q = Invoke-SfJson @('data', 'query', '-q', "SELECT Id FROM Quote WHERE Legacy_Quote__c = 'SPIKEQ000000000001'", '--target-org', $Alias)
$idFile = Join-Path $Work 'spike_quote_ids.csv'
if ($q.result.totalSize -gt 0) {
    [IO.File]::WriteAllText($idFile, "Id`n$($q.result.records[0].Id)`n")
    $hd = Invoke-SfJson @('data', 'delete', 'bulk', '--sobject', 'Quote', '--file', $idFile, '--hard-delete', '--line-ending', 'LF', '--wait', '10', '--target-org', $Alias)
    $hdRejected = ($hd.status -ne 0) -or ($hd.result.jobInfo.numberRecordsFailed -gt 0)
    Write-Result 'T3-6(hard delete rejected)' $hdRejected ("status=$($hd.status) " + ($hd.message -replace '\s+', ' '))
    $sd = Invoke-SfJson @('data', 'delete', 'bulk', '--sobject', 'Quote', '--file', $idFile, '--line-ending', 'LF', '--wait', '10', '--target-org', $Alias)
    Write-Result 'T3-5(soft delete)' ($sd.status -eq 0 -and $sd.result.jobInfo.numberRecordsFailed -eq 0) "jobId=$($sd.result.jobInfo.id) $($sd.message)"
} else {
    Write-Result 'T3-5(find spike quote)' $false 'spike quote not found after upsert'
}
$left = Invoke-SfJson @('data', 'query', '-q', "SELECT COUNT() FROM Quote WHERE Legacy_Quote__c LIKE 'SPIKE%'", '--target-org', $Alias)
Write-Result 'T3-5(cleanup)' ($left.result.totalSize -eq 0) "spike quotes left=$($left.result.totalSize)"

# --- T3-7: CPQ must be read-only for the integration user ---
$anyCpq = Invoke-SfJson @('data', 'query', '-q', 'SELECT Id, SBQQ__Status__c FROM SBQQ__Quote__c LIMIT 1', '--target-org', $Alias)
if ($anyCpq.result.totalSize -gt 0) {
    $rec = $anyCpq.result.records[0]
    $upd = Invoke-SfJson @('data', 'update', 'record', '--sobject', 'SBQQ__Quote__c', '--record-id', $rec.Id, '--values', "SBQQ__Status__c='$($rec.SBQQ__Status__c)'", '--target-org', $Alias)
    Write-Result 'T3-7(CPQ update rejected)' ($upd.status -ne 0) ("status=$($upd.status) " + ($upd.message -replace '\s+', ' '))
} else { Write-Result 'T3-7(CPQ update rejected)' $false 'no CPQ quote to test with' }

# --- T3-8: objects outside the grant are not readable ---
$case = Invoke-SfJson @('data', 'query', '-q', 'SELECT Id FROM Case LIMIT 1', '--target-org', $Alias)
Write-Result 'T3-8(Case not readable)' ($case.status -ne 0) ("status=$($case.status) " + ($case.message -replace '\s+', ' '))

Remove-Item $Work -Recurse -Force -ErrorAction SilentlyContinue
if ($script:fail -eq 0) { Write-Output 'PHASE 3 INTEGRATION USER VERIFY: ALL PASS' } else { Write-Output "PHASE 3 INTEGRATION USER VERIFY: $($script:fail) FAILURE(S)"; exit 1 }
