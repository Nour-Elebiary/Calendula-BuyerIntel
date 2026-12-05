# scripts/register_tasks.ps1 - M10.A.6: the Windows Scheduled Tasks.
# No admin (Register-ScheduledTask as the current user, run only when
# logged on). The stable prefix BuyerIntel- - unregister_tasks.ps1
# removes ONLY those. Idempotent: re-registering the same name
# REPLACES the task (Register-ScheduledTask errors on an existing name
# only when the definition differs; -Force makes it a true replace).
#
# The tasks (05_M10 s17.4, task line 831):
#   BuyerIntel-FlareSolverr    at logon (hidden)   - rung 5's service
#   BuyerIntel-Worker-Logon    at logon (hidden)   - work --max-idle 600
#   BuyerIntel-Scheduler       at logon (hidden)   - the cron jobs (the
#                              schedules.yaml cadence: the nightly maps
#                              autoplan, the weekly SUNAT sweep, the
#                              market refresh, the maintenance...) -
#                              GUARDED against a second instance
#                              (start_scheduler.ps1)
#   BuyerIntel-Worker-Nightly  daily 01:00 (wake)  - work --max-idle 600
#   BuyerIntel-Backup          daily 03:30         - the keep-14 backup
#   BuyerIntel-Selftest        weekly Mon 04:00    - access-selftest --engines
# Settings: StartWhenAvailable (a missed run starts when available),
# start on battery AND plugged in, WakeToRun on the nightly ones.

param([switch]$DryRun)

$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot
$prefix = "BuyerIntel-"

$uv = (Get-Command uv -ErrorAction SilentlyContinue).Source
if (-not $uv) { throw "uv not found - https://docs.astral.sh/uv/" }

# the principal by SID (the display name with spaces - e.g. 'Nour
# Eldin Elebiary' - is an unresolvable UserId and Register-ScheduledTask
# denies it with a misleading 'Access is denied'; the SID never fails)
$sid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$principal = New-ScheduledTaskPrincipal -UserId $sid `
    -LogonType Interactive -RunLevel Limited

function New-Task([string]$name, $trigger, [string]$commandLine,
                  [switch]$Wake) {
    # every task runs through powershell (hidden): the command line is
    # the single source of truth printed by -DryRun
    $action = New-ScheduledTaskAction -Execute "powershell.exe" `
        -Argument "-NoProfile -WindowStyle Hidden -Command `"$commandLine`"" `
        -WorkingDirectory $repo
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable `
        -AllowStartIfOnBatteries
    if ($Wake) { $settings.WakeToRun = $true }
    $task = New-ScheduledTask -Action $action -Trigger $trigger `
        -Settings $settings -Principal $principal
    return @{ Name = $prefix + $name; Task = $task; CommandLine = $commandLine }
}

# the logon triggers are SCOPED to this user (an any-user logon
# trigger needs admin - the misleading 'Access is denied'; scoped
# ones don't)
$winName = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$logon = New-ScheduledTaskTrigger -AtLogOn -User $winName
$daily0100 = New-ScheduledTaskTrigger -Daily -At "01:00"
$daily0330 = New-ScheduledTaskTrigger -Daily -At "03:30"
$weekly = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday -At "04:00"

$flare = Join-Path $repo "tools\flaresolverr\flaresolverr.exe"
$flareCmd = "Start-Process '$flare' -WorkingDirectory " +
    "'$(Join-Path $repo 'tools\flaresolverr')' -WindowStyle Hidden"
$workCmd = "& '$uv' run buyerintel work --max-idle 600"
$schedCmd = "& '$(Join-Path $repo 'scripts\start_scheduler.ps1')'"
$backupCmd = "& '$uv' run buyerintel backup"
$selftestCmd = "& '$uv' run buyerintel access-selftest --engines"
$healCmd = "& '$uv' run buyerintel search-selftest --heal"

$tasks = @(
    (New-Task "FlareSolverr" $logon $flareCmd),
    (New-Task "Worker-Logon" $logon $workCmd),
    (New-Task "Scheduler" $logon $schedCmd),
    (New-Task "Worker-Nightly" $daily0100 $workCmd -Wake),
    (New-Task "Backup" $daily0330 $backupCmd -Wake),
    (New-Task "Selftest" $weekly $selftestCmd),
    (New-Task "SearchHeal" $weekly $healCmd)
)

if ($DryRun) {
    Write-Output "DRY RUN - nothing registered. The tasks would be:"
    foreach ($t in $tasks) {
        Write-Output ("  {0}: {1}" -f $t.Name, $t.CommandLine)
    }
    return
}

foreach ($t in $tasks) {
    Register-ScheduledTask -TaskName $t.Name -InputObject $t.Task -Force | Out-Null
    # the tasks were found DISABLED once on the owner's machine
    # (2026-12-05, cause not reproduced - possibly a manual toggle or
    # a policy pass); the explicit enable makes the script's state
    # deterministic regardless
    Enable-ScheduledTask -TaskName $t.Name | Out-Null
    Write-Output "registered: $($t.Name)"
}
Write-Output ""
Write-Output "Verify: Get-ScheduledTask -TaskName 'BuyerIntel-*'"
Write-Output "Remove all: powershell -File scripts\unregister_tasks.ps1"
