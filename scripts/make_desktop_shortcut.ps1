# scripts/make_desktop_shortcut.ps1 - the desktop icon for the tool
# (M10.9.28): creates 'Calendula BuyerIntel.lnk' on the user's Desktop
# pointing at start_ui.ps1 (the guarded start + the browser open) with
# the repo's ui_icon.ico. -DryRun prints and creates NOTHING.
param([switch]$DryRun)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$desktop = [Environment]::GetFolderPath('Desktop')
$lnk = Join-Path $desktop 'Calendula BuyerIntel.lnk'
$icon = Join-Path $PSScriptRoot 'ui_icon.ico'
$launcher = Join-Path $PSScriptRoot 'start_ui.ps1'

if ($DryRun) {
    Write-Output "DRY RUN: would create $lnk"
    Write-Output "DRY RUN:   target    = powershell.exe -File $launcher"
    Write-Output "DRY RUN:   icon      = $icon"
    Write-Output "DRY RUN:   workdir   = $repo"
    exit 0
}

if (-not (Test-Path $icon)) { throw "icon missing: $icon" }
if (-not (Test-Path $launcher)) { throw "launcher missing: $launcher" }

$ws = New-Object -ComObject WScript.Shell
$sc = $ws.CreateShortcut($lnk)
$sc.TargetPath = "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"
$sc.Arguments = ('-NoProfile -ExecutionPolicy Bypass -WindowStyle ' +
                 "Hidden -File `"$launcher`"")
$sc.WorkingDirectory = $repo
$sc.IconLocation = "$icon,0"
$sc.Description = 'Calendula BuyerIntel - the local UI'
$sc.Save()
Write-Output "created: $lnk"
