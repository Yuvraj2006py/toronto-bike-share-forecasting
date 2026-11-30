"""Unit test for the 14-day closed-station spine rule (in-memory DuckDB)."""

from __future__ import annotations

import duckdb


SQL = """
CREATE OR REPLACE TABLE hourly_departures AS
WITH trip_hours AS (
    SELECT start_station_id, date_trunc('hour', start_time) AS hour_ts
    FROM trips_clean
    WHERE start_station_id IS NOT NULL
),
counts AS (
    SELECT start_station_id, hour_ts, COUNT(*)::BIGINT AS departures
    FROM trip_hours GROUP BY 1, 2
),
global_bounds AS (
    SELECT MAX(hour_ts) AS global_end FROM trip_hours
),
station_bounds AS (
    SELECT
        th.start_station_id,
        MIN(th.hour_ts) AS first_hour,
        MAX(th.hour_ts) AS last_trip_hour,
        gb.global_end,
        CASE
            WHEN MAX(th.hour_ts) >= gb.global_end - INTERVAL 14 DAY THEN TRUE
            ELSE FALSE
        END AS is_active_at_end,
        CASE
            WHEN MAX(th.hour_ts) >= gb.global_end - INTERVAL 14 DAY THEN gb.global_end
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
        sb.last_trip_hour,
        sb.spine_end,
        sb.is_active_at_end
    FROM station_bounds sb
    CROSS JOIN LATERAL generate_series(
        sb.first_hour, sb.spine_end, INTERVAL 1 HOUR
    ) AS gs
)
SELECT
    sp.start_station_id,
    sp.hour_ts,
    COALESCE(c.departures, 0)::BIGINT AS departures,
    sp.last_trip_hour,
    sp.spine_end,
    sp.is_active_at_end
FROM spine sp
LEFT JOIN counts c
  ON c.start_station_id = sp.start_station_id AND c.hour_ts = sp.hour_ts;
"""


def test_closed_vs_active_spines() -> None:
    con = duckdb.connect(":memory:")
    con.execute(
        """
        CREATE TABLE trips_clean AS
        SELECT * FROM (VALUES
            -- Active station: last trip on global end day
            (1, TIMESTAMP '2026-09-30 10:00:00'),
            (1, TIMESTAMP '2026-09-01 08:00:00'),
            -- Closed station: last trip 20 days before end
            (2, TIMESTAMP '2026-09-01 12:00:00'),
            (2, TIMESTAMP '2026-09-10 12:00:00'),
            -- Null start must be dropped
            (NULL, TIMESTAMP '2026-09-30 11:00:00')
        ) AS t(start_station_id, start_time)
        """
    )
    con.execute(SQL)

    active = con.execute(
        """
        SELECT MAX(hour_ts) AS spine_end, ANY_VALUE(is_active_at_end) AS active
        FROM hourly_departures WHERE start_station_id = 1
        """
    ).fetchone()
    closed = con.execute(
        """
        SELECT MAX(hour_ts) AS spine_end, ANY_VALUE(is_active_at_end) AS active,
               MAX(last_trip_hour) AS last_trip
        FROM hourly_departures WHERE start_station_id = 2
        """
    ).fetchone()

    assert active[1] is True
    assert str(active[0])[:13] == "2026-09-30 10" or str(active[0]).startswith(
        "2026-09-30"
    )
    # Global end is max trip hour = 2026-09-30 10:00; active extends to that.
    assert active[0] == con.execute(
        "SELECT MAX(date_trunc('hour', start_time)) FROM trips_clean "
        "WHERE start_station_id IS NOT NULL"
    ).fetchone()[0]

    assert closed[1] is False
    assert closed[0] == closed[2]  # spine_end == last_trip_hour

    n_stations = con.execute(
        "SELECT COUNT(DISTINCT start_station_id) FROM hourly_departures"
    ).fetchone()[0]
    assert n_stations == 2

    sum_dep = con.execute("SELECT SUM(departures) FROM hourly_departures").fetchone()[0]
    assert sum_dep == 4  # null-start trip excluded
