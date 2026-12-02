# Phase D steps 2–3: live departures and the hourly live forecast

Status on 2026-12-01: running hourly on the poller VM since 05:32 UTC. Code: `src/live/` (estimator, forecast job, API store), tests: `tests/test_live.py`.

## What it does

```
GBFS poller (every minute, Azure VM)          bikes + docks per station
  -> src/live/departures.py                   departures per station-hour, estimated
  -> src/live/forecast.py  (hourly, :03)      v2026 one-hour GBM for the hour in progress
  -> data/live/forecast/latest.*, history/    read by src/live/store.py
  -> GET /api/live, /api/live/day, /api/live/station/{id}
  -> the map's "Live" mode (default): forecast columns, rings on empty/full stations,
     "Live · updated N min ago", today's curve, per-station bikes now
```

## Departures from bike counts

The City publishes trips months late, so the lag features (`lag_1h`, `lag_24h`, `lag_168h`, the
24 h / 168 h rolling mean and std) are rebuilt from the poller:

- per minute: `departures = max(0, min(bikes lost, docks freed))`, capped at 3. Needing a freed
  dock ignores a bike that breaks (it stays docked). The cap ignores a truck emptying a station in one go.
- rebalancing trucks also load steadily (1–2 bikes a minute for 15 minutes). A run of ≥ 6
  consecutive losing minutes removing ≥ 8 bikes is not counted. On Nov 30 this flagged 139
  station-minutes. Example: Kewbeach Ave lost 41 bikes between 9:49 and 11 PM that way, and before
  the filter it topped the "busiest" list at 11 PM.
- an hour counts when ≥ 75% of its minute pairs were seen (scaled up for the rest); hours when a
  station wasn't renting are left out of the history, as in the trip pipeline.
- known bias: an arrival and a departure in the same minute cancel, so busy stations undercount a little.

**Sanity check (not a validation).** The poller started on 2026-11-22 and the newest trip file
ends in September, so there's no overlap to validate against yet. Monday Nov 30 came to
**18,735** estimated departures; Mondays in Nov 2025 averaged **15,700** (trip data). The hourly
shape matches: 8 AM peak 1,876 vs 1,561, 5 PM peak 2,038 vs 1,972, night hours within a few rides.
+19% is plausible for a year of growth but unproven. **To do:** when the City publishes
Nov–Dec 2026 trips, compare station-hour estimates against real departures and tune the cap and
truck rule.

## Arrivals

Arrivals are estimated the same way as departures, mirrored: a bike appears and a dock fills,
capped at 3 a minute, with the truck rule applied to unloading runs. Nov 30: 18,074 arrivals vs
18,714 departures (every ride ends somewhere, so the near-match checks the estimator). The job
also forecasts arrivals with `models/v2026/gbm_arrivals_poisson.joblib` (test MAE 0.924, −8.3% vs
the 4-week average; `reports/v2026/phase_d/arrivals/ARRIVALS.md`). Live, Dec 1 (last 24 h):
MAE 0.54 per station-hour for arrivals and 0.55 for departures; both read about 28% low in
total during the warm-up.

## Availability

`src/live/availability.py` turns bikes now + this hour's departure and arrival forecasts into the
chance of a bike and of a free dock in 15, 30 and 60 minutes (a bounded birth–death chain), for
every station each minute (rebuilt in a background thread on each new poll, warmed at API startup; `/api/live` features `p_bike_15`, `p_bike_30`, `p_dock_30`,
`exp_bikes_60`; `/api/live/station/{id}` → `availability`, `flow`). Checked on 29 hours of poller
history it beats "it'll look like it does now" by 19–26% (Brier) and is well calibrated above 70%;
see `reports/v2026/phase_d/availability/AVAILABILITY_CHECK.md`.

## The forecast

- Model: `models/v2026/gbm_full_poisson.joblib` (500 trees, lr 0.05, 63 leaves; since 2026-12-02
  the robust retrain: trained through Sep 2026 with history masked in some rows, see
  `ROBUST_RETRAIN.md`). Features are built exactly as in `sql/v2026/03_features.sql` (DuckDB day-of-week,
  Sunday = 0; Ontario holidays; rolling windows over [T−24h, T−1h] / [T−168h, T−1h], skipping missing hours).
- Weather: Open-Meteo forecast for the hour (same point as training). The 1-hour model barely uses
  it (Phase C weather check); if the call fails it predicts without weather.
- The job runs at :03 for the hour in progress, writes `latest.parquet/json` and one file per hour
  under `forecast/history/`, and scores the last 24 forecasts against their estimated departures.
- Memory: about 370 MB peak for 48 h of snapshots (raw minute files are read in batches of 120).

**Warm-up (fixed 2026-12-02 by the robust retrain, `ROBUST_RETRAIN.md`: the last 24 h now read
−1% for departures and −3% for arrivals instead of about −30%).** The history below is for the
July model. Training required `lag_168h` (`score_ok`), so the model never saw it missing. With
one day of live history the forecast reads low: on Nov 30 (06:00–22:00) it expected 12,400 rides
against 18,000 estimated (−31%; 8 AM 758 vs 1,876). MAE was 0.70 per station-hour (mean 0.98).
On the 2,140 rows that did have last week's value it beat "same hour last week" (0.48 vs 0.56).
The map shows a warm-up note until 80% of stations have `lag_168h`, about a week after
continuous polling began (the VM has run since 2026-11-29, so around **2026-12-07**).

## Running it

```powershell
python -m src.live.forecast                              # forecast the current hour (local data/live)
python -m src.live.forecast --backfill 2026-11-30T06:00  # every hour since then
powershell -ExecutionPolicy Bypass -File live_poller\deploy_forecast.ps1 -Backfill 2026-11-30T06:00
powershell -ExecutionPolicy Bypass -File live_poller\pull_live_data.ps1   # also pulls forecast/ and derived/
```

On the VM the job is `bike-share-forecast.service` + `.timer` (`live_poller/systemd/`), code
in `/opt/bike-share-forecast` with its own venv (`live_poller/requirements-forecast.txt`;
scikit-learn pinned to the version that saved the model), MemoryMax 700 MB.

**Public site (since 2026-12-02):** https://toronto-bikes-nexthour.northcentralus.cloudapp.azure.com
(the VM's free Azure name). Caddy (Ubuntu package) serves the built web app and HTTPS (Let's Encrypt,
auto-renewed) and passes `/api/*` to `bike-share-api.service` (uvicorn on 127.0.0.1:8000, a throwaway
user in the `poller` group with read-only access to `/var/lib/bike-share-gbfs/live`, MemoryMax 650 MB;
about 440 MB in use after warm-up, peak 541 MB). Azure firewall rule `allow-https-web` opens 80/443.
Deploy: `powershell -ExecutionPolicy Bypass -File live_poller\deploy_api.ps1` (builds `web/`, ships the
API code, the replay data and `live_poller/Caddyfile`; site name in gitignored `live_poller/site_host.txt`).

The API reads `LIVE_DATA_DIR` (default `data/live`). Live is the map's default mode; if the API
has no poller data (`/api/live` 503) the map falls back to the replay.

## Next

1. Validate the estimator against the Nov–Dec 2026 trip files once published.
2. ~~Retrain on data through Sep 2026 with `lag_168h` sometimes missing~~ done 2026-12-02
   (`ROBUST_RETRAIN.md`).
3. Use the live inventory to flag empty-station hours (censored demand) in training.
4. ~~Public deploy: API on the VM reading the poller's folder directly~~ done 2026-12-02 (below).
