"""Leakage / mask unit tests for v2026 feature rules (in-memory)."""

from __future__ import annotations

import duckdb


def test_rolling_excludes_current_hour() -> None:
    con = duckdb.connect(":memory:")
    con.execute(
        """
        CREATE TABLE hourly_with_weather AS
        SELECT * FROM (VALUES
            (1, TIMESTAMP '2024-02-01 00:00:00', 10, TRUE, TRUE, TRUE, 1.0, 0.0, 5.0),
            (1, TIMESTAMP '2024-02-01 01:00:00', 20, TRUE, TRUE, TRUE, 1.0, 0.0, 5.0),
            (1, TIMESTAMP '2024-02-01 02:00:00', 30, TRUE, TRUE, TRUE, 1.0, 0.0, 5.0)
        ) t(start_station_id, hour_ts, departures, in_service, dst_ok, weather_ok,
            temp_c, precip_mm, wind_speed_kmh)
        """
    )
    con.execute("CREATE TABLE ontario_holidays (holiday_date DATE, holiday_name VARCHAR)")
    # Minimal feature fragment
    row = con.execute(
        """
        WITH base AS (
            SELECT
                start_station_id, hour_ts, departures,
                CASE WHEN in_service THEN departures ELSE NULL END AS departures_hist
            FROM hourly_with_weather
        )
        SELECT
            hour_ts,
            AVG(departures_hist) OVER (
                PARTITION BY start_station_id ORDER BY hour_ts
                RANGE BETWEEN INTERVAL 24 HOUR PRECEDING AND INTERVAL 1 HOUR PRECEDING
            ) AS roll_mean_24h,
            departures
        FROM base
        ORDER BY hour_ts
        """
    ).fetchdf()
    # At 02:00, past-only mean of 10 and 20 = 15, not including 30
    assert abs(float(row.loc[2, "roll_mean_24h"]) - 15.0) < 1e-9


def test_outage_zero_not_in_lag() -> None:
    con = duckdb.connect(":memory:")
    con.execute(
        """
        CREATE TABLE base AS
        SELECT * FROM (VALUES
            (1, TIMESTAMP '2024-02-01 00:00:00', 5, TRUE),
            (1, TIMESTAMP '2024-02-01 01:00:00', 0, FALSE),  -- outage zero
            (1, TIMESTAMP '2024-02-01 02:00:00', 8, TRUE)
        ) t(start_station_id, hour_ts, departures, in_service)
        """
    )
    lag = con.execute(
        """
        WITH b AS (
            SELECT
                *,
                CASE WHEN in_service THEN departures ELSE NULL END AS departures_hist
            FROM base
        )
        SELECT
            b.hour_ts,
            l1.departures_hist AS lag_1h
        FROM b
        LEFT JOIN b l1
          ON l1.start_station_id = b.start_station_id
         AND l1.hour_ts = b.hour_ts - INTERVAL 1 HOUR
        ORDER BY b.hour_ts
        """
    ).fetchdf()
    # At 02:00, lag points at outage hour → NULL (not zero-filled)
    import pandas as pd

    assert pd.isna(lag.loc[2, "lag_1h"])
