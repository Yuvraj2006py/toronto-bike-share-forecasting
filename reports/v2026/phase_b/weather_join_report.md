# Phase B — Weather join (Previous Runs `_previous_day1`)

- Source: Open-Meteo Previous Runs (`temperature_2m_previous_day1`, `precipitation_previous_day1`, `wind_speed_10m_previous_day1`)
- **No observed-weather substitution** for null lead-time hours

## Exclusion impact (train/score rows)

- Hourly station-hour rows total: **22,221,871**
- Rows with `weather_ok` (eligible for train/score): **21,907,712**
- Rows excluded (`weather_ok = FALSE`): **314,159**
- Departures sitting in excluded hours: **107,661**
- Distinct excluded clock hours: **439**
- Last excluded hour: **2024-01-19 06:00:00**
- First weather-ok hour: **2024-01-19 07:00:00**

Excluded hours remain in `hourly_departures` so lag/rolling features built from departures can still use them for later rows.
