"""Analyze zero-run outages + DST transitions for v2026 hourly data."""

from __future__ import annotations

import json
from pathlib import Path

import duckdb
import pandas as pd

from src.v2026.paths import V2026_DB_PATH
from src.db import PROJECT_ROOT

OUT = PROJECT_ROOT / "reports" / "v2026" / "phase_b"
OUT.mkdir(parents=True, exist_ok=True)

# America/Toronto DST transitions (local wall clock)
DST_EVENTS = [
    {"year": 2024, "kind": "spring_forward", "local_date": "2024-03-10", "missing_hour": 2},
    {"year": 2024, "kind": "fall_back", "local_date": "2024-11-03", "ambiguous_hour": 1},
    {"year": 2025, "kind": "spring_forward", "local_date": "2025-03-09", "missing_hour": 2},
    {"year": 2025, "kind": "fall_back", "local_date": "2025-11-02", "ambiguous_hour": 1},
    {"year": 2026, "kind": "spring_forward", "local_date": "2026-03-08", "missing_hour": 2},
    {"year": 2026, "kind": "fall_back", "local_date": "2026-11-01", "ambiguous_hour": 1},
]


def main() -> None:
    con = duckdb.connect(str(V2026_DB_PATH), read_only=True)

    # --- Zero-run length distribution (consecutive departures==0) ---
    print("Computing zero-run lengths…")
    runs = con.execute(
        """
        WITH ordered AS (
            SELECT
                start_station_id,
                hour_ts,
                departures,
                CASE WHEN departures = 0 THEN 1 ELSE 0 END AS is_zero,
                LAG(CASE WHEN departures = 0 THEN 1 ELSE 0 END) OVER (
                    PARTITION BY start_station_id ORDER BY hour_ts
                ) AS prev_is_zero
            FROM hourly_departures
        ),
        marked AS (
            SELECT
                *,
                CASE
                    WHEN is_zero = 1 AND (prev_is_zero IS NULL OR prev_is_zero = 0)
                        THEN 1
                    ELSE 0
                END AS run_start
            FROM ordered
        ),
        run_ids AS (
            SELECT
                *,
                SUM(run_start) OVER (
                    PARTITION BY start_station_id ORDER BY hour_ts
                    ROWS UNBOUNDED PRECEDING
                ) AS run_id
            FROM marked
            WHERE is_zero = 1
        ),
        run_stats AS (
            SELECT
                start_station_id,
                run_id,
                MIN(hour_ts) AS run_start_ts,
                MAX(hour_ts) AS run_end_ts,
                COUNT(*) AS run_hours
            FROM run_ids
            GROUP BY 1, 2
        )
        SELECT * FROM run_stats
        """
    ).fetchdf()
    runs["run_days"] = runs["run_hours"] / 24.0
    runs.to_parquet(OUT / "zero_runs.parquet", index=False)

    # Distribution summaries
    thresholds_hours = [24, 48, 72, 96, 120, 144, 168, 240, 336, 504, 720]
    dist_rows = []
    for th in thresholds_hours:
        hit = runs[runs["run_hours"] >= th]
        dist_rows.append(
            {
                "min_run_hours": th,
                "min_run_days": th / 24.0,
                "n_runs": int(len(hit)),
                "n_stations": int(hit["start_station_id"].nunique()),
                "n_hours_flagged_if_threshold": int(hit["run_hours"].sum()),
                "pct_of_all_zero_run_hours": float(
                    hit["run_hours"].sum() / runs["run_hours"].sum() * 100
                )
                if len(runs)
                else 0.0,
            }
        )
    dist = pd.DataFrame(dist_rows)
    dist.to_csv(OUT / "zero_run_threshold_scan.csv", index=False)

    quantiles = runs["run_hours"].quantile(
        [0.5, 0.75, 0.9, 0.95, 0.99, 0.995, 0.999]
    ).to_dict()
    summary = {
        "n_zero_runs": int(len(runs)),
        "n_stations_with_any_zero_run": int(runs["start_station_id"].nunique()),
        "run_hours_quantiles": {str(k): float(v) for k, v in quantiles.items()},
        "max_run_hours": int(runs["run_hours"].max()) if len(runs) else 0,
        "mean_run_hours": float(runs["run_hours"].mean()) if len(runs) else 0,
    }
    (OUT / "zero_run_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(dist.to_string(index=False))
    print(summary)

    # Examples of long runs (>=168h)
    examples = (
        runs[runs["run_hours"] >= 168]
        .sort_values("run_hours", ascending=False)
        .head(10)
    )
    examples.to_csv(OUT / "zero_run_examples_ge7d.csv", index=False)

    # --- DST checks ---
    print("Checking DST transitions…")
    dst_rows = []
    for ev in DST_EVENTS:
        d = ev["local_date"]
        if ev["kind"] == "spring_forward":
            # Phantom hour 02:00 should not exist in real local time
            trip_at_2 = con.execute(
                f"""
                SELECT COUNT(*) FROM trips_clean
                WHERE start_time >= TIMESTAMP '{d} 02:00:00'
                  AND start_time < TIMESTAMP '{d} 03:00:00'
                """
            ).fetchone()[0]
            hourly_at_2 = con.execute(
                f"""
                SELECT COUNT(*) FROM hourly_departures
                WHERE hour_ts = TIMESTAMP '{d} 02:00:00'
                """
            ).fetchone()[0]
            weather_at_2 = con.execute(
                f"""
                SELECT COUNT(*) FROM weather_hourly
                WHERE hour_ts = TIMESTAMP '{d} 02:00:00'
                """
            ).fetchone()[0]
            # Hours present that day in weather/hourly distinct
            weather_hours = con.execute(
                f"""
                SELECT LIST(strftime(hour_ts, '%H') ORDER BY hour_ts)
                FROM weather_hourly
                WHERE CAST(hour_ts AS DATE) = DATE '{d}'
                """
            ).fetchone()[0]
            hourly_distinct = con.execute(
                f"""
                SELECT COUNT(DISTINCT hour_ts) FROM hourly_departures
                WHERE CAST(hour_ts AS DATE) = DATE '{d}'
                """
            ).fetchone()[0]
            dst_rows.append(
                {
                    **ev,
                    "trips_in_02_hour": int(trip_at_2),
                    "hourly_rows_at_02": int(hourly_at_2),
                    "weather_rows_at_02": int(weather_at_2),
                    "weather_hours_on_day": weather_hours,
                    "distinct_hourly_clocks_on_day": int(hourly_distinct),
                }
            )
        else:
            # Fall back: trips in ambiguous 01:00 may be collapsed
            trip_at_1 = con.execute(
                f"""
                SELECT COUNT(*) FROM trips_clean
                WHERE start_time >= TIMESTAMP '{d} 01:00:00'
                  AND start_time < TIMESTAMP '{d} 02:00:00'
                """
            ).fetchone()[0]
            hourly_at_1 = con.execute(
                f"""
                SELECT COUNT(*), SUM(departures)
                FROM hourly_departures
                WHERE hour_ts = TIMESTAMP '{d} 01:00:00'
                """
            ).fetchone()
            weather_at_1 = con.execute(
                f"""
                SELECT COUNT(*) FROM weather_hourly
                WHERE hour_ts = TIMESTAMP '{d} 01:00:00'
                """
            ).fetchone()[0]
            weather_n_day = con.execute(
                f"""
                SELECT COUNT(*) FROM weather_hourly
                WHERE CAST(hour_ts AS DATE) = DATE '{d}'
                """
            ).fetchone()[0]
            # Compare adjacent Sundays
            dst_rows.append(
                {
                    **ev,
                    "trips_in_01_hour_naive": int(trip_at_1),
                    "hourly_station_rows_at_01": int(hourly_at_1[0]),
                    "sum_departures_at_01": int(hourly_at_1[1] or 0),
                    "weather_rows_at_01": int(weather_at_1),
                    "weather_rows_on_day": int(weather_n_day),
                }
            )

    dst_df = pd.DataFrame(dst_rows)
    dst_df.to_csv(OUT / "dst_transition_checks.csv", index=False)
    print(dst_df.to_string(index=False))

    # Global weather hour uniqueness + expected vs actual around span
    weather_dupes = con.execute(
        """
        SELECT COUNT(*) FROM (
            SELECT hour_ts FROM weather_hourly GROUP BY 1 HAVING COUNT(*) > 1
        )
        """
    ).fetchone()[0]
    weather_range = con.execute(
        "SELECT MIN(hour_ts), MAX(hour_ts), COUNT(*), COUNT(DISTINCT hour_ts) FROM weather_hourly"
    ).fetchone()

    # Hourly grain uniqueness
    hourly_dupes = con.execute(
        """
        SELECT COUNT(*) FROM (
            SELECT start_station_id, hour_ts FROM hourly_departures
            GROUP BY 1, 2 HAVING COUNT(*) > 1
        )
        """
    ).fetchone()[0]

    meta = {
        "weather_duplicate_hour_ts": int(weather_dupes),
        "weather_min": str(weather_range[0]),
        "weather_max": str(weather_range[1]),
        "weather_n": int(weather_range[2]),
        "weather_n_distinct": int(weather_range[3]),
        "hourly_duplicate_keys": int(hourly_dupes),
        "open_meteo_timezone_requested": "America/Toronto",
        "hour_ts_storage": "naive TIMESTAMP interpreted as America/Toronto wall clock",
    }
    (OUT / "dst_meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    print(meta)
    con.close()


if __name__ == "__main__":
    main()
