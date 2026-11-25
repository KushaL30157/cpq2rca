<#
.SYNOPSIS
  Starts the migration service (uvicorn on :8000) and a Cloudflare quick tunnel to it (D-55).
  Prints the public https URL; it changes on every start, so then run Set-ServiceEndpoint.ps1 with it.
  Logs go to migration-service/data/. Stop both with Stop-LocalService.ps1.
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\phase8\Start-LocalService.ps1
#>
$ErrorActionPreference = 'Stop'
$svc = Resolve-Path (Join-Path $PSScriptRoot '..\..\migration-service')
$data = Join-Path $svc 'data'
New-Item -ItemType Directory -Force $data | Out-Null
$env:Path = [Environment]::GetEnvironmentVariable('Path', 'User') + ';' + [Environment]::GetEnvironmentVariable('Path', 'Machine')

$cf = (Get-Command cloudflared -ErrorAction SilentlyContinue).Source
if (-not $cf) { throw 'cloudflared not found. Install: winget install --id Cloudflare.cloudflared --scope user' }

$api = Start-Process -FilePath (Join-Path $svc '.venv\Scripts\python.exe') -ArgumentList '-m', 'uvicorn', 'app.api.main:app', '--host', '127.0.0.1', '--port', '8000' `
    -WorkingDirectory $svc -WindowStyle Hidden -PassThru `
    -RedirectStandardOutput (Join-Path $data 'uvicorn.out.log') -RedirectStandardError (Join-Path $data 'uvicorn.log')
$tunnelLog = Join-Path $data 'tunnel.log'
if (Test-Path $tunnelLog) { Remove-Item $tunnelLog -Force }
$tun = Start-Process -FilePath $cf -ArgumentList 'tunnel', '--no-autoupdate', '--url', 'http://127.0.0.1:8000' `
    -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $data 'tunnel.out.log') -RedirectStandardError $tunnelLog

@{ apiPid = $api.Id; tunnelPid = $tun.Id } | ConvertTo-Json | Set-Content (Join-Path $data 'pids.json') -Encoding utf8

$url = $null
for ($i = 0; $i -lt 30 -and -not $url; $i++) {
    Start-Sleep -Seconds 2
    $m = Select-String -Path $tunnelLog -Pattern 'https://[a-z0-9-]+\.trycloudflare\.com' -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($m) { $url = $m.Matches[0].Value }
}
if (-not $url) { throw "Tunnel URL not found after 60 s. See $tunnelLog" }
Set-Content (Join-Path $data 'tunnel_url.txt') $url -Encoding utf8
Write-Output "API pid $($api.Id) on http://127.0.0.1:8000 (log: data\uvicorn.log)"
Write-Output "Tunnel pid $($tun.Id): $url"
Write-Output "Next: powershell -ExecutionPolicy Bypass -File scripts\phase8\Set-ServiceEndpoint.ps1 -BaseUrl $url"
