# scripts/notify.ps1 - the Windows balloon notification (M10.A.8).
# System.Windows.Forms only - no extra module. A HARD LIMIT of three
# notifications a day (data/notify_state.json) - the 4th+ call of the
# day exits silently.
param(
    [string]$Title = "Calendula BuyerIntel",
    [Parameter(Mandatory = $true)][string]$Message
)

$repo = Split-Path -Parent $PSScriptRoot
$statePath = Join-Path $repo "data\notify_state.json"

$today = (Get-Date).ToString("yyyy-MM-dd")
$state = @{ date = $today; count = 0 }
if (Test-Path $statePath) {
    try {
        $state = Get-Content $statePath -Raw | ConvertFrom-Json
        if ($state.date -ne $today) { $state = @{ date = $today; count = 0 } }
    } catch { $state = @{ date = $today; count = 0 } }
}
if ([int]$state.count -ge 3) { exit 0 }   # the daily limit - silent

Add-Type -AssemblyName System.Windows.Forms
$ni = New-Object System.Windows.Forms.NotifyIcon
$ni.Icon = [System.Drawing.SystemIcons]::Information
$ni.Visible = $true
$ni.BalloonTipTitle = $Title
$ni.BalloonTipText = $Message
$ni.ShowBalloonTip(10000)
Start-Sleep -Seconds 12
$ni.Dispose()

$state.count = [int]$state.count + 1
$state | ConvertTo-Json | Set-Content $statePath -Encoding utf8
