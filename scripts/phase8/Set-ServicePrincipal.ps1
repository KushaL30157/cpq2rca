<#
.SYNOPSIS
  Stores the service's OAuth client id/secret (from migration-service/.env) on the Salesforce External Credential
  principal "MigrationService" via the Connect API (/named-credentials/credential), as the cpq2rca admin (D-56).
  The secret is sent only to Salesforce and never printed.
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\phase8\Set-ServicePrincipal.ps1
#>
param([string]$TargetOrg = 'cpq2rca')
$root = Resolve-Path (Join-Path $PSScriptRoot '..\..')
$envMap = @{}
Get-Content (Join-Path $root 'migration-service\.env') | ForEach-Object { if ($_ -match '^([^=#]+)=(.*)$') { $envMap[$matches[1].Trim()] = $matches[2].Trim() } }
if (-not $envMap['SERVICE_CLIENT_ID'] -or -not $envMap['SERVICE_CLIENT_SECRET']) { throw 'SERVICE_CLIENT_ID / SERVICE_CLIENT_SECRET missing in .env' }

$org = (sf org display --target-org $TargetOrg --json 2>$null | ConvertFrom-Json).result
if (-not $org.id.StartsWith('00DdN000012SXAg')) { throw "Wrong org: $($org.id)" }
# `sf org display` masks the access token, so the authenticated call is made by the sf CLI itself (sf api request rest).
$path = '/services/data/v68.0/named-credentials/credential'
$body = @{
    externalCredential     = 'Migration_Service'
    principalName          = 'MigrationService'
    principalType          = 'NamedPrincipal'
    authenticationProtocol = 'Oauth'
    authenticationProtocolVariant = 'ClientCredentialsClientSecret'
    credentials            = @{
        clientId     = @{ value = $envMap['SERVICE_CLIENT_ID']; encrypted = $false }
        clientSecret = @{ value = $envMap['SERVICE_CLIENT_SECRET']; encrypted = $true }
    }
} | ConvertTo-Json -Depth 5

$tmp = Join-Path $env:TEMP ('cpq2rca_cred_' + [guid]::NewGuid().ToString('N') + '.json')
[IO.File]::WriteAllText($tmp, $body, (New-Object Text.UTF8Encoding($false)))
try {
    foreach ($method in 'POST', 'PUT') {
        $out = (sf api request rest $path --method $method --body "@$tmp" --target-org $TargetOrg 2>$null) -join "`n"
        $res = $null; try { $res = $out | ConvertFrom-Json } catch { }
        if ($res -and $res.principalName) {
            Write-Output "$method ok: principal '$($res.principalName)' on '$($res.externalCredential)'; clientId and clientSecret stored (secret encrypted)"
            return
        }
        Write-Output ("$method failed: " + ($out -replace [regex]::Escape($envMap['SERVICE_CLIENT_SECRET']), '***'))
    }
    throw 'Could not store the credential via the Connect API. Use the Setup UI steps in docs/phases/Phase-08-Python-Gateway.md'
} finally {
    Remove-Item $tmp -Force -ErrorAction SilentlyContinue
}
