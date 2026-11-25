<#
.SYNOPSIS
  Points the Salesforce Named Credential + External Credential "Migration_Service" at the given service URL (D-55),
  and deploys just those two components to cpq2rca. Re-run whenever the tunnel URL changes.
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\phase8\Set-ServiceEndpoint.ps1 -BaseUrl https://abc-def.trycloudflare.com
#>
param([Parameter(Mandatory)][string]$BaseUrl, [string]$TargetOrg = 'cpq2rca')
$ErrorActionPreference = 'Stop'
$BaseUrl = $BaseUrl.TrimEnd('/')
if ($BaseUrl -notmatch '^https://') { throw 'BaseUrl must be https://' }
$root = Resolve-Path (Join-Path $PSScriptRoot '..\..')
$nc = Join-Path $root 'force-app\main\default\namedCredentials\Migration_Service.namedCredential-meta.xml'
$ec = Join-Path $root 'force-app\main\default\externalCredentials\Migration_Service.externalCredential-meta.xml'

function Set-ParamValue([string]$file, [string]$paramName, [string]$value) {
    [xml]$x = Get-Content $file -Raw
    $ns = New-Object Xml.XmlNamespaceManager($x.NameTable); $ns.AddNamespace('m', 'http://soap.sforce.com/2006/04/metadata')
    $node = $x.SelectSingleNode("//m:*[m:parameterName='$paramName']/m:parameterValue", $ns)
    if (-not $node) { throw "parameter $paramName not found in $file" }
    $node.InnerText = $value
    $settings = New-Object Xml.XmlWriterSettings; $settings.Indent = $true; $settings.Encoding = New-Object Text.UTF8Encoding($false)
    $w = [Xml.XmlWriter]::Create($file, $settings); $x.Save($w); $w.Close()
}
Set-ParamValue $nc 'Url' $BaseUrl
Set-ParamValue $ec 'AuthProviderUrl' "$BaseUrl/oauth/token"

$ErrorActionPreference = 'Continue'   # sf writes harmless warnings (e.g. "update available") to stderr
$r = sf project deploy start --metadata 'NamedCredential:Migration_Service' --metadata 'ExternalCredential:Migration_Service' --target-org $TargetOrg --wait 15 --json 2>$null | ConvertFrom-Json
if ($r.status -ne 0) { throw "deploy failed: $($r.message) $($r.result.details.componentFailures | % { $_.problem })" }
Write-Output "Named Credential -> $BaseUrl ; token URL -> $BaseUrl/oauth/token (deploy $($r.result.id))"
