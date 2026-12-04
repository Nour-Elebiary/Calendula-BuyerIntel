# scripts/start_all.ps1 - ONE ICON: everything starts, honestly.
#
# The M10.A.1 principle applies: this script is a THIN ORCHESTRATOR -
# every testable decision lives in the Python commands it calls.
# Idempotent: a second run changes nothing that is already running
# (the twice-run acceptance, the same shape setup.ps1 was held to).
# It NEVER prints a secret value (A3) - it only checks that keys EXIST.
#
# What it does, in order:
#   1. the prerequisite checks (uv, venv, secrets, the browser binaries)
#      - anything missing is REPORTED with the one command that fixes it,
#        never silently skipped;
#   2. SearXNG: the container started (docker run only on first ever use);
#   3. FlareSolverr: NOT started here - the worker's watchdog
#      (M10.A.3) starts and restarts it itself;
#   4. the scheduler + the worker started HIDDEN (logs under
#      data\logs\), skipped when already running;
#   5. the Streamlit UI in a visible window (skipped when the port is
#      already serving) + the browser opened on it.
#
# Tor (the fallback exit) is the user's own Tor Browser/service on
# 9050 - if it is not listening the pool degrades to Webshare/proxies
# and the script SAYS so. First-time-only steps (setup-keys, camoufox
# fetch, playwright install chromium) are the user's one-time run; the
# checks name them exactly.

param([switch]$CheckOnly)

$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$logDir = Join-Path $root "data\logs"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null

$problems = @()
$notes = @()

# ---------------------------------------------------------- the checks
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    $problems += "uv is not installed - https://docs.astral.sh/uv/getting-started/installation/"
}
if (-not (Test-Path (Join-Path $root ".venv"))) {
    $problems += "no .venv - run: powershell -File scripts\setup.ps1  (one time)"
}
$secrets = Join-Path $root "config\secrets.yaml"
if (-not (Test-Path $secrets)) {
    $problems += "config\secrets.yaml missing - run scripts\setup.ps1, then: uv run buyerintel setup-keys  (one time)"
} elseif ((Get-Content $secrets -Raw) -notmatch "gemini_api_key\s*:\s*\S") {
    $problems += "gemini_api_key is not set in config\secrets.yaml (the LLM-vision + hCaptcha solver key) - add the line once"
}
if (-not (Get-ChildItem "$env:LOCALAPPDATA\ms-playwright\chromium*" -ErrorAction SilentlyContinue)) {
    $problems += "playwright chromium missing - run: uv run playwright install chromium  (one time)"
}
$torUp = $false
try {
    $torUp = (New-Object Net.Sockets.TcpClient("127.0.0.1", 9050)).Connected
    $torUp | Out-Null
} catch { $torUp = $false }
if (-not $torUp) {
    $notes += "Tor is not listening on 9050 - the pool runs without the fallback exit (start Tor Browser or the tor service if you want it)"
}

# SearXNG: the container running (start; run -d only on first ever
# use). CheckOnly INSPECTS ONLY - nothing is started in that mode,
# but the state is still REPORTED.
if (Get-Command docker -ErrorAction SilentlyContinue) {
    $running = $null
    try { $running = docker inspect -f "{{.State.Running}}" searxng 2>$null } catch {}
    if ($running -ne "true") {
        if ($CheckOnly) {
            $problems += "the searxng container is not running - it will be started on a real launch"
        } else {
            docker start searxng 2>$null | Out-Null
            $running = $null
            try { $running = docker inspect -f "{{.State.Running}}" searxng 2>$null } catch {}
            if ($running -ne "true") {
                docker run -d --name searxng -p 8888:8080 searxng/searxng 2>$null | Out-Null
                $running = $null
                try { $running = docker inspect -f "{{.State.Running}}" searxng 2>$null } catch {}
            }
            if ($running -ne "true") {
                $problems += "the searxng container could not start - is Docker Desktop running?"
            }
        }
    }
} else {
    $problems += "docker not found - install Docker Desktop (the SearXNG search rung needs it)"
}

# camoufox binary: an honest existence check (the fetch's own dir)
$camoufox = Get-ChildItem "$env:LOCALAPPDATA\camoufox" -ErrorAction SilentlyContinue
if (-not $camoufox) {
    $problems += "camoufox binary missing - run: uv run python -m camoufox fetch  (one time)"
}

if ($CheckOnly) {
    Write-Output "=== CHECK-ONLY MODE: nothing was started ==="
    foreach ($p in $problems) { Write-Output "MISSING  $p" }
    foreach ($n in $notes) { Write-Output "NOTE     $n" }
    if (-not $problems -and -not $notes) { Write-Output "ALL CLEAR" }
    return
}

if ($problems) {
    Write-Output "The one-time setup is not complete yet:"
    foreach ($p in $problems) { Write-Output "  MISSING  $p" }
    foreach ($n in $notes) { Write-Output "  NOTE     $n" }
    Write-Output ""
    Write-Output "Fix the MISSING lines (each is one command, run once), then open this icon again."
    Read-Host "Press Enter to close"
    return
}

# --------------------------------------- the processes (idempotent)
function Test-Running([string]$needle) {
    # a command-line match, never a secret-bearing env read
    return [bool](Get-CimInstance Win32_Process -Filter "Name like 'uv%' or Name like 'python%'" |
        Where-Object { $_.CommandLine -like "*$needle*" })
}

if (Test-Running "buyerintel scheduler") {
    Write-Output "scheduler: already running"
} else {
    Start-Process -WindowStyle Hidden -FilePath "uv" `
        -ArgumentList "run", "buyerintel", "scheduler" `
        -RedirectStandardOutput (Join-Path $logDir "scheduler.out.log") `
        -RedirectStandardError (Join-Path $logDir "scheduler.err.log")
    Write-Output "scheduler: started (logs in data\logs)"
}

if (Test-Running "buyerintel work") {
    Write-Output "worker: already running"
} else {
    Start-Process -WindowStyle Hidden -FilePath "uv" `
        -ArgumentList "run", "buyerintel", "work" `
        -RedirectStandardOutput (Join-Path $logDir "worker.out.log") `
        -RedirectStandardError (Join-Path $logDir "worker.err.log")
    Write-Output "worker: started (the watchdog starts FlareSolverr itself)"
}

foreach ($n in $notes) { Write-Output "NOTE     $n" }

# ---------------------------------------------------------- the UI
$uiPort = 8501
$uiUp = $false
try {
    $uiUp = (New-Object Net.Sockets.TcpClient("127.0.0.1", $uiPort)).Connected
    $uiUp | Out-Null
} catch { $uiUp = $false }

if ($uiUp) {
    Write-Output "ui: already serving on $uiPort"
} else {
    Start-Process -FilePath "powershell" -ArgumentList `
        "-NoExit", "-Command", "Set-Location '$root'; uv run buyerintel serve"
    # wait for Streamlit to bind, then open the browser once
    for ($i = 0; $i -lt 30 -and -not $uiUp; $i++) {
        Start-Sleep -Seconds 1
        try {
            $uiUp = (New-Object Net.Sockets.TcpClient("127.0.0.1", $uiPort)).Connected
            $uiUp | Out-Null
        } catch { $uiUp = $false }
    }
}
if ($uiUp) {
    Start-Process "http://localhost:$uiPort"
    Write-Output "ui: opened http://localhost:$uiPort"
} else {
    Write-Output "ui: the window is starting - open http://localhost:$uiPort when it is up"
}
Write-Output "Calendula is running. The scheduler + the worker stay in the background;"
Write-Output "close them from the Task Manager (uv.exe) or reboot - they are idempotent on restart."
