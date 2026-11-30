# Toronto Bike Share — live GBFS inventory poller

Standalone collector for **live station inventory**. It is **not** part of the demand-forecasting pipeline and does **not** touch `models/` or `reports/`.

Every week you are not running this is **lost history** — GBFS only exposes the current snapshot.

## What it does

1. Reads GBFS **v3.0 auto-discovery**  
   `https://toronto.publicbikesystem.net/customer/gbfs/v3.0/gbfs.json`  
   and resolves `station_status` / `station_information` URLs from that file (not hardcoded).
2. Polls `station_status` about every **60 seconds** (never faster than the feed `ttl` / `Cache-Control` max-age).
3. Appends each snapshot as Parquet under:

```text
data/live/station_status/date=YYYY-MM-DD/poll_YYYYMMDDTHHMMSSZ.parquet
```

4. Once a day (and optionally at startup) saves `station_information` under:

```text
data/live/station_information/date=YYYY-MM-DD/station_information_….parquet
```

5. Writes `data/live/poller_state.json` for health checks.

### Columns kept (`station_status`)

| Column | Notes |
|--------|--------|
| `poll_ts_utc` | Wall clock when we polled (UTC) |
| `feed_last_updated` | From the GBFS payload |
| `station_id` | String |
| `num_vehicles_available` | GBFS v3 name (was `num_bikes_available` in v2) |
| `num_docks_available` | |
| `is_renting` / `is_returning` / `is_installed` | Booleans |
| `status` | **Nullable** — Toronto’s v3 feed currently omits this field |
| `station_last_reported` | Per-station `last_reported` |
| `vehicle_ICONIC` / `BOOST` / `EFIT` / `ASTRO` | Counts |
| `vehicle_types_json` | Full type→count map |

On errors: logs the failure, records it in state, **exponential backoff** (60s → 120s → … capped at 15 min), and **keeps running**.

## Attribution / license

- Feed: **Bike Share Toronto** GBFS (producer: Lyft Mobility Data).
- Listed on [Mobility Database — Bike Share Toronto](https://mobilitydatabase.org/feeds/gbfs/gbfs-bike_share_toronto).
- License: **CC-BY-4.0** (per Mobility Database). Attribute the source in any public use of this data.

## Important: do not run this only on a sleeping laptop

If the host **sleeps, hibernates, or loses Wi‑Fi**, you get **gaps** in the inventory history. Use an **always-on** machine:

- small VPS, or
- Raspberry Pi / home server that stays awake,

and mount durable disk for `data/live`.

## Quick start (local)

From this `live_poller/` directory:

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt

# One-shot smoke test (status + station_information)
python -m gbfs_poller.poller --data-dir ../data/live --once --save-info-now

# Continuous poll (~60s)
python -m gbfs_poller.poller --data-dir ../data/live --interval-sec 60 --save-info-now
```

Health check:

```bash
python -m gbfs_poller.health --data-dir ../data/live
python -m gbfs_poller.health --data-dir ../data/live --json
```

Unit test (no network):

```bash
pip install pytest
pytest -q
```

## Docker (recommended on a VPS)

From `live_poller/`:

```bash
docker compose up -d --build
docker compose logs -f gbfs-poller
```

Parquet lands in the repo’s `data/live/` via the compose volume.

Health from a one-off container:

```bash
docker compose run --rm gbfs-poller --help
# or on the host:
python -m gbfs_poller.health --data-dir ../data/live --json
```

## systemd (Linux always-on host)

1. Copy this folder to `/opt/bike-share-gbfs-poller`.
2. Create user + data dir:

```bash
sudo useradd --system --home /var/lib/bike-share-gbfs --create-home poller
sudo mkdir -p /var/lib/bike-share-gbfs/live
sudo chown -R poller:poller /var/lib/bike-share-gbfs /opt/bike-share-gbfs-poller
```

3. Install venv as that user:

```bash
sudo -u poller python3 -m venv /opt/bike-share-gbfs-poller/.venv
sudo -u poller /opt/bike-share-gbfs-poller/.venv/bin/pip install -r /opt/bike-share-gbfs-poller/requirements.txt
```

4. Install unit:

```bash
sudo cp systemd/bike-share-gbfs-poller.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now bike-share-gbfs-poller
sudo systemctl status bike-share-gbfs-poller
```

## Layout

```text
live_poller/
  gbfs_poller/          # Python package
  Dockerfile
  docker-compose.yml
  systemd/…service
  requirements.txt
  README.md
data/live/              # created at runtime (gitignored)
  poller_state.json
  station_status/date=…/
  station_information/date=…/
```

## Pulling data from a remote host

`pull_live_data.ps1` (Windows) copies new date partitions from a systemd host into `data/live/` over SSH:

```powershell
# one-time: put user@host in live_poller\poller_host.txt (gitignored)
powershell -ExecutionPolicy Bypass -File live_poller\pull_live_data.ps1        # incremental
powershell -ExecutionPolicy Bypass -File live_poller\pull_live_data.ps1 -All   # everything
```

It uses the SSH key `~\.ssh\bike_poller` by default (`-Key` to override) and re-downloads the latest local day, since it may be partial.

## Daily pipeline, backups and alerts (production host)

Three systemd units run on the host (files in `systemd/`):

| Unit | When | What |
|---|---|---|
| `bike-share-gbfs-poller.service` | always | polls `station_status` every 60 s |
| `bike-share-gbfs-daily.timer` → `gbfs_poller.daily` | 00:20 UTC (catches up after downtime) | for each completed UTC day: compact → clean → back up → delete minute files |
| `bike-share-gbfs-heartbeat.timer` → `gbfs_poller.heartbeat` | every 10 min | health checks; uploads a heartbeat only if everything passes |

**Nightly job** (`gbfs_poller.daily`), per completed day:

1. `compact` — merges the day's ~1,440 minute files into `station_status/date=D/compacted.parquet`, verifying row and key counts.
2. `clean` — writes `clean/station_status/date=D/clean.parquet` and `qa.json`:
   * one row per `(station_id, poll_minute_utc)` (duplicate polls collapsed), UTC timestamps,
   * `capacity` from that day's `station_information`, plus `is_operational`, `is_empty`, `is_full`,
   * quality flags — `flag_negative_counts`, `flag_vehicle_type_mismatch`, `flag_over_capacity`,
     `flag_unknown_station`, `flag_stale_report` (station silent > 30 min). Rows are flagged, never dropped.
   * `qa.json`: minutes covered of 1,440, gaps > 5 min, flag counts, empty/full station-minutes, and a
     status: **GREEN** (≥ 95% coverage, no gap > 30 min), **AMBER** (usable with gaps), **RED** (< 50% coverage
     or structural errors).
3. `backup` — uploads raw compacted, clean, QA and `station_information` to Azure Blob
   (`raw/...`, `clean/...`), verifying size + sha256. Auth is the VM's managed identity (no keys on disk).
4. Only after verified upload: minute files deleted, `_DONE.json` written. Without backup configured
   (`GBFS_BLOB_ACCOUNT` unset) steps 1–2 still run and nothing is deleted.

Backfill old days manually with `--date D` (repeatable); manual runs don't change the status the alert watches.

**Heartbeat / alerts.** `gbfs_poller.heartbeat` checks: last poll ≤ 5 min old, ≥ 15% disk free, nightly job
succeeded within 26 h, latest day's QA not RED. All pass → it writes `heartbeat/latest.json` to Blob.
Azure alerts (email via action group `bike-poller-alerts`):

* `bike-poller-heartbeat-missing` — no heartbeat in Blob logs for 1 h (covers poller down, nightly job failed,
  disk full, RED data, VM crash, network loss).
* `bike-poller-vm-unavailable` — Azure's VM availability metric drops.

Why it failed: `ssh` in and run
`sudo cat /var/lib/bike-share-gbfs/live/heartbeat_last.json` (the `failing` list names the checks),
`journalctl -u bike-share-gbfs-poller -n 50`, `journalctl -u bike-share-gbfs-daily -n 100`.

**Storage choice.** Parquet partitioned by day, read with DuckDB/pandas; no database server. The data is
append-only (~1.55M rows/day, ~55 MB/day raw + clean) and read in bulk, which Parquet handles better and far
cheaper than a managed Postgres. Blob Storage is the durable copy; the VM disk is a working copy.
