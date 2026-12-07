# Install or update the hourly live forecast job on the poller VM.
#
# Usage (from the repo root):
#   powershell -ExecutionPolicy Bypass -File live_poller\deploy_forecast.ps1
#   powershell -ExecutionPolicy Bypass -File live_poller\deploy_forecast.ps1 -Backfill 2026-11-30T06:00
#
# Copies src/live (+ the v2026 one-hour model) to /opt/bike-share-forecast, makes its venv the
# first time, installs the systemd service + timer (:03 past every hour) and runs it once.
# The server address (user@host) is read from live_poller\poller_host.txt (gitignored).

param(
    [string]$HostName = "",
    [string]$Key = "$env:USERPROFILE\.ssh\bike_poller",
    [string]$Backfill = ""
)

$ErrorActionPreference = "Stop"
if (-not $HostName) {
    $hostFile = Join-Path $PSScriptRoot "poller_host.txt"
    if (-not (Test-Path $hostFile)) { throw "Create $hostFile containing user@host, or pass -HostName" }
    $HostName = (Get-Content $hostFile -TotalCount 1).Trim()
}
$repo = Split-Path -Parent $PSScriptRoot
$stage = Join-Path $env:TEMP "bike_forecast_stage"
if (Test-Path $stage) { Remove-Item -Recurse -Force $stage }
New-Item -ItemType Directory -Force "$stage\src\live", "$stage\models\v2026", "$stage\systemd" | Out-Null
Copy-Item "$repo\src\__init__.py" "$stage\src\"
foreach ($f in "__init__.py", "departures.py", "forecast.py", "neighbours.py") { Copy-Item "$repo\src\live\$f" "$stage\src\live\" }
Copy-Item "$repo\models\v2026\gbm_full_poisson.joblib", "$repo\models\v2026\gbm_arrivals_poisson.joblib" "$stage\models\v2026\"
Copy-Item "$repo\live_poller\requirements-forecast.txt" "$stage\"
Copy-Item "$repo\live_poller\systemd\bike-share-forecast.*" "$stage\systemd\"

$tgz = Join-Path $env:TEMP "bike_forecast.tgz"
tar -czf $tgz -C $stage .
scp -i $Key -o BatchMode=yes $tgz "${HostName}:/tmp/bike_forecast.tgz"
if ($LASTEXITCODE -ne 0) { throw "scp failed" }

$backfillCmd = ""
if ($Backfill) {
    $backfillCmd = "sudo -u poller /opt/bike-share-forecast/.venv/bin/python -m src.live.forecast --live-dir /var/lib/bike-share-gbfs/live --model /opt/bike-share-forecast/models/v2026/gbm_full_poisson.joblib --backfill $Backfill | tail -3 && "
}
$remote = @(
    "set -e",
    "sudo mkdir -p /opt/bike-share-forecast",
    "sudo tar -xzf /tmp/bike_forecast.tgz -C /opt/bike-share-forecast",
    "rm /tmp/bike_forecast.tgz",
    "cd /opt/bike-share-forecast",
    "if [ ! -x .venv/bin/python ]; then sudo python3 -m venv .venv; fi",
    "sudo .venv/bin/pip install -q --upgrade pip",
    "sudo .venv/bin/pip install -q -r requirements-forecast.txt",
    "sudo chown -R poller:poller /opt/bike-share-forecast",
    "sudo cp systemd/bike-share-forecast.service systemd/bike-share-forecast.timer /etc/systemd/system/",
    "sudo systemctl daemon-reload",
    "sudo systemctl enable --now bike-share-forecast.timer",
    "$backfillCmd sudo systemctl start bike-share-forecast.service",
    "sudo journalctl -u bike-share-forecast.service -n 20 --no-pager",
    "systemctl list-timers --no-pager | grep bike-share-forecast"
) -join "; "
ssh -i $Key -o BatchMode=yes $HostName $remote
if ($LASTEXITCODE -ne 0) { throw "remote install failed (exit $LASTEXITCODE)" }
Remove-Item $tgz
Remove-Item -Recurse -Force $stage
Write-Host "Done. The forecast runs at :03 and :50 past every hour on $HostName."
