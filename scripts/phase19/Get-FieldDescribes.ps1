param(
    [string]$OutputPath = (Join-Path $PSScriptRoot '../../migration-service/data/phase19-describes.json')
)
$ErrorActionPreference = 'Stop'
$env:SF_DISABLE_LOG_FILE = 'true'
$identities = @('cpq2rca', 'cpq2rca-migint')
$auth = sf org list auth --json | ConvertFrom-Json
foreach ($identity in $identities) {
    if (-not ($auth.result | Where-Object { $_.alias -eq $identity -and $_.orgId -like '00DdN000012SXAg*' })) {
        throw "Wrong or missing org for $identity"
    }
}
$objects = @(
    'SBQQ__Quote__c', 'SBQQ__QuoteLine__c', 'SBQQ__QuoteLineGroup__c', 'SBQQ__ConfigurationAttribute__c',
    'SBQQ__ProductOption__c', 'SBQQ__Dimension__c', 'Quote', 'QuoteLineItem', 'QuoteLineGroup',
    'QuoteLineRelationship', 'QuoteLineItemAttribute', 'Product2', 'ProductSellingModel',
    'ProductSellingModelOption', 'ProductRelatedComponent', 'AttributeDefinition', 'AttributePicklistValue',
    'PricebookEntry', 'CurrencyType'
)
$inventory = [ordered]@{}
foreach ($object in $objects) {
    $inventory[$object] = [ordered]@{}
    foreach ($identity in $identities) {
        $description = sf sobject describe --sobject $object --target-org $identity --api-version 68.0 --json 2>$null |
            ConvertFrom-Json
        if ($description.status -eq 0) {
            $inventory[$object][$identity] = @{
                queryable = $description.result.queryable
                createable = $description.result.createable
                updateable = $description.result.updateable
                fields = @($description.result.fields | Select-Object name,type,custom,createable,updateable,calculated,referenceTo)
            }
        } elseif ($description.name -in @('NOT_FOUND', 'INVALID_TYPE', 'INSUFFICIENT_ACCESS')) {
            $inventory[$object][$identity] = @{ error = $description.name }
        } else {
            throw "Describe failed for $object as $identity"
        }
    }
}
New-Item -ItemType Directory -Force -Path (Split-Path -Parent $OutputPath) | Out-Null
$inventory | ConvertTo-Json -Depth 12 -Compress | Set-Content -LiteralPath $OutputPath -Encoding UTF8
