# Phase B review — hourly labels, closed-station, weather join

Stop point per approval: labels + closed-station counts + weather join.  
Full feature engineering (lags/calendar/holidays) is **not** in this stop.

## Pre-B: 2024 ZIP vs POC monthly (Jan–Sep)

Details: `reports/v2026/ingestion/compare_2024_zip_vs_poc.md`

| | |
|--|--|
| POC total | 5,342,388 |
| ZIP Jan–Sep | 5,351,478 |
| Delta (ZIP − POC) | **+9,090** (~0.17%) |
| Trip-ID spot check | **45/45** found; station + duration matched |

ZIP is slightly richer (likely a later publish). New pipeline correctly uses the official ZIP; POC monthlies remain the baseline artifact set.

## User_Type

Canonicalized to `{Member, Casual}` on `trips_raw` / `trips_clean`.  
Current ZIP data was already Member/Casual; mapping recorded in `user_type_mapping.csv`.

## Closed-station spine (14-day rule)

Details: `closed_station_report.md`

| Group | Count |
|-------|------:|
| Active (extend to global end `2026-09-30 23:00`) | **1,073** |
| Closed (cut at last departure) | **70** |
| Stations total | **1,143** |

- Null `start_station_id` in `trips_clean` excluded: **1** (raw had 7; 6 also failed duration filters)
- Sum(departures) = non-null-start trips: **21,534,544** ✓
- Hourly rows: **22,221,871** · duplicate keys: **0**

## Weather join (`_previous_day1`)

Details: `weather_join_report.md`

| Metric | Value |
|--------|------:|
| Station-hour rows | 22,221,871 |
| `weather_ok` (train/score eligible) | **21,907,712** |
| Excluded (`weather_ok = FALSE`) | **314,159** |
| Distinct excluded clock hours | **439** |
| Departures in excluded hours | 107,661 |
| Exclusion window | 2024-01-01 00:00 → 2024-01-19 06:00 |
| First eligible hour | 2024-01-19 07:00 |

No observed-weather substitution. Excluded hours remain in `hourly_departures` for departure lag/rolling on later rows.

## Artifacts

- `data/processed/v2026/hourly_departures.parquet`
- `data/processed/v2026/weather_previous_day1.parquet`
- `data/processed/v2026/hourly_with_weather.parquet`
- DuckDB tables: `hourly_departures`, `weather_hourly`, `hourly_with_weather`

## Recorded for Phase C

- Report metrics for stations seen in train vs first appearing after train end.
- Note how each model type handles unseen stations (e.g. global Poisson vs station one-hot / GBM).
