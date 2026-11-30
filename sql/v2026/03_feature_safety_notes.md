# v2026 feature safety notes

| Feature | Safe at predict time? |
|---------|------------------------|
| `departures` | Target only |
| calendar (`hour_of_day`, `day_of_week`, `month`, `is_weekend`, `is_holiday`) | Yes |
| `lag_*` | Yes — time-aligned past hours; NULL if missing/outage |
| `roll_*` | Yes — RANGE windows end at t−1; NULL history skipped |
| `temp_c` / `precip_mm` / `wind_speed_kmh` | Yes for this pipeline — Previous Runs `_previous_day1` |
| `score_ok` | Shared mask: `in_service ∧ dst_ok ∧ weather_ok ∧ lag_168h IS NOT NULL` |

Leakage controls: no current-hour target in rolling frames; lags are past-only;
no observed-weather fill for null `_previous_day1`; outage zeros excluded from history.
