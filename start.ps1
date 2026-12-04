<#
  ChronoGraph launcher (Windows PowerShell 5.1+).

    .\start.ps1              # mode from .env (CHRONO_MODE); live mode also starts Neo4j in Docker
    .\start.ps1 -Offline     # offline demo: no Docker, no Neo4j, no API key
    .\start.ps1 -LiveDemo    # live mode, then runs the 4-paragraph live demo script once the API is up

  Opens two windows (backend :8000, frontend :5173) and the browser.
  If PowerShell refuses to run scripts:  powershell -ExecutionPolicy Bypass -File .\start.ps1
#>
param([switch]$Offline, [switch]$LiveDemo)
$ErrorActionPreference = "Stop"
$Root = $PSScriptRoot

function Find-Tool([string]$name, [string[]]$fallbacks) {
    $c = Get-Command $name -ErrorAction SilentlyContinue
    if ($c) { return $c.Source }
    foreach ($f in $fallbacks) { if (Test-Path $f) { return $f } }
    throw "$name not found. Install it (see README section 1) or add it to PATH."
}

$uv = Find-Tool "uv" @("$env:USERPROFILE\.local\bin\uv.exe", "$env:USERPROFILE\.cargo\bin\uv.exe", "D:\pinokio\bin\miniforge\Library\bin\uv.exe")
$npm = Find-Tool "npm.cmd" @("$env:ProgramFiles\nodejs\npm.cmd", "D:\pinokio\bin\miniforge\npm.cmd")
$nodeDir = Split-Path $npm   # npm needs node.exe on PATH in the frontend window

# ---- mode -------------------------------------------------------------------------------------
$mode = "offline"
if (-not $Offline -and (Test-Path "$Root\.env")) {
    $line = Select-String -Path "$Root\.env" -Pattern '^\s*CHRONO_MODE\s*=\s*(\w+)' | Select-Object -First 1
    if ($line) { $mode = $line.Matches[0].Groups[1].Value }
}
if ($LiveDemo) { $mode = "live" }
Write-Host "ChronoGraph: $mode mode" -ForegroundColor Cyan

# ---- backend dependencies (first run) ---------------------------------------------------------
Push-Location "$Root\backend"
try {
    if (-not (Test-Path ".venv\Scripts\python.exe")) {
        # A plain venv avoids uv's launcher, which Windows Application Control blocks on some machines.
        $made = $false
        if (Get-Command py -ErrorAction SilentlyContinue) { & py -3.11 -m venv .venv 2>$null; $made = ($LASTEXITCODE -eq 0) }
        if (-not $made) { & $uv python install 3.11; & $uv venv --python 3.11 .venv }
    }
    if ($mode -eq "live") { & $uv sync --extra live } else { & $uv sync --inexact }   # --inexact keeps live packages if installed
    if ($LASTEXITCODE -ne 0) { throw "uv sync failed" }
} finally { Pop-Location }

# ---- Neo4j (live only) ------------------------------------------------------------------------
if ($mode -eq "live") {
    $dockerExe = $null
    try { $dockerExe = Find-Tool "docker" @("$env:LOCALAPPDATA\Programs\DockerDesktop\resources\bin\docker.exe",
                                            "$env:ProgramFiles\Docker\Docker\resources\bin\docker.exe") } catch { }
    if (-not $dockerExe) { throw "Live mode needs Docker Desktop (README section 3). Or run: .\start.ps1 -Offline" }
    $env:Path = (Split-Path $dockerExe) + ";" + $env:Path   # compose plugin and credential helpers live next to it
    & docker version --format '{{.Server.Version}}' *> $null
    if ($LASTEXITCODE -ne 0) {
        throw "Docker engine is not running. Start Docker Desktop and wait until it says 'Engine running'. (It needs WSL 2: 'wsl --install' as administrator, then reboot.)"
    }
    Push-Location $Root
    try { & docker compose up -d neo4j; if ($LASTEXITCODE -ne 0) { throw "docker compose failed" } } finally { Pop-Location }
    Write-Host "Waiting for Neo4j (first start downloads the image, can take a few minutes)..."
    $ok = $false
    for ($i = 0; $i -lt 90; $i++) {
        try { Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 http://localhost:7474 | Out-Null; $ok = $true; break } catch { Start-Sleep 2 }
    }
    if (-not $ok) { throw "Neo4j did not come up on http://localhost:7474 - check: docker compose logs neo4j" }
    Start-Sleep 3   # bolt opens a moment after the browser port
    Write-Host "Neo4j is up (browser: http://localhost:7474)" -ForegroundColor Green
}

# ---- backend + frontend windows ---------------------------------------------------------------
$envLine = "`$env:CHRONO_MODE='$mode'; `$env:PYTHONUTF8='1'"
Start-Process powershell -ArgumentList "-NoExit", "-Command",
    "$envLine; Set-Location '$Root\backend'; & '$uv' run python -m uvicorn app.main:app --port 8000"
Start-Process powershell -ArgumentList "-NoExit", "-Command",
    "`$env:Path='$nodeDir;'+`$env:Path; Set-Location '$Root\frontend'; if (-not (Test-Path node_modules)) { & '$npm' install }; & '$npm' run dev"

Write-Host "Waiting for the API on http://localhost:8000 ..."
$health = $null
for ($i = 0; $i -lt 120; $i++) {
    try { $health = Invoke-RestMethod -TimeoutSec 3 http://localhost:8000/api/health; break } catch { Start-Sleep 2 }
}
if (-not $health) { throw "Backend did not start - look at the backend window." }
Write-Host ("API up: mode={0} neo4j={1} llm={2}" -f $health.mode, $health.neo4j, $health.llm) -ForegroundColor Green
if ($health.live_problem) { Write-Host "Live mode problem: $($health.live_problem)" -ForegroundColor Yellow }

Start-Sleep 4
Start-Process "http://localhost:5173"

if ($LiveDemo -and -not $health.live_problem) {
    Push-Location "$Root\backend"
    try { & $uv run python -m app.live_demo } finally { Pop-Location }
}
