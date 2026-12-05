<#
.SYNOPSIS
  The setup script (05_M10 section 17.3, task M10.A.1).

.DESCRIPTION
  Windows PowerShell 5.1 compatible, no admin. Idempotent: running it
  twice changes nothing. The steps each report ok / skipped / failed
  with a reason; every step's line is logged to data/logs/ (A3: setup
  never handles secret values - the lines carry names and outcomes
  only). A thin wrapper: all logic worth testing lives in the Python
  commands (buyerintel setup-check and the other commands it calls).

  -DryRun           list every step and change NOTHING (no log file
                    either - nothing changed is nothing logged).
  -SkipFlareSolverr leave step 5 out entirely.
  -Reset            remove ONLY what setup created (tools/flaresolverr,
                    the setup logs, the template-identical config
                    files); the logic is setup.py's reset_created.

  The steps calling commands that are not implemented yet (M10.A.2 to
  M10.A.6, M10.9.1) report skipped - not failed - so the script is
  honest about the incremental milestones.

.EXAMPLE
  .\scripts\setup.ps1 -DryRun
  .\scripts\setup.ps1 -SkipFlareSolverr
  .\scripts\setup.ps1 -Reset
#>
param(
    [switch]$Capture,
    [switch]$DryRun,
    [switch]$SkipFlareSolverr,
    [switch]$Reset
)

$ErrorActionPreference = "Continue"
$repo = Split-Path -Parent $PSScriptRoot
$results = New-Object System.Collections.Generic.List[string]
$logFile = $null

function Write-SetupLog([string]$level, [string]$text) {
    if ($script:logFile) {
        $stamp = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
        Add-Content -Path $script:logFile -Value "$stamp $level $text" -ErrorAction SilentlyContinue
    }
}

function Step([string]$name, [scriptblock]$body) {
    if ($script:DryRun) {
        Write-Host "[dry-run] would: $name"
        $script:results.Add("would: $name") | Out-Null
        return
    }
    try {
        $detail = & $body
        Write-Host ("ok      {0}" -f $name)
        $script:results.Add("ok: $name $(if ($detail) { "($detail)" })") | Out-Null
        Write-SetupLog "OK" $name
    }
    catch {
        Write-Host ("failed  {0}: {1}" -f $name, $_.Exception.Message)
        $script:results.Add("failed: $name ($($_.Exception.Message))") | Out-Null
        Write-SetupLog "FAILED" ("{0}: {1}" -f $name, $_.Exception.Message)
    }
}

function StepSkip([string]$name, [string]$reason) {
    Write-Host ("skipped {0}: {1}" -f $name, $reason)
    $script:results.Add("skipped: $name ($reason)") | Out-Null
    Write-SetupLog "SKIPPED" ("{0}: {1}" -f $name, $reason)
}

# Runs one buyerintel command; a command that does not exist yet
# (typer: "No such command") reports skipped - the incremental
# milestones (M10.A.2 to M10.A.6, M10.9.1) - not failed.
function StepCommand([string]$name, [string]$argsLine) {
    if ($script:DryRun) {
        Write-Host "[dry-run] would: $name (uv run buyerintel $argsLine)"
        $script:results.Add("would: $name") | Out-Null
        return
    }
    $out = uv run buyerintel $argsLine.Split(" ") 2>&1
    $code = $LASTEXITCODE
    $text = ($out | Out-String).Trim()
    if ($code -eq 0) {
        Write-Host ("ok      {0}" -f $name)
        $script:results.Add("ok: $name") | Out-Null
        Write-SetupLog "OK" $name
    }
    elseif ($text -match "No such command") {
        StepSkip $name "command not implemented yet (a later M10 task)"
    }
    else {
        Write-Host ("failed  {0}: exit {1}" -f $name, $code)
        $script:results.Add("failed: $name (exit $code)") | Out-Null
        Write-SetupLog "FAILED" ("{0} exit {1}: {2}" -f $name, $code, $text.Substring(0, [Math]::Min(200, $text.Length)))
    }
}

if ($DryRun) {
    Write-Host "=== setup.ps1 - DRY RUN (nothing will change) ==="
}
else {
    if (-not $Reset) {
        # the log file exists only when something can change (A.1:
        # -DryRun writes nothing - the snapshot test's premise)
        $stamp = Get-Date -Format "yyyyMMdd-HHmmss"
        $script:logFile = Join-Path $repo ("data\logs\setup-$stamp.log")
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $script:logFile) | Out-Null
    }
    if ($Reset) {
        Write-Host "=== setup.ps1 - RESET (removing only what setup created) ==="
        $py = "from buyerintel.setup import reset_created; removed = reset_created(); print('\n'.join(str(p) for p in removed) or '(nothing to remove)')"
        $out = uv run python -c $py 2>&1
        Write-Host ($out | Out-String).Trim()
        Write-Host "=== reset done; re-run setup to recreate ==="
        exit 0
    }
    Write-Host "=== setup.ps1 ==="
}

# (1) PowerShell, git, uv (install uv if absent)
Step "prerequisites: git, uv (install uv if absent)" {
    git --version | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "git not found - install git (https://git-scm.com)" }
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        Write-Host "        uv missing - installing from https://docs.astral.sh/uv/"
        powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex"
        if ($LASTEXITCODE -ne 0) { throw "the uv installer failed" }
    }
    return (uv --version 2>&1 | Out-String).Trim()
}
StepSkip "setup-check (the prerequisite report)" "printed by uv run buyerintel setup-check (run it after setup)"

# (2) uv sync - ALL extras. A bare `uv sync` prunes every optional
# dependency (17.2's line); the M10.A.1 fix carried ONLY `stealth`,
# so the 2026-12-05 setup run pruned the six extras adopted since
# (osint/holehe, captcha-local/ddddocr, stealth-camoufox,
# stealth-hcaptcha, translation/argos, pdf-lists/pdfplumber) - the
# owner's report (FlareSolverr's neighbor: every adopted capability
# silently gone after setup). --all-extras keeps the ladder complete
# whatever is adopted next (see DECISIONS M10.A.1 note (9) + M10.9.15).
Step "uv sync --all-extras" {
    uv sync --all-extras 2>&1 | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "uv sync failed (exit $LASTEXITCODE)" }
    return "dependencies installed (all extras)"
}

# (3) browsers + smoke test
Step "browser install (uv run scrapling install)" {
    uv run scrapling install 2>&1 | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "scrapling install failed (exit $LASTEXITCODE)" }
    return "browser stack ready"
}

# (4) the config files (only if missing; -Reset's counterpart)
Step "config files (access.yaml, secrets.yaml, proxies.txt, .env)" {
    $made = @()
    if (-not (Test-Path (Join-Path $repo "config\secrets.yaml"))) {
        Copy-Item (Join-Path $repo "config\secrets.example.yaml") (Join-Path $repo "config\secrets.yaml")
        $made += "secrets.yaml"
    }
    if (-not (Test-Path (Join-Path $repo "config\proxies.txt"))) {
        Set-Content -Path (Join-Path $repo "config\proxies.txt") -Value "# config/proxies.txt - one proxy per line:`n# http://user:pass@host:port country=DE kind=datacenter`n# (empty = the pool is gateway/public only)"
        $made += "proxies.txt"
    }
    if (-not (Test-Path (Join-Path $repo ".env"))) {
        Copy-Item (Join-Path $repo ".env.example") (Join-Path $repo ".env")
        $made += ".env"
    }
    if (-not (Test-Path (Join-Path $repo "config\access.yaml"))) {
        throw "config/access.yaml is missing and tracked in git - restore with git checkout"
    }
    if ($made.Count -eq 0) { return "all present" }
    return "created: $($made -join ', ')"
}

# (5) FlareSolverr
if ($SkipFlareSolverr) {
    StepSkip "FlareSolverr (download, extract, start, health check)" "-SkipFlareSolverr"
}
else {
    Step "FlareSolverr (install, start, health check)" {
        $exe = Join-Path $repo "tools\flaresolverr\flaresolverr.exe"
        if (-not (Test-Path $exe)) {
            # the ONE downloader: the Python command owns the download,
            # the nested-root flatten (the real release zip wraps
            # everything in a root folder - the duplicated PowerShell
            # logic here missed it and re-downloaded ~378 MB every run,
            # the owner's report 2026-12-05) and the version record
            Write-Host "        downloading flaresolverr_windows_x64.zip (~378 MB, once)..."
            uv run buyerintel flaresolverr-install
        }
        if (-not (Test-Path $exe)) {
            throw "flaresolverr-install did not leave tools\flaresolverr\flaresolverr.exe"
        }
        Start-Process -FilePath $exe -WorkingDirectory (Split-Path -Parent $exe)
        $ready = $false
        foreach ($i in 1..30) {
            Start-Sleep -Seconds 2
            try {
                $data = Invoke-RestMethod -Uri "http://localhost:8191/" -Method Get -TimeoutSec 5
                if ("$($data.msg)" -match "ready" -or "$($data.status)" -eq "ok") { $ready = $true; break }
            } catch { }
        }
        if (-not $ready) { throw "FlareSolverr did not answer ready within 60 s (needs a Chrome it can find)" }
        return "installed, started, healthy"
    }
}

# (6) db-upgrade
StepCommand "buyerintel db-upgrade" "db-upgrade"

# (7) setup-keys (M10.A.2)
StepCommand "buyerintel setup-keys" "setup-keys"

# (8) the proxies (M10.A.4 / A.3)
StepCommand "buyerintel proxy-sync-webshare" "proxy-sync-webshare"
StepCommand "buyerintel proxy-refresh" "proxy-refresh"

# (9) the scheduled tasks (M10.A.6)
if (-not $DryRun) {
    $taskScript = Join-Path $PSScriptRoot "register_tasks.ps1"
    if (Test-Path $taskScript) {
        Step "scheduled tasks (scripts/register_tasks.ps1)" { & $taskScript; return "registered" }
    }
    else {
        StepSkip "scheduled tasks" "scripts/register_tasks.ps1 not implemented yet (M10.A.6)"
    }
}
else {
    Write-Host "[dry-run] would: scheduled tasks (scripts/register_tasks.ps1)"
    $script:results.Add("would: scheduled tasks") | Out-Null
}

# (10) capture-all (only with -Capture; M10.A.5)
if ($Capture) {
    StepCommand "buyerintel capture-all" "capture-all"
}
else {
    StepSkip "capture-all" "pass -Capture to run the live captures (M10.A.5)"
}

# (11) access-selftest (M10.9.1)
StepCommand "buyerintel access-selftest --engines" "access-selftest --engines"

# (12) SETUP_REPORT.md + toast (M10.A.10 / A.8)
Step {
    $null = & uv run buyerintel setup-report
    "docs/SETUP_REPORT.md"
}
Step {
    powershell -NoProfile -ExecutionPolicy Bypass `
        -File "$PSScriptRoot\notify.ps1" `
        -Message "Setup finished - see docs/SETUP_REPORT.md" | Out-Null
    "the toast (the script's own 3/day limit)"
}

# the plain-language summary (17's principle)
Write-Host ""
Write-Host "=== setup summary ==="
foreach ($line in $results) { Write-Host "  $line" }
Write-Host ""
Write-Host "Run 'uv run buyerintel setup-check' to see each prerequisite and its state."
if ($script:logFile) { Write-Host "Log: $script:logFile" }
