# Phase B — Closed-station spine counts

- Global end hour: **2026-09-30 23:00:00**
- Stations total: **1143**
- Active (last trip within 14 days of end → spine to global end): **1073**
- Closed (cut at last departure): **70**
- Null start_station_id rows in trips_clean (excluded from aggregation): **1**
- Sum(departures) == non-null-start trips_clean: **True** (21,534,544 vs 21,534,544)
- Hourly rows: **22,221,871**
- Duplicate keys: **0**
- Hour range: 2024-01-01 00:00:00 → 2026-09-30 23:00:00
