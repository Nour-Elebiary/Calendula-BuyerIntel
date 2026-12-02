<#
.SYNOPSIS
  Start the FlareSolverr service (05_M10 section 5 + task M10.5.4).

.DESCRIPTION
  -Mode exe (the default; the spec's preference on Windows 10):
      runs flaresolverr.exe from the extracted release folder
      (-Path). The exe needs a Chrome or Chromium it can find (the
      spec: "verify in its README").
  -Mode docker:
      `docker run -d --name=flaresolverr -p 127.0.0.1:8191:8191
      -e LOG_LEVEL=info --restart unless-stopped
      ghcr.io/flaresolverr/flaresolverr:latest` - the README's
      Windows command verbatim; it binds 127.0.0.1 ONLY (the
      README's warning: do not expose FlareSolverr to the internet).

  Either way the service answers on http://localhost:8191 (config/
  access.yaml's flaresolverr.url); verify with
  `uv run buyerintel flaresolverr-check`.

.EXAMPLE
  .\scripts\start_flaresolverr.ps1 -Mode exe -Path C:\tools\FlareSolverr
.EXAMPLE
  .\scripts\start_flaresolverr.ps1 -Mode docker
#>
param(
    [ValidateSet("exe", "docker")]
    [string]$Mode = "exe",
    [string]$Path = ""
)

$ErrorActionPreference = "Stop"

if ($Mode -eq "docker") {
    docker rm -f flaresolverr 2>$null | Out-Null
    docker run -d --name=flaresolverr -p 127.0.0.1:8191:8191 `
        -e LOG_LEVEL=info --restart unless-stopped `
        ghcr.io/flaresolverr/flaresolverr:latest
    if ($LASTEXITCODE -ne 0) {
        Write-Error "docker run failed (is Docker Desktop running?)"
        exit 1
    }
}
else {
    if (-not $Path) {
        Write-Error "-Path is required with -Mode exe (the extracted release folder)"
        exit 1
    }
    $exe = Join-Path $Path "flaresolverr.exe"
    if (-not (Test-Path $exe)) {
        Write-Error "flaresolverr.exe not found at $exe - download the Windows x64 zip from https://github.com/FlareSolverr/FlareSolverr/releases and extract it"
        exit 1
    }
    Start-Process -FilePath $exe -WorkingDirectory $Path
}

# wait for the health endpoint (GET / says ready), then report
$ready = $false
foreach ($i in 1..30) {
    Start-Sleep -Seconds 2
    try {
        $data = Invoke-RestMethod -Uri "http://localhost:8191/" -Method Get -TimeoutSec 5
        if ("$($data.msg)" -match "ready" -or "$($data.status)" -eq "ok") {
            Write-Host ("flaresolverr ready - version={0} userAgent={1}" -f $data.version, $data.userAgent)
            $ready = $true
            break
        }
    }
    catch { }
}
if (-not $ready) {
    Write-Warning "flaresolverr did not answer ready within 60 s - check its own console window / log"
    exit 1
}
