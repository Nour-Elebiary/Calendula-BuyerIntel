# scripts/unregister_tasks.ps1 - M10.A.6: remove ONLY the BuyerIntel-*
# scheduled tasks (never anything else).

$ErrorActionPreference = "Stop"
$mine = Get-ScheduledTask -TaskName "BuyerIntel-*" -ErrorAction SilentlyContinue
if (-not $mine) {
    Write-Output "no BuyerIntel-* tasks registered - nothing to do"
    return
}
foreach ($t in $mine) {
    Unregister-ScheduledTask -TaskName $t.TaskName -Confirm:$false
    Write-Output "unregistered: $($t.TaskName)"
}
