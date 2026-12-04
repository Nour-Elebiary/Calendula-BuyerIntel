# scripts/make_shortcut.ps1 - create the ONE ICON (the Desktop shortcut).
# Run once; the shortcut opens scripts\start_all.ps1 (the idempotent
# launcher - a second run changes nothing that is already running).

$ws = New-Object -ComObject WScript.Shell
$desktop = [Environment]::GetFolderPath("Desktop")
$lnk = $ws.CreateShortcut((Join-Path $desktop "Calendula BuyerIntel.lnk"))
$lnk.TargetPath = "powershell.exe"
$lnk.Arguments = "-NoProfile -ExecutionPolicy Bypass -File `"$PSScriptRoot\start_all.ps1`""
$lnk.WorkingDirectory = $PSScriptRoot
$lnk.WindowStyle = 1
$lnk.IconLocation = "%SystemRoot%\System32\SHELL32.dll,44"
$lnk.Description = "Calendula Buyer Intel - start everything (scheduler, worker, UI)"
$lnk.Save()
Write-Output "Shortcut created: Desktop\Calendula BuyerIntel.lnk"
