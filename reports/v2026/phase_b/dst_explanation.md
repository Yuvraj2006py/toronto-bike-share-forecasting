# Daylight saving — how `hour_ts` and Open-Meteo interact

## Storage model

- Trip timestamps are parsed as **America/Toronto wall-clock** values and stored as **naive** DuckDB `TIMESTAMP` (no tz offset attached).
- Hourly labels use `date_trunc('hour', start_time)` → one row per local clock hour label.
- Open-Meteo Previous Runs was requested with `timezone=America/Toronto` and stored the same way.

## Spring-forward (2nd Sunday in March)

Local clocks jump **02:00 → 03:00**. The label `02:00` **does not exist**.

| Year | Date | Trips in 02:00 | Pre-fix hourly rows at 02:00 | Weather rows at 02:00 |
|------|------|----------------:|-------------------------------:|----------------------:|
| 2024 | 2024-03-10 | 0 | 793 | 1 |
| 2025 | 2025-03-09 | 0 | 878 | 1 |
| 2026 | 2026-03-08 | 0 | 1023 | 1 |

**Problem:** `generate_series` and Open-Meteo both emitted a phantom `02:00` (fake zero-demand / synthetic weather hour).

**Fix applied:** deleted those phantom hours from `hourly_departures` (**2,694** station-hours) and `weather_hourly` (**3** rows).

## Fall-back (1st Sunday in November)

Local clocks repeat **01:00–02:00**. Naive truncation **merges both** real hours into one `hour_ts`.

| Year | Date | Trips collapsed into 01:00 | In span? |
|------|------|---------------------------:|----------|
| 2024 | 2024-11-03 | 534 | yes |
| 2025 | 2025-11-02 | 1,836 | yes |
| 2026 | 2026-11-01 | — | **no** (data ends 2026-09-30) |

Weather keeps a single 01:00 row (24 hours that day) — no weather double row.

**Fix applied:** keep one hourly row but set `dst_ok=FALSE` (**1,861** station-hours) so those hours are excluded from train/score. Full UTC remapping deferred.

## After fix

- No spring phantom `02:00` in hourly or weather.
- Fall ambiguous `01:00` flagged out of `score_ok`.
- Feature lags are **time-aligned** (`hour_ts − N hours`), so the spring gap yields NULL lag into the missing hour rather than a shifted row offset.
