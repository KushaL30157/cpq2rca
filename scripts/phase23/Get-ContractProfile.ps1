<#
.SYNOPSIS
  Phase 23: READ-ONLY lineage profile of CPQ contracts (prototype of the Phase 26 discovery rules R1-R8).

.DESCRIPTION
  For each contract: original quote -> order (R1), master-contract quotes -> orders (R2; renewals excluded),
  all lines of those orders with their subscription / asset links, subscriptions by contract (R6 completeness),
  assets from scoped lines (R7), and flags for lines without SBQQ__Contract__c (D-118) and shared orders (R8).
  Only SOQL queries are run. Output is Markdown (stdout, and -OutFile if given).

.EXAMPLE
  .\scripts\phase23\Get-ContractProfile.ps1                                   # all "MIGTEST Phase 23" contracts
  .\scripts\phase23\Get-ContractProfile.ps1 -ContractId 800dN00000WjcjRQAR   # one contract
#>
param(
    [string]$Account = 'MIGTEST Phase 23',
    [string[]]$ContractId,
    [string]$OutFile
)
$ErrorActionPreference = 'Continue'
$org = 'cpq2rca'

function Get-Rows([string]$soql) {
    $json = (& sf data query --target-org $org --json -q $soql 2>$null | Out-String)
    $res = $json | ConvertFrom-Json
    if ($res.status -ne 0) { throw "Query failed: $($res.message) :: $soql" }
    return @($res.result.records)
}
function In([object[]]$ids) {
    $u = @($ids | Where-Object { $_ } | Sort-Object -Unique)
    if ($u.Count -eq 0) { return "('000000000000000AAA')" }
    return "('" + ($u -join "','") + "')"
}
function Short([string]$id) { if ($id) { return $id.Substring(0, [Math]::Min(15, $id.Length)) } return '-' }

if (-not $ContractId) {
    $ContractId = @(Get-Rows "SELECT Id FROM Contract WHERE Account.Name = '$Account' ORDER BY ContractNumber" | ForEach-Object { $_.Id })
}
$out = New-Object System.Collections.Generic.List[string]
$out.Add("# Contract lineage profile ($(Get-Date -Format 'yyyy-MM-dd HH:mm'))")
$summary = New-Object System.Collections.Generic.List[string]
$summary.Add('| Contract | Fixture | Term | Orders (orig + amend) | Lines | Subs | Assets | Excluded renewals | Flags |')
$summary.Add('|---|---|---|---|---|---|---|---|---|')

foreach ($cid in $ContractId) {
    $c = (Get-Rows "SELECT Id, ContractNumber, StartDate, EndDate, Status, SBQQ__Quote__c, SBQQ__Quote__r.Name, SBQQ__Quote__r.SBQQ__Type__c, SBQQ__Quote__r.SBQQ__BillingName__c, SBQQ__Order__c, SBQQ__Order__r.OrderNumber, SBQQ__RenewalQuoted__c FROM Contract WHERE Id = '$cid'")[0]
    $quotes = @(Get-Rows "SELECT Id, Name, SBQQ__Type__c, SBQQ__Status__c, SBQQ__Ordered__c, SBQQ__MasterContract__c, SBQQ__StartDate__c, SBQQ__BillingName__c FROM SBQQ__Quote__c WHERE Id = '$($c.SBQQ__Quote__c)' OR SBQQ__MasterContract__c = '$cid'")
    $renewals = @(Get-Rows "SELECT Id, Name, SBQQ__Ordered__c FROM SBQQ__Quote__c WHERE SBQQ__Opportunity2__r.SBQQ__RenewedContract__c = '$cid'")
    $included = @($quotes | Where-Object { $_.Id -eq $c.SBQQ__Quote__c -or $_.SBQQ__Type__c -ne 'Renewal' })
    $excludedQ = @($quotes | Where-Object { $_.Id -ne $c.SBQQ__Quote__c -and $_.SBQQ__Type__c -eq 'Renewal' }) + $renewals
    $orders = @(Get-Rows ("SELECT Id, OrderNumber, Type, Status, EffectiveDate, CreatedDate, TotalAmount, SBQQ__Contracted__c, SBQQ__Quote__c FROM Order WHERE SBQQ__Quote__c IN " + (In ($included | ForEach-Object { $_.Id })) + " ORDER BY EffectiveDate, CreatedDate"))
    $items = @(Get-Rows ("SELECT Id, OrderId, Product2.ProductCode, Quantity, UnitPrice, TotalPrice, ServiceDate, EndDate, SBQQ__Contract__c, SBQQ__Subscription__c, SBQQ__Asset__c, SBQQ__RevisedOrderProduct__c, SBQQ__ContractAction__c, SBQQ__RequiredBy__c, SBQQ__BundleRoot__c FROM OrderItem WHERE OrderId IN " + (In ($orders | ForEach-Object { $_.Id })) + " OR SBQQ__Contract__c = '$cid'"))
    $subs = @(Get-Rows "SELECT Id, Name, SBQQ__Product__r.ProductCode, SBQQ__Quantity__c, SBQQ__StartDate__c, SBQQ__EndDate__c, SBQQ__OrderProduct__c, SBQQ__RevisedSubscription__c, SBQQ__RequiredById__c, SBQQ__TerminatedDate__c, SBQQ__SegmentIndex__c FROM SBQQ__Subscription__c WHERE SBQQ__Contract__c = '$cid'")
    $itemIds = @($items | ForEach-Object { $_.Id })
    $assets = @(Get-Rows ("SELECT Id, Name, Product2.ProductCode, Quantity, SBQQ__OrderProduct__c, SBQQ__RevisedAsset__c, SBQQ__RequiredByAsset__c, SBQQ__RequiredBySubscription__c FROM Asset WHERE Id IN " + (In ($items | ForEach-Object { $_.SBQQ__Asset__c })) + " OR SBQQ__OrderProduct__c IN " + (In $itemIds)))

    $fixture = if ($c.SBQQ__Quote__r) { $c.SBQQ__Quote__r.SBQQ__BillingName__c } else { '' }
    $flags = New-Object System.Collections.Generic.List[string]
    $out.Add('')
    $out.Add("## Contract #$($c.ContractNumber) ``$($c.Id)`` $fixture")
    $out.Add("$($c.StartDate) .. $($c.EndDate), $($c.Status). SBQQ__Quote__c = $($c.SBQQ__Quote__r.Name) ($($c.SBQQ__Quote__r.SBQQ__Type__c)); SBQQ__Order__c = #$($c.SBQQ__Order__r.OrderNumber); RenewalQuoted = $($c.SBQQ__RenewalQuoted__c)")
    $out.Add('```')
    foreach ($q in $included) {
        $role = if ($q.Id -eq $c.SBQQ__Quote__c) { 'ORIGINAL' } elseif ($q.SBQQ__Type__c -eq 'Amendment') { 'AMENDMENT' } else { 'ADD-ON?' }
        $out.Add("$role quote $($q.Name) type=$($q.SBQQ__Type__c) status=$($q.SBQQ__Status__c) ordered=$($q.SBQQ__Ordered__c) start=$($q.SBQQ__StartDate__c)")
        foreach ($o in @($orders | Where-Object { $_.SBQQ__Quote__c -eq $q.Id })) {
            $out.Add("  +-- Order #$($o.OrderNumber) $($o.Type) $($o.Status) eff=$($o.EffectiveDate) total=$($o.TotalAmount) contracted=$($o.SBQQ__Contracted__c)")
            foreach ($i in @($items | Where-Object { $_.OrderId -eq $o.Id })) {
                $owner = if ($i.SBQQ__Contract__c -eq $cid) { 'C' } elseif ($i.SBQQ__Contract__c) { "OTHER:$(Short $i.SBQQ__Contract__c)" } else { 'no-contract' }
                if ($owner -like 'OTHER*') { $flags.Add("SHARED_ORDER #$($o.OrderNumber)") }
                if ($owner -eq 'no-contract') { $flags.Add('D-118 line') }
                $rev = if ($i.SBQQ__RevisedOrderProduct__c) { " revises=$(Short $i.SBQQ__RevisedOrderProduct__c)" } else { '' }
                $par = if ($i.SBQQ__RequiredBy__c) { " parent=$(Short $i.SBQQ__RequiredBy__c)" } else { '' }
                $out.Add(("  |    +-- {0} {1} qty={2} @{3} total={4} {5}..{6} [{7}] action={8} sub={9} asset={10}{11}{12}" -f (Short $i.Id), $i.Product2.ProductCode, $i.Quantity, $i.UnitPrice, $i.TotalPrice, $i.ServiceDate, $i.EndDate, $owner, $i.SBQQ__ContractAction__c, (Short $i.SBQQ__Subscription__c), (Short $i.SBQQ__Asset__c), $rev, $par))
            }
        }
    }
    foreach ($q in $excludedQ) { $out.Add("EXCLUDED renewal quote $($q.Name) ordered=$($q.SBQQ__Ordered__c)") }
    $orphan = @($items | Where-Object { $_.SBQQ__Contract__c -eq $cid -and ($orders.Id -notcontains $_.OrderId) })
    foreach ($i in $orphan) { $flags.Add('LINE_ON_UNDISCOVERED_ORDER'); $out.Add("UNDISCOVERED order line $(Short $i.Id) order=$(Short $i.OrderId)") }
    foreach ($s in $subs) {
        $ok = if ($itemIds -contains $s.SBQQ__OrderProduct__c) { 'ok' } else { $flags.Add('SUB_WITHOUT_ORDER_LINE'); 'MISSING ORIGIN' }
        $extra = @()
        if ($s.SBQQ__RevisedSubscription__c) { $extra += "revises=$(Short $s.SBQQ__RevisedSubscription__c)" }
        if ($s.SBQQ__RequiredById__c) { $extra += "requiredBy=$(Short $s.SBQQ__RequiredById__c)" }
        if ($s.SBQQ__TerminatedDate__c) { $extra += "terminated=$($s.SBQQ__TerminatedDate__c)" }
        if ($s.SBQQ__SegmentIndex__c) { $extra += "segment=$($s.SBQQ__SegmentIndex__c)" }
        $out.Add(("SUB {0} {1} qty={2} {3}..{4} line={5} ({6}) {7}" -f $s.Name, $s.SBQQ__Product__r.ProductCode, $s.SBQQ__Quantity__c, $s.SBQQ__StartDate__c, $s.SBQQ__EndDate__c, (Short $s.SBQQ__OrderProduct__c), $ok, ($extra -join ' ')))
    }
    foreach ($a in $assets) {
        $extra = @()
        if ($a.SBQQ__RevisedAsset__c) { $extra += "revises=$(Short $a.SBQQ__RevisedAsset__c)" }
        if ($a.SBQQ__RequiredByAsset__c) { $extra += "requiredByAsset=$(Short $a.SBQQ__RequiredByAsset__c)" }
        if ($a.SBQQ__RequiredBySubscription__c) { $extra += "requiredBySub=$(Short $a.SBQQ__RequiredBySubscription__c)" }
        $out.Add(("ASSET {0} {1} qty={2} line={3} {4}" -f (Short $a.Id), $a.Product2.ProductCode, $a.Quantity, (Short $a.SBQQ__OrderProduct__c), ($extra -join ' ')))
    }
    $out.Add('```')
    $amend = @($orders | Where-Object { $_.SBQQ__Quote__c -ne $c.SBQQ__Quote__c }).Count
    $f = (@($flags | Sort-Object -Unique) -join ', ')
    $summary.Add("| #$($c.ContractNumber) | $($fixture -replace 'MIGTEST P23 ', '') | $($c.StartDate)..$($c.EndDate) | $($orders.Count - $amend) + $amend | $($items.Count) | $($subs.Count) | $($assets.Count) | $($excludedQ.Count) | $f |")
}
$text = (@($summary) + @($out)) -join "`r`n"
Write-Output $text
if ($OutFile) { $text | Out-File -FilePath $OutFile -Encoding utf8 }
