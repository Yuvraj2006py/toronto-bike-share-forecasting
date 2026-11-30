# Phase A — Data quality report (v2026)

## Scope

- Declared span: **2024-01-01** → **2026-09-30**
- DuckDB: `C:\Users\yuvi2\Downloads\Toronto Bike Share\data\processed\v2026\bikeshare_v2026.duckdb`
- Raw sources: `data/raw/2024_full` (official ZIP), `data/raw/2025`, `data/raw/2026`
- Baseline POC monthly CSVs under `data/raw/2024/` left untouched

## Overview

| Metric | Value |
|--------|-------|
| trips_raw | 21,595,788 |
| trips_clean | 21,534,545 |
| dropped | 61,243 |
| under 60s dropped | 60,350 |
| over 24h dropped | 893 |
| raw start range | 2024-01-01 00:00:08 → 2026-09-30 23:59:47 |
| clean start range | 2024-01-01 00:00:08 → 2026-09-30 23:59:47 |
| clean start stations | 1,143 |
| start_station_id nulls (raw) | 7 |
| start_time nulls (raw) | 0 |
| end_station_id nulls (raw) | 28,136 |

## Rows per year

|   source_year |   n_raw |   n_start_stations |   n_end_stations | min_start           | max_start           |
|--------------:|--------:|-------------------:|-----------------:|:--------------------|:--------------------|
|          2024 | 6953094 |                879 |              881 | 2024-01-01 00:00:08 | 2024-12-31 23:58:20 |
|          2025 | 7812520 |               1048 |             1052 | 2025-01-01 00:01:51 | 2025-12-31 23:59:49 |
|          2026 | 6830174 |               1098 |             1101 | 2026-01-01 00:00:26 | 2026-09-30 23:59:47 |

## Station overlap (start_station_id)

|   year_a |   year_b |   n_a |   n_b |   intersection |   only_a |   only_b |   jaccard |
|---------:|---------:|------:|------:|---------------:|---------:|---------:|----------:|
|     2024 |     2024 |   879 |   879 |            879 |        0 |        0 |  1        |
|     2024 |     2025 |   879 |  1048 |            869 |       10 |      179 |  0.821361 |
|     2024 |     2026 |   879 |  1098 |            851 |       28 |      247 |  0.755773 |
|     2025 |     2024 |  1048 |   879 |            869 |      179 |       10 |  0.821361 |
|     2025 |     2025 |  1048 |  1048 |           1048 |        0 |        0 |  1        |
|     2025 |     2026 |  1048 |  1098 |           1012 |       36 |       86 |  0.892416 |
|     2026 |     2024 |  1098 |   879 |            851 |      247 |       28 |  0.755773 |
|     2026 |     2025 |  1098 |  1048 |           1012 |       86 |       36 |  0.892416 |
|     2026 |     2026 |  1098 |  1098 |           1098 |        0 |        0 |  1        |

## Calendar gaps / near-zero months

- Missing months in span: `none`
- Months with n_raw < 1000: `none`

## User type counts

|   source_year | user_type   |       n |
|--------------:|:------------|--------:|
|          2024 | Member      | 5366185 |
|          2024 | Casual      | 1586909 |
|          2025 | Member      | 5671084 |
|          2025 | Casual      | 2141436 |
|          2026 | Member      | 4668402 |
|          2026 | Casual      | 2161772 |

## Rows per month (raw)

| month               |   source_year |   n_raw |   end_station_nulls |   under_60s |   over_24h |   n_start_stations |
|:--------------------|--------------:|--------:|--------------------:|------------:|-----------:|-------------------:|
| 2024-01-01 00:00:00 |          2024 |  204879 |                  89 |         475 |         65 |                773 |
| 2024-02-01 00:00:00 |          2024 |  261774 |                  81 |         501 |         92 |                788 |
| 2024-03-01 00:00:00 |          2024 |  312613 |                 113 |         596 |        135 |                791 |
| 2024-04-01 00:00:00 |          2024 |  403788 |                 239 |         900 |        188 |                795 |
| 2024-05-01 00:00:00 |          2024 |  686392 |                 610 |        1505 |        200 |                801 |
| 2024-06-01 00:00:00 |          2024 |  766868 |                 800 |        1595 |        146 |                813 |
| 2024-07-01 00:00:00 |          2024 |  906372 |                1743 |        3424 |          6 |                826 |
| 2024-08-01 00:00:00 |          2024 |  907154 |                1811 |        2605 |          3 |                840 |
| 2024-09-01 00:00:00 |          2024 |  901638 |                1485 |        2380 |          3 |                855 |
| 2024-10-01 00:00:00 |          2024 |  794021 |                 965 |        1762 |          2 |                853 |
| 2024-11-01 00:00:00 |          2024 |  555648 |                 321 |        1306 |          0 |                856 |
| 2024-12-01 00:00:00 |          2024 |  251947 |                 167 |         733 |          0 |                848 |
| 2025-01-01 00:00:00 |          2025 |  202946 |                 135 |         512 |          0 |                848 |
| 2025-02-01 00:00:00 |          2025 |  125670 |                 302 |         605 |          0 |                820 |
| 2025-03-01 00:00:00 |          2025 |  312178 |                 223 |         688 |          1 |                873 |
| 2025-04-01 00:00:00 |          2025 |  471525 |                 331 |        1084 |          2 |                879 |
| 2025-05-01 00:00:00 |          2025 |  699461 |                 509 |        1352 |          7 |                891 |
| 2025-06-01 00:00:00 |          2025 |  980624 |                 830 |        2426 |          5 |                916 |
| 2025-07-01 00:00:00 |          2025 | 1192062 |                1029 |        2304 |          9 |                944 |
| 2025-08-01 00:00:00 |          2025 | 1164697 |                 841 |        1937 |          5 |                974 |
| 2025-09-01 00:00:00 |          2025 | 1062001 |                 818 |        2046 |          7 |                992 |
| 2025-10-01 00:00:00 |          2025 |  872482 |                 826 |        2911 |          3 |               1006 |
| 2025-11-01 00:00:00 |          2025 |  511934 |                 528 |        2170 |          0 |                982 |
| 2025-12-01 00:00:00 |          2025 |  216940 |                 389 |        1878 |          0 |                939 |
| 2026-01-01 00:00:00 |          2026 |  137336 |                 354 |        1213 |          1 |                918 |
| 2026-02-01 00:00:00 |          2026 |  112910 |                 521 |        1031 |          0 |                864 |
| 2026-03-01 00:00:00 |          2026 |  301827 |                 608 |        1239 |          1 |               1011 |
| 2026-04-01 00:00:00 |          2026 |  519723 |                1335 |        2315 |          0 |               1037 |
| 2026-05-01 00:00:00 |          2026 |  856875 |                2497 |        4479 |          1 |               1043 |
| 2026-06-01 00:00:00 |          2026 | 1173371 |                3052 |        4195 |          5 |               1049 |
| 2026-07-01 00:00:00 |          2026 | 1261716 |                1516 |        2653 |          3 |               1058 |
| 2026-08-01 00:00:00 |          2026 | 1263910 |                1572 |        2719 |          0 |               1066 |
| 2026-09-01 00:00:00 |          2026 | 1202506 |                1496 |        2811 |          3 |               1077 |

## Cleaning rules

```
Cleaning rules (unchanged from POC unless DQ flags a new systematic issue):
1. Drop trip_duration_sec < 60
2. Drop trip_duration_sec > 86400 (24h)
3. Keep null end_station_id (valid departure)
4. Keep all user_type values
```

## Schema contract notes

- Staged files: 14
- Sample parquet start_station_id integer dtype: True
- Sample parquet end_station_id integer dtype: True

## Flags for review

1. **7 raw rows** have null `start_station_id` (≪0.001%). Cleaning currently keeps them; Phase B hourly aggregation should exclude null starts (cannot attribute departures).
2. **Official ZIP `User_Type`** is `Member` / `Casual`. The old POC monthly files used `Casual Member` — baseline POC left untouched; new pipeline uses ZIP labels.
3. **Oct–Dec 2024 are present** in `2024_full` (closes the timeline gap vs POC Jan–Sep only).
4. Weather probe: see `weather_previous_day1_coverage.md` — full hourly coverage, but `_previous_day1` null for **2024-01-01 00:00 → 2024-01-19 06:00**.

## Weather coverage (Previous Runs `_previous_day1`)

- Status: **OK** for timeline completeness (0 missing hours, 2024-01-01 → 2026-09-30)
- Observed vars: 0 nulls
- `_previous_day1` vars: 439 nulls (1.82%), all before 2024-01-19 07:00
- Details: `reports/v2026/ingestion/weather_previous_day1_coverage.md`

## Approved modeling notes (recorded for later phases)

- Split: train 2024-01-01→2026-05-31; val Jun–Jul 2026; test Aug–Sep 2026
- Rolling-origin backtest must include winter and spring folds
- Closed-station rule (Phase B): active if last trip within 14 days of dataset end; else cut at last departure
- Weather (Phase B): Previous Runs `_previous_day1` after coverage probe (early-Jan-2024 nulls need an explicit rule)
- Refit on train+val before one test score; test never used for tuning

