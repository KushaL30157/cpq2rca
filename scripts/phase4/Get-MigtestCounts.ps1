<#
.SYNOPSIS
  Prints the count of every kind of MIGTEST test record in cpq2rca (Phase 4 inventory; used by T4-1 and T4-8).
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\phase4\Get-MigtestCounts.ps1
#>
param([string]$TargetOrg = 'cpq2rca')
$checks = [ordered]@{
    products  = "SELECT COUNT() FROM Product2 WHERE ProductCode LIKE 'P-CPQ-%' OR ProductCode LIKE 'P-RCA-%'"
    pbe       = "SELECT COUNT() FROM PricebookEntry WHERE Product2.ProductCode LIKE 'P-CPQ-%' OR Product2.ProductCode LIKE 'P-RCA-%'"
    psmo      = "SELECT COUNT() FROM ProductSellingModelOption WHERE Product2.ProductCode LIKE 'P-RCA-%'"
    accounts  = "SELECT COUNT() FROM Account WHERE Name = 'MIGTEST Account'"
    contacts  = "SELECT COUNT() FROM Contact WHERE Account.Name = 'MIGTEST Account'"
    opps      = "SELECT COUNT() FROM Opportunity WHERE Account.Name = 'MIGTEST Account'"
    cpqQuotes = "SELECT COUNT() FROM SBQQ__Quote__c WHERE SBQQ__Account__r.Name = 'MIGTEST Account'"
    cpqLines  = "SELECT COUNT() FROM SBQQ__QuoteLine__c WHERE SBQQ__Quote__r.SBQQ__Account__r.Name = 'MIGTEST Account'"
    rcaQuotes = "SELECT COUNT() FROM Quote WHERE Opportunity.Account.Name = 'MIGTEST Account'"
}
$parts = foreach ($name in $checks.Keys) {
    $res = sf data query --target-org $TargetOrg -q $checks[$name] --json 2>$null | ConvertFrom-Json
    "$name=$($res.result.totalSize)"
}
Write-Output ($parts -join ' ')
