-- v2026 Phase B: hourly departures with closed-station spine rule.
--
-- Grain: one row per (start_station_id, hour_ts)
-- Target: departures = COUNT of cleaned trips starting in that station-hour
--
-- Locked rulings (Phase B):
--   * Drop null start_station_id at aggregation.
--   * Zero-fill after a station's first trip.
--   * Closed-station rule (14-day):
--       Let global_end = MAX(hour_ts) over all trips.
--       If station last_trip >= global_end - 14 days → treat as ACTIVE,
--         spine ends at global_end.
--       Else → CLOSED; spine ends at that station's last departure hour.
--   * Pre-open hours omitted (spine starts at first departure).

CREATE OR REPLACE TABLE hourly_departures AS
WITH trip_hours AS (
    SELECT
        start_station_id,
        date_trunc('hour', start_time) AS hour_ts
    FROM trips_clean
    WHERE start_station_id IS NOT NULL
),
counts AS (
    SELECT
        start_station_id,
        hour_ts,
        COUNT(*)::BIGINT AS departures
    FROM trip_hours
    GROUP BY 1, 2
),
global_bounds AS (
    SELECT MAX(hour_ts) AS global_end
    FROM trip_hours
),
station_bounds AS (
    SELECT
        th.start_station_id,
        MIN(th.hour_ts) AS first_hour,
        MAX(th.hour_ts) AS last_trip_hour,
        gb.global_end,
        CASE
            WHEN MAX(th.hour_ts) >= gb.global_end - INTERVAL 14 DAY
                THEN TRUE
            ELSE FALSE
        END AS is_active_at_end,
        CASE
            WHEN MAX(th.hour_ts) >= gb.global_end - INTERVAL 14 DAY
                THEN gb.global_end
            ELSE MAX(th.hour_ts)
        END AS spine_end
    FROM trip_hours th
    CROSS JOIN global_bounds gb
    GROUP BY th.start_station_id, gb.global_end
),
spine AS (
    SELECT
        sb.start_station_id,
        gs.generate_series AS hour_ts,
        sb.first_hour,
        sb.last_trip_hour,
        sb.spine_end,
        sb.is_active_at_end,
        sb.global_end
    FROM station_bounds sb
    CROSS JOIN LATERAL generate_series(
        sb.first_hour,
        sb.spine_end,
        INTERVAL 1 HOUR
    ) AS gs
)
SELECT
    sp.start_station_id,
    sp.hour_ts,
    COALESCE(c.departures, 0)::BIGINT AS departures,
    sp.first_hour,
    sp.last_trip_hour,
    sp.spine_end,
    sp.is_active_at_end,
    sp.global_end
FROM spine sp
LEFT JOIN counts c
  ON c.start_station_id = sp.start_station_id
 AND c.hour_ts = sp.hour_ts
ORDER BY sp.start_station_id, sp.hour_ts;
