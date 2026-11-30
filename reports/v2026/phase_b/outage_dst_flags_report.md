# Outage + DST flags

## Outage threshold: **336 hours (7 days)**

Evidence from zero-run distribution on the full spine:
- median run = 2h, p95 = 19h, p99 = 56h, p99.5 = 92h, p99.9 = 266h
- 168h is above p99.5 of all consecutive-zero runs (filters ordinary quiet)
- Runs ≥7d: **1,635** across **485** stations → **1,372,992** hours flagged `in_service=FALSE`

Examples (longest runs):

|   start_station_id | run_start_ts        | run_end_ts          |   run_hours |   run_days | example_station_name      |
|-------------------:|:--------------------|:--------------------|------------:|-----------:|:--------------------------|
|               7725 | 2025-01-20 19:00:00 | 2026-09-25 15:00:00 |       14707 |    612.792 | Yonge St / Macpherson Ave |
|               7638 | 2024-11-22 14:00:00 | 2026-04-03 09:00:00 |       11922 |    496.75  | Warehouse EBS-Station     |
|               7892 | 2024-10-16 23:00:00 | 2025-12-18 07:00:00 |       10256 |    427.333 | Erskine Ave / Redpath Ave |

## DST fixes

- Deleted spring-forward phantom 02:00 rows from hourly: **0**; from weather: **0**
- Flagged fall-back ambiguous 01:00 as `dst_ok=FALSE`: **1,861** station-hours (naive local truncation collapses two real hours)
- Open-Meteo requested with `timezone=America/Toronto`; stored as naive wall-clock `TIMESTAMP` aligned to that zone
- 2026-11-01 fall-back is outside the Sep-30 data span (N/A)
