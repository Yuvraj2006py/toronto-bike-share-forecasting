# Weather coverage probe — Open-Meteo Previous Runs (`_previous_day1`)

- API: `https://previous-runs-api.open-meteo.com/v1/forecast`
- Location: Toronto (43.65, -79.38), America/Toronto
- Requested span: 2024-01-01 → 2026-09-30
- Status: **OK**

## Variables

- `temperature_2m`: present=True, nulls=0, null_rate=0.0
- `precipitation`: present=True, nulls=0, null_rate=0.0
- `wind_speed_10m`: present=True, nulls=0, null_rate=0.0
- `temperature_2m_previous_day1`: present=True, nulls=439, null_rate=0.018218791500664012
- `precipitation_previous_day1`: present=True, nulls=439, null_rate=0.018218791500664012
- `wind_speed_10m_previous_day1`: present=True, nulls=439, null_rate=0.018218791500664012

## Gaps

- Chunk errors: `[]`
- Missing hours: 0 (of 24096 expected) — every clock hour in the span is present
- Examples: `[]`

- Returned range: 2024-01-01 00:00:00 → 2026-09-30 23:00:00

- Rows returned: 24,096

## `_previous_day1` null window (important)

All **439** nulls on `*_previous_day1` variables are contiguous at the **start** of the archive:

- First non-null `_previous_day1` hour: **2024-01-19 07:00** (America/Toronto)
- Nulls: **2024-01-01 00:00 → 2024-01-19 06:00** (439 hours ≈ 1.82% of span)
- Observed `temperature_2m` / `precipitation` / `wind_speed_10m` (same-hour) are complete with **0** nulls over the full span

**Phase B implication:** for those early-Jan-2024 hours, either drop rows from weather join, fall back to lagged observed weather, or start the weather-joined feature window at 2024-01-19 07:00. Do **not** silently substitute same-hour observed as `_previous_day1`.
