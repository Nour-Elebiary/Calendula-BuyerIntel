# scripts/start_ui.ps1 - the GUARDED UI start (the desktop shortcut's
# command): a UI already listening on 127.0.0.1:8501 is left alone (a
# second instance would fail to bind) - the browser just opens.
# Otherwise: uv run buyerintel serve starts MINIMIZED (close its
# console to stop the tool), the port is polled, then the browser
# opens at the local URL.
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$port = 8501
$url = "http://127.0.0.1:$port"

function Test-UiPort {
    try {
        $c = New-Object Net.Sockets.TcpClient
        $c.Connect('127.0.0.1', $port)
        $c.Close()
        return $true
    } catch {
        return $false
    }
}

if (-not (Test-UiPort)) {
    $uv = (Get-Command uv -ErrorAction SilentlyContinue).Source
    if (-not $uv) { throw "uv not found - https://docs.astral.sh/uv/" }
    Start-Process -FilePath $uv -ArgumentList @('run', 'buyerintel', 'serve') `
        -WorkingDirectory $repo -WindowStyle Minimized
    $ok = $false
    foreach ($i in 1..40) {
        Start-Sleep -Milliseconds 750
        if (Test-UiPort) { $ok = $true; break }
    }
    if (-not $ok) { throw "the UI did not come up on $url within 30 s" }
}

Start-Process $url
