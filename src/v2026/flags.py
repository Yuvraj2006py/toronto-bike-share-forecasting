"""Phase B: outage + DST flags on hourly_departures / weather_hourly.

Outage rule (Phase C update): consecutive departures==0 runs of >= 336 hours
(14 days). Audit showed 168h (7d) disproportionately removed winter / Q1-quiet
hours (winter outage frac ~4× non-winter; Q1/Q4 ~32×). 336h keeps ~67% of the
hours 168h would flag and better targets multi-week closures.

DST:
- Spring-forward 02:00 local is a phantom wall-clock hour → delete from hourly
  and weather.
- Fall-back 01:00 local collapses two real hours into one naive bucket → keep
  one row but set dst_ok=FALSE (exclude from train/score).
"""

from __future__ import annotations

import json
from pathlib import Path

import duckdb
import pandas as pd

from src.db import PROJECT_ROOT
from src.v2026.paths import V2026_DB_PATH, V2026_PROCESSED

REPORTS = PROJECT_ROOT / "reports" / "v2026" / "phase_b"
OUTAGE_MIN_HOURS = 336  # 14 days (tightened after winter/quiet audit)

SPRING_PHANTOM_HOURS = [
    "2024-03-10 02:00:00",
    "2025-03-09 02:00:00",
    "2026-03-08 02:00:00",
]
FALL_AMBIGUOUS_HOURS = [
    "2024-11-03 01:00:00",
    "2025-11-02 01:00:00",
    # 2026-11-01 is outside modeling span (ends 2026-09-30)
]


def apply_flags(con: duckdb.DuckDBPyConnection) -> dict:
    REPORTS.mkdir(parents=True, exist_ok=True)

    # Ensure flag columns exist
    cols = {
        r[0] for r in con.execute("DESCRIBE hourly_departures").fetchall()
    }
    if "in_service" not in cols:
        con.execute(
            "ALTER TABLE hourly_departures ADD COLUMN in_service BOOLEAN DEFAULT TRUE"
        )
    if "dst_ok" not in cols:
        con.execute(
            "ALTER TABLE hourly_departures ADD COLUMN dst_ok BOOLEAN DEFAULT TRUE"
        )

    con.execute("UPDATE hourly_departures SET in_service = TRUE, dst_ok = TRUE")

    # --- Outage runs ---
    con.execute("DROP TABLE IF EXISTS _zero_runs")
    con.execute(
        f"""
        CREATE TEMP TABLE _zero_runs AS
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
                        THEN 1 ELSE 0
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
            HAVING COUNT(*) >= {OUTAGE_MIN_HOURS}
        )
        SELECT * FROM run_stats
        """
    )

    con.execute(
        """
        UPDATE hourly_departures h
        SET in_service = FALSE
        FROM _zero_runs r
        WHERE h.start_station_id = r.start_station_id
          AND h.hour_ts >= r.run_start_ts
          AND h.hour_ts <= r.run_end_ts
        """
    )

    outage = con.execute(
        """
        SELECT
            (SELECT COUNT(*) FROM _zero_runs) AS n_outage_runs,
            (SELECT COUNT(DISTINCT start_station_id) FROM _zero_runs) AS n_stations,
            (SELECT SUM(run_hours) FROM _zero_runs) AS n_hours_in_runs,
            (SELECT COUNT(*) FROM hourly_departures WHERE NOT in_service) AS n_flagged_hours
        """
    ).fetchdf().iloc[0].to_dict()

    examples = con.execute(
        """
        SELECT
            r.start_station_id,
            r.run_start_ts,
            r.run_end_ts,
            r.run_hours,
            r.run_hours / 24.0 AS run_days,
            (
                SELECT ANY_VALUE(start_station_name)
                FROM trips_clean t
                WHERE t.start_station_id = r.start_station_id
            ) AS example_station_name
        FROM _zero_runs r
        ORDER BY r.run_hours DESC
        LIMIT 5
        """
    ).fetchdf()
    examples.to_csv(REPORTS / "outage_examples.csv", index=False)

    # --- DST: delete spring phantoms ---
    phantom_list = ", ".join(f"TIMESTAMP '{h}'" for h in SPRING_PHANTOM_HOURS)
    n_hourly_phantom = con.execute(
        f"SELECT COUNT(*) FROM hourly_departures WHERE hour_ts IN ({phantom_list})"
    ).fetchone()[0]
    n_weather_phantom = con.execute(
        f"SELECT COUNT(*) FROM weather_hourly WHERE hour_ts IN ({phantom_list})"
    ).fetchone()[0]
    con.execute(
        f"DELETE FROM hourly_departures WHERE hour_ts IN ({phantom_list})"
    )
    con.execute(
        f"DELETE FROM weather_hourly WHERE hour_ts IN ({phantom_list})"
    )

    # Fall ambiguous → dst_ok FALSE
    fall_list = ", ".join(f"TIMESTAMP '{h}'" for h in FALL_AMBIGUOUS_HOURS)
    con.execute(
        f"""
        UPDATE hourly_departures
        SET dst_ok = FALSE
        WHERE hour_ts IN ({fall_list})
        """
    )
    # Weather: keep single row; mark via join-time dst_ok on hourly only

    n_dst_bad = con.execute(
        "SELECT COUNT(*) FROM hourly_departures WHERE NOT dst_ok"
    ).fetchone()[0]

    # Refresh hourly_with_weather
    con.execute("DROP TABLE IF EXISTS hourly_with_weather")
    con.execute(
        """
        CREATE TABLE hourly_with_weather AS
        SELECT
            h.start_station_id,
            h.hour_ts,
            h.departures,
            h.first_hour,
            h.last_trip_hour,
            h.spine_end,
            h.is_active_at_end,
            h.in_service,
            h.dst_ok,
            w.temp_c,
            w.precip_mm,
            w.wind_speed_kmh,
            COALESCE(w.weather_ok, FALSE) AS weather_ok
        FROM hourly_departures h
        LEFT JOIN weather_hourly w ON w.hour_ts = h.hour_ts
        """
    )
    out = (V2026_PROCESSED / "hourly_with_weather.parquet").as_posix().replace(
        "'", "''"
    )
    con.execute(f"COPY hourly_with_weather TO '{out}' (FORMAT PARQUET)")
    out_h = (V2026_PROCESSED / "hourly_departures.parquet").as_posix().replace(
        "'", "''"
    )
    con.execute(f"COPY hourly_departures TO '{out_h}' (FORMAT PARQUET)")

    summary = {
        "outage_min_hours": OUTAGE_MIN_HOURS,
        "outage": {k: int(v) if v is not None else 0 for k, v in outage.items()},
        "dst": {
            "spring_phantom_hourly_rows_deleted": int(n_hourly_phantom),
            "spring_phantom_weather_rows_deleted": int(n_weather_phantom),
            "fall_ambiguous_hourly_rows_flagged": int(n_dst_bad),
            "spring_phantoms": SPRING_PHANTOM_HOURS,
            "fall_ambiguous": FALL_AMBIGUOUS_HOURS,
        },
        "examples_path": str(REPORTS / "outage_examples.csv"),
    }
    (REPORTS / "outage_dst_flags_summary.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )

    md = [
        "# Outage + DST flags",
        "",
        f"## Outage threshold: **{OUTAGE_MIN_HOURS} hours "
        f"({OUTAGE_MIN_HOURS / 24:g} days)**",
        "",
        "Evidence from zero-run distribution on the full spine:",
        "- median run = 2h, p95 = 19h, p99 = 56h, p99.5 = 92h, p99.9 = 266h",
        "- 336h chosen after winter/quiet audit (168h over-removed Q1/winter)",
        f"- Runs ≥{OUTAGE_MIN_HOURS / 24:g}d: **{int(outage['n_outage_runs']):,}** across "
        f"**{int(outage['n_stations']):,}** stations → "
        f"**{int(outage['n_flagged_hours']):,}** hours flagged `in_service=FALSE`",
        "",
        "Examples (longest runs):",
        "",
        examples.head(3).to_markdown(index=False),
        "",
        "## DST fixes",
        "",
        f"- Deleted spring-forward phantom 02:00 rows from hourly: "
        f"**{n_hourly_phantom:,}**; from weather: **{n_weather_phantom:,}**",
        f"- Flagged fall-back ambiguous 01:00 as `dst_ok=FALSE`: **{n_dst_bad:,}** "
        "station-hours (naive local truncation collapses two real hours)",
        "- Open-Meteo requested with `timezone=America/Toronto`; stored as naive "
        "wall-clock `TIMESTAMP` aligned to that zone",
        "- 2026-11-01 fall-back is outside the Sep-30 data span (N/A)",
        "",
    ]
    (REPORTS / "outage_dst_flags_report.md").write_text(
        "\n".join(md), encoding="utf-8"
    )
    print("\n".join(md))
    return summary


def main() -> None:
    con = duckdb.connect(str(V2026_DB_PATH))
    try:
        apply_flags(con)
    finally:
        con.close()


if __name__ == "__main__":
    main()
