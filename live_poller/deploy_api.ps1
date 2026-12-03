# Install or update the public site on the poller VM: the API (src/api.py and what it imports),
# the replay data for Explore, the built web app, and Caddy in front with HTTPS.
#
# Usage (from the repo root):
#   powershell -ExecutionPolicy Bypass -File live_poller\deploy_api.ps1
#
# The server address (user@host) is read from live_poller\poller_host.txt and the public name
# (e.g. <label>.northcentralus.cloudapp.azure.com) from live_poller\site_host.txt; both gitignored.
# Needs ports 80 and 443 open to the VM (Let's Encrypt checks port 80 before issuing a certificate).

param(
    [string]$HostName = "",
    [string]$Site = "",
    [string]$Key = "$env:USERPROFILE\.ssh\bike_poller",
    [switch]$SkipBuild
)

$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot
if (-not $HostName) { $HostName = (Get-Content (Join-Path $PSScriptRoot "poller_host.txt") -TotalCount 1).Trim() }
if (-not $Site) { $Site = (Get-Content (Join-Path $PSScriptRoot "site_host.txt") -TotalCount 1).Trim() }

if (-not $SkipBuild) {
    npm --prefix "$repo\web" run build
    if ($LASTEXITCODE -ne 0) { throw "web build failed" }
}

$stage = Join-Path $env:TEMP "bike_api_stage"
if (Test-Path $stage) { Remove-Item -Recurse -Force $stage }
New-Item -ItemType Directory -Force "$stage\src\live", "$stage\data\app", "$stage\web", "$stage\systemd" | Out-Null
foreach ($f in "__init__.py", "api.py", "app_store.py", "app_data.py", "db.py") { Copy-Item "$repo\src\$f" "$stage\src\" }
foreach ($f in "__init__.py", "departures.py", "store.py", "ops.py", "availability.py") { Copy-Item "$repo\src\live\$f" "$stage\src\live\" }
Copy-Item "$repo\data\processed\v2026\app\*" "$stage\data\app\"
Copy-Item "$repo\web\dist\*" "$stage\web\" -Recurse
Copy-Item "$repo\requirements-api.txt" "$stage\"
Copy-Item "$repo\live_poller\systemd\bike-share-api.service" "$stage\systemd\"
(Get-Content "$repo\live_poller\Caddyfile" -Raw).Replace("SITE_ADDRESS", $Site) | Set-Content -NoNewline -Encoding ascii "$stage\Caddyfile"

$tgz = Join-Path $env:TEMP "bike_api.tgz"
tar -czf $tgz -C $stage .
scp -i $Key -o BatchMode=yes $tgz "${HostName}:/tmp/bike_api.tgz"
if ($LASTEXITCODE -ne 0) { throw "scp failed" }

$remote = @(
    "set -e",
    "if ! command -v caddy >/dev/null; then sudo apt-get update -qq && sudo apt-get install -y -qq caddy; fi",
    "sudo mkdir -p /opt/bike-share-api",
    "sudo rm -rf /opt/bike-share-api/web /opt/bike-share-api/src",
    "sudo tar -xzf /tmp/bike_api.tgz -C /opt/bike-share-api",
    "rm /tmp/bike_api.tgz",
    "cd /opt/bike-share-api",
    "if [ ! -x .venv/bin/python ]; then sudo python3 -m venv .venv; fi",
    "sudo .venv/bin/pip install -q --upgrade pip",
    "sudo .venv/bin/pip install -q -r requirements-api.txt",
    "sudo chmod -R a+rX /opt/bike-share-api",
    "sudo cp systemd/bike-share-api.service /etc/systemd/system/",
    "sudo systemctl daemon-reload",
    "sudo systemctl enable bike-share-api.service",
    "sudo systemctl restart bike-share-api.service",
    "sudo cp Caddyfile /etc/caddy/Caddyfile",
    "sudo caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile",
    "sudo systemctl enable caddy",
    "sudo systemctl reload-or-restart caddy",
    # the API loads the replay data before it answers (about 20 s on the VM): wait for it, up to 80 s
    'for i in $(seq 1 40); do curl -sf -o /dev/null http://127.0.0.1:8000/api/health && break; sleep 2; done',
    "systemctl is-active bike-share-api caddy",
    "curl -s -o /dev/null -w 'api /api/live/ops %{http_code}\n' http://127.0.0.1:8000/api/live/ops"
) -join "; "
ssh -i $Key -o BatchMode=yes $HostName $remote
if ($LASTEXITCODE -ne 0) { throw "remote install failed (exit $LASTEXITCODE)" }
Remove-Item $tgz
Remove-Item -Recurse -Force $stage
Write-Host "Done. https://$Site"
