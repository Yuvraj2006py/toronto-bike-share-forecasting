# Pull GBFS poller data from the Azure VM into data/live/ on this machine.
#
# Usage (from the repo root):
#   powershell -ExecutionPolicy Bypass -File live_poller\pull_live_data.ps1
#   powershell -ExecutionPolicy Bypass -File live_poller\pull_live_data.ps1 -All   # re-download everything
#
# Incremental: re-downloads the latest local day (it may be partial) and every day after it.

#
# The server address (user@host) is read from live_poller\poller_host.txt (gitignored),
# or pass -HostName azureuser@<ip>.

param(
    [string]$HostName = "",
    [string]$Key = "$env:USERPROFILE\.ssh\bike_poller",
    [switch]$All
)

$ErrorActionPreference = "Stop"
if (-not $HostName) {
    $hostFile = Join-Path $PSScriptRoot "poller_host.txt"
    if (-not (Test-Path $hostFile)) { throw "Create $hostFile containing user@host, or pass -HostName" }
    $HostName = (Get-Content $hostFile -TotalCount 1).Trim()
}
$repo = Split-Path -Parent $PSScriptRoot
$dest = Join-Path $repo "data"
$remote = "/var/lib/bike-share-gbfs"
New-Item -ItemType Directory -Force (Join-Path $dest "live") | Out-Null

$since = "0000-00-00"
$statusDir = Join-Path $dest "live\station_status"
if (-not $All -and (Test-Path $statusDir)) {
    $latest = Get-ChildItem $statusDir -Directory -Filter "date=*" | Sort-Object Name | Select-Object -Last 1
    if ($latest) { $since = $latest.Name.Substring(5) }
}
Write-Host "Pulling days >= $since from $HostName ..."

# Select date partitions >= $since on the server and stream them back as one tar.
# No double quotes inside $cmd: it is passed through cmd.exe (PowerShell 5.1 pipes would corrupt binary output).
# The data dir is owned by the poller user, so find/tar run under sudo with paths relative to $remote.
# Raw (live/station_*/date=*) and clean (live/clean/station_status/date=*) partitions, plus status files.
# Also the live forecast job's output (live/forecast/history/date=*, latest.*, derived/); missing paths are skipped.
$cmd = "sudo find $remote -mindepth 3 -maxdepth 4 -type d -path '*/date=*' -printf '%P\n' " +
       "| awk -F= -v s=$since '`$2 >= s' | sudo tar -C $remote --ignore-failed-read -czf - -T - " +
       "live/poller_state.json live/daily_state.json live/heartbeat_last.json " +
       "live/derived live/forecast/latest.parquet live/forecast/latest.json"
$tmp = Join-Path $env:TEMP "bike_live_pull.tgz"
cmd /c "ssh -i `"$Key`" -o BatchMode=yes $HostName `"$cmd`" > `"$tmp`""
if ($LASTEXITCODE -ne 0) { throw "ssh/tar failed (exit $LASTEXITCODE)" }

tar -xzf $tmp -C $dest
Remove-Item $tmp
$n = (Get-ChildItem (Join-Path $dest "live") -Recurse -Filter *.parquet | Measure-Object).Count
Write-Host "Done. data\live now has $n parquet files."
