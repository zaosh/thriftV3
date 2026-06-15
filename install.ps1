#Requires -Version 5
# install.ps1 - first-time setup for qstar on Windows. Run via install.bat (double-click).
# Builds the app, generates secrets, sets up the database, seeds the login accounts,
# creates a desktop shortcut, and opens the app. Run once.
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
Set-Location $root

function Info($m){ Write-Host ">  $m" -ForegroundColor Cyan }
function Ok($m){   Write-Host "OK $m" -ForegroundColor Green }
function Warn($m){ Write-Host "!  $m" -ForegroundColor Yellow }
function Die($m){  Write-Host "x  $m" -ForegroundColor Red; Read-Host "Press Enter to close"; exit 1 }

function New-Hex([int]$nbytes){
  $b = New-Object 'System.Byte[]' ($nbytes)
  [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b)
  -join ($b | ForEach-Object { $_.ToString('x2') })
}
function Get-EnvVal($lines, [string]$key){
  $line = $lines | Where-Object { $_ -match "^$key=" } | Select-Object -First 1
  if($line){ return ($line -replace "^$key=", '').Trim() }
  return ''
}

Write-Host ""
Write-Host "========================================"
Write-Host "        qstar - first-time setup"
Write-Host "========================================"
Write-Host ""

# 1. Docker -------------------------------------------------------------------
Info "Checking Docker Desktop..."
try { docker version *> $null } catch { Die "Docker is not installed. Install Docker Desktop from https://www.docker.com/products/docker-desktop/, start it (whale icon in the tray), then re-run." }
if($LASTEXITCODE -ne 0){ Die "Docker is not running. Start Docker Desktop (whale icon in the tray), wait until it says 'running', then re-run." }
docker compose version *> $null
if($LASTEXITCODE -ne 0){ Die "Docker Compose v2 not found. Update Docker Desktop to a current version." }
Ok "Docker is running"

# 2. .env ---------------------------------------------------------------------
$envPath = Join-Path $root ".env"
$openai = ""
if(-not (Test-Path $envPath)){
  Info "Creating .env with freshly generated secrets..."
  $secret = New-Hex 32
  $pgpw   = New-Hex 18
  $rdpw   = New-Hex 18

  Write-Host ""
  $openai  = Read-Host "Optional - paste an OpenAI API key to enable CV auto-fill (or press Enter to skip)"
  $printer = Read-Host "Optional - your label printer's IP address on the network (or press Enter to skip)"

  $content = Get-Content -Raw (Join-Path $root ".env.example")
  $content = $content -replace '(?m)^SECRET_KEY=.*$',       "SECRET_KEY=$secret"
  $content = $content -replace '(?m)^POSTGRES_PASSWORD=.*$', "POSTGRES_PASSWORD=$pgpw"
  $content = $content -replace '(?m)^REDIS_PASSWORD=.*$',    "REDIS_PASSWORD=$rdpw"
  $content = $content -replace '(?m)^DATABASE_URL=.*$',      "DATABASE_URL=postgresql+asyncpg://thrift_user:$pgpw@postgres:5432/thrift_store"
  $content = $content -replace '(?m)^REDIS_URL=.*$',         "REDIS_URL=redis://:$rdpw@redis:6379/0"
  if($openai){  $content = $content -replace '(?m)^OPENAI_API_KEY=.*$', ("OPENAI_API_KEY=" + $openai.Trim()) }
  if($printer){ $content = $content -replace '(?m)^PRINTER_HOST=.*$',   ("PRINTER_HOST=" + $printer.Trim()) }

  # Write UTF-8 (no BOM) with LF so Docker/Python read clean values (no stray CR).
  $content = $content -replace "`r`n", "`n"
  [IO.File]::WriteAllText($envPath, $content, (New-Object Text.UTF8Encoding($false)))
  Ok ".env created with generated secrets"
} else {
  Ok ".env already exists - leaving it untouched"
}

$envLines = Get-Content $envPath
$pgUser   = Get-EnvVal $envLines 'POSTGRES_USER'; if(-not $pgUser){ $pgUser = 'thrift_user' }
$pgDb     = Get-EnvVal $envLines 'POSTGRES_DB';   if(-not $pgDb){ $pgDb = 'thrift_store' }
$httpPort = Get-EnvVal $envLines 'HTTP_PORT';     if(-not $httpPort){ $httpPort = '80' }

# 3. Image storage ------------------------------------------------------------
New-Item -ItemType Directory -Force -Path (Join-Path $root "data\images\temp") | Out-Null
Ok "Image storage ready"

# 4. Build --------------------------------------------------------------------
Info "Building Docker images (first run downloads dependencies - can take ~10 min)..."
docker compose build
if($LASTEXITCODE -ne 0){ Die "Image build failed. See the output above." }
Ok "Images built"

# 5. Start datastores ---------------------------------------------------------
Info "Starting PostgreSQL and Redis..."
docker compose up -d postgres redis
if($LASTEXITCODE -ne 0){ Die "Failed to start PostgreSQL/Redis." }

Info "Waiting for PostgreSQL..."
$ready = $false
for($i=0; $i -lt 60; $i++){
  docker compose exec -T postgres pg_isready -U $pgUser *> $null
  if($LASTEXITCODE -eq 0){ $ready = $true; break }
  Start-Sleep -Seconds 1
}
if(-not $ready){ Die "PostgreSQL did not become ready. Check: docker compose logs postgres" }
Start-Sleep -Seconds 2
Ok "PostgreSQL ready"

# 6. Migrations ---------------------------------------------------------------
Info "Running database migrations..."
docker compose run --rm --no-deps backend sh -c "alembic -c migrations/alembic.ini upgrade head"
if($LASTEXITCODE -ne 0){ Die "Migrations failed. Check: docker compose logs backend" }
Ok "Migrations applied"

# 7. Seed login accounts (clean start - no demo data) -------------------------
Info "Seeding first login (clean start, no demo data)..."
$scriptsHost = Join-Path $root "scripts"
docker compose run --rm --no-deps -v "${scriptsHost}:/scripts" backend python /scripts/seed_db.py
if($LASTEXITCODE -ne 0){ Die "Seeding failed. Check: docker compose logs" }

$userCount = (docker compose exec -T postgres psql -U $pgUser -d $pgDb -tAc "SELECT COUNT(*) FROM users" | Out-String).Trim()
if($userCount -notmatch '^\d+$' -or [int]$userCount -lt 1){ Die "Seeding did not create any users - login would be impossible. Check: docker compose logs" }
Ok "Database seeded ($userCount users present)"

# 8. Start everything ---------------------------------------------------------
Info "Starting all services..."
docker compose up -d
if($LASTEXITCODE -ne 0){ Die "Failed to start services." }

# 9. Wait for app -------------------------------------------------------------
Info "Waiting for the app (degraded health is OK - CV/printer are optional)..."
$up = $false
for($i=0; $i -lt 90; $i++){
  try {
    $r = Invoke-WebRequest -UseBasicParsing -Uri "http://localhost:$httpPort/api/health" -TimeoutSec 5
    if($r.StatusCode -eq 200){ $up = $true; break }
  } catch {}
  Start-Sleep -Seconds 2
}
if($up){ Ok "App is up" } else { Warn "App not ready yet - check: docker compose logs backend" }

# 10. Desktop shortcut --------------------------------------------------------
try {
  $desktop = [Environment]::GetFolderPath('Desktop')
  $ws  = New-Object -ComObject WScript.Shell
  $lnk = $ws.CreateShortcut((Join-Path $desktop "qstar.lnk"))
  $lnk.TargetPath       = (Join-Path $root "run.bat")
  $lnk.WorkingDirectory = $root
  $lnk.Description      = "Start qstar"
  $lnk.Save()
  Ok "Desktop shortcut 'qstar' created"
} catch { Warn "Could not create desktop shortcut (non-fatal)" }

# Done ------------------------------------------------------------------------
$cvState = if($openai){ "ON" } else { "off (color-only; add OPENAI_API_KEY to .env to enable auto-classify)" }
Write-Host ""
Write-Host "============================================" -ForegroundColor Green
Write-Host "             qstar is ready!" -ForegroundColor Green
Write-Host "============================================" -ForegroundColor Green
Write-Host ""
Write-Host "  App:      http://localhost:$httpPort"
Write-Host "  API docs: http://localhost:$httpPort/api/docs"
Write-Host ""
Write-Host "  Login:"
Write-Host "    admin  / admin1234   (admin - full access)"
Write-Host "    staff1 / staff1234   (staff - intake + checkout)"
Write-Host "    Change these before real use (see README)."
Write-Host ""
Write-Host "  CV auto-fill: $cvState"
Write-Host ""
Write-Host "  Daily use: double-click the 'qstar' desktop shortcut (or run run.bat)."
Write-Host "  To survive reboots: Docker Desktop > Settings > General >"
Write-Host "    'Start Docker Desktop when you sign in' (on by default)."
Write-Host ""

Start-Process "http://localhost:$httpPort"
