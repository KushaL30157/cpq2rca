<#
.SYNOPSIS
  Restarts only the uvicorn API (to pick up code changes). The Cloudflare tunnel keeps running, so its URL stays the same.
#>
$svc = Resolve-Path (Join-Path $PSScriptRoot '..\..\migration-service')
$data = Join-Path $svc 'data'
$pidsFile = Join-Path $data 'pids.json'
if (-not (Test-Path $pidsFile)) { throw 'No pids.json; start everything with Start-LocalService.ps1' }
$p = Get-Content $pidsFile -Raw | ConvertFrom-Json
try { Stop-Process -Id $p.apiPid -Force -ErrorAction Stop; Write-Output "stopped API $($p.apiPid)" } catch { Write-Output "API $($p.apiPid) was not running" }
Start-Sleep -Seconds 1
$api = Start-Process -FilePath (Join-Path $svc '.venv\Scripts\python.exe') -ArgumentList '-m', 'uvicorn', 'app.api.main:app', '--host', '127.0.0.1', '--port', '8000' `
    -WorkingDirectory $svc -WindowStyle Hidden -PassThru `
    -RedirectStandardOutput (Join-Path $data 'uvicorn.out.log') -RedirectStandardError (Join-Path $data 'uvicorn.log')
@{ apiPid = $api.Id; tunnelPid = $p.tunnelPid } | ConvertTo-Json | Set-Content $pidsFile -Encoding utf8
Start-Sleep -Seconds 4
$url = (Get-Content (Join-Path $data 'tunnel_url.txt') -Raw).Trim()
try { $h = Invoke-RestMethod "$url/healthz" -TimeoutSec 20; Write-Output "API pid $($api.Id) restarted; via tunnel $url -> $($h.status)" }
catch { Write-Output "API restarted (pid $($api.Id)) but the tunnel check failed: $($_.Exception.Message). Run Start-LocalService.ps1 + Set-ServiceEndpoint.ps1" }
