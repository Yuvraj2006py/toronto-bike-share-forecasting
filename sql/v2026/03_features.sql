-- v2026 features: leakage-safe time-based lags / rolling; outage-aware history.
--
-- Input:  hourly_with_weather, ontario_holidays
-- Output: features_v2026
--
-- Rules:
--   * History uses departures only when in_service (else NULL) so outage zeros
--     do not enter lags / rolling.
--   * Lags are TIME-aligned self-joins on hour_ts − N hours (not row offsets).
--   * Rolling: RANGE BETWEEN N HOUR PRECEDING AND 1 HOUR PRECEDING.
--   * Weather is Previous Runs _previous_day1 via weather_ok.
--   * score_ok: in_service AND dst_ok AND weather_ok AND lag_168h IS NOT NULL

CREATE OR REPLACE TABLE features_v2026 AS
WITH base AS (
    SELECT
        h.start_station_id,
        h.hour_ts,
        h.departures,
        h.in_service,
        h.dst_ok,
        h.weather_ok,
        CASE WHEN h.in_service THEN h.departures ELSE NULL END AS departures_hist,
        EXTRACT(hour FROM h.hour_ts)::INTEGER AS hour_of_day,
        EXTRACT(dow FROM h.hour_ts)::INTEGER AS day_of_week,
        EXTRACT(month FROM h.hour_ts)::INTEGER AS month,
        CASE WHEN EXTRACT(dow FROM h.hour_ts) IN (0, 6) THEN 1 ELSE 0 END AS is_weekend,
        CASE WHEN hol.holiday_date IS NOT NULL THEN 1 ELSE 0 END AS is_holiday,
        h.temp_c,
        h.precip_mm,
        h.wind_speed_kmh
    FROM hourly_with_weather h
    LEFT JOIN ontario_holidays hol
      ON hol.holiday_date = CAST(h.hour_ts AS DATE)
),
with_lags AS (
    SELECT
        b.*,
        l1.departures_hist AS lag_1h,
        l24.departures_hist AS lag_24h,
        l168.departures_hist AS lag_168h
    FROM base b
    LEFT JOIN base l1
      ON l1.start_station_id = b.start_station_id
     AND l1.hour_ts = b.hour_ts - INTERVAL 1 HOUR
    LEFT JOIN base l24
      ON l24.start_station_id = b.start_station_id
     AND l24.hour_ts = b.hour_ts - INTERVAL 24 HOUR
    LEFT JOIN base l168
      ON l168.start_station_id = b.start_station_id
     AND l168.hour_ts = b.hour_ts - INTERVAL 168 HOUR
),
with_history AS (
    SELECT
        w.*,
        AVG(departures_hist) OVER (
            PARTITION BY start_station_id
            ORDER BY hour_ts
            RANGE BETWEEN INTERVAL 24 HOUR PRECEDING AND INTERVAL 1 HOUR PRECEDING
        ) AS roll_mean_24h,
        STDDEV_SAMP(departures_hist) OVER (
            PARTITION BY start_station_id
            ORDER BY hour_ts
            RANGE BETWEEN INTERVAL 24 HOUR PRECEDING AND INTERVAL 1 HOUR PRECEDING
        ) AS roll_std_24h,
        AVG(departures_hist) OVER (
            PARTITION BY start_station_id
            ORDER BY hour_ts
            RANGE BETWEEN INTERVAL 168 HOUR PRECEDING AND INTERVAL 1 HOUR PRECEDING
        ) AS roll_mean_168h,
        STDDEV_SAMP(departures_hist) OVER (
            PARTITION BY start_station_id
            ORDER BY hour_ts
            RANGE BETWEEN INTERVAL 168 HOUR PRECEDING AND INTERVAL 1 HOUR PRECEDING
        ) AS roll_std_168h
    FROM with_lags w
)
SELECT
    start_station_id,
    hour_ts,
    departures,
    in_service,
    dst_ok,
    weather_ok,
    hour_of_day,
    day_of_week,
    month,
    is_weekend,
    is_holiday,
    lag_1h,
    lag_24h,
    lag_168h,
    roll_mean_24h,
    roll_std_24h,
    roll_mean_168h,
    roll_std_168h,
    temp_c,
    precip_mm,
    wind_speed_kmh,
    (
        in_service
        AND dst_ok
        AND weather_ok
        AND lag_168h IS NOT NULL
    ) AS score_ok
FROM with_history
ORDER BY start_station_id, hour_ts;
