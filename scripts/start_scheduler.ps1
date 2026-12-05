# scripts/start_scheduler.ps1 - the GUARDED scheduler start (the
# at-logon task's command): a scheduler process already running
# (matched by its command line) is left alone - a second instance
# would double-fire the cron jobs. Otherwise: uv run buyerintel
# scheduler (serve_forever - the process stays alive until logoff).
$sched = Get-CimInstance Win32_Process -Filter "Name like 'python%'" |
    Where-Object { $_.CommandLine -match 'buyerintel scheduler' }
if ($sched) { exit 0 }

$uv = (Get-Command uv -ErrorAction SilentlyContinue).Source
if (-not $uv) { throw "uv not found - https://docs.astral.sh/uv/" }

& $uv run buyerintel scheduler
