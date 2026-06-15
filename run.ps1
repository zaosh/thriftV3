#Requires -Version 5
# run.ps1 - start qstar for daily use (Windows). Run via run.bat / the desktop shortcut.
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
Set-Location $root

if(-not (Test-Path (Join-Path $root ".env"))){
  Write-Host "No .env found - run install.bat first." -ForegroundColor Red
  Read-Host "Press Enter to close"; exit 1
}

$httpPort = '80'
$line = Get-Content (Join-Path $root ".env") | Where-Object { $_ -match '^HTTP_PORT=' } | Select-Object -First 1
if($line){ $httpPort = ($line -replace '^HTTP_PORT=','').Trim() }
if(-not $httpPort){ $httpPort = '80' }

Write-Host "Starting qstar..." -ForegroundColor Green
docker compose up -d
if($LASTEXITCODE -ne 0){
  Write-Host ("Failed to start. If the error mentions port {0} is in use, set a different " -f $httpPort) -ForegroundColor Red
  Write-Host "HTTP_PORT in .env (e.g. HTTP_PORT=8080) and try again. Also make sure Docker Desktop is running." -ForegroundColor Red
  Read-Host "Press Enter to close"; exit 1
}

for($i=0; $i -lt 30; $i++){
  try { $r = Invoke-WebRequest -UseBasicParsing -Uri "http://localhost:$httpPort/" -TimeoutSec 3; if($r.StatusCode -ge 200){ break } } catch {}
  Start-Sleep -Seconds 1
}

Write-Host "Running -> http://localhost:$httpPort" -ForegroundColor Cyan
Start-Process "http://localhost:$httpPort"
