<#
.SYNOPSIS  Stops the uvicorn service and the Cloudflare tunnel started by Start-LocalService.ps1.
#>
$pids = Join-Path $PSScriptRoot '..\..\migration-service\data\pids.json'
if (-not (Test-Path $pids)) { Write-Output 'Nothing to stop (no pids.json).'; return }
$p = Get-Content $pids -Raw | ConvertFrom-Json
foreach ($id in @($p.apiPid, $p.tunnelPid)) {
    try { Stop-Process -Id $id -Force -ErrorAction Stop; Write-Output "stopped $id" } catch { Write-Output "process $id not running" }
}
Remove-Item $pids -Force
