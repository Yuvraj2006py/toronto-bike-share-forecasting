"""Phase B: build hourly_departures with closed-station 14-day rule.

Run from project root:
    python -m src.v2026.hourly
"""

from __future__ import annotations

import json
from pathlib import Path

import duckdb
import pandas as pd

from src.db import PROJECT_ROOT
from src.v2026.paths import REPORTS_INGESTION, V2026_DB_PATH, V2026_PROCESSED
from src.v2026.user_type import canonicalize_user_type

SQL_PATH = PROJECT_ROOT / "sql" / "v2026" / "02_hourly_departures.sql"
REPORTS_PHASE_B = PROJECT_ROOT / "reports" / "v2026" / "phase_b"
PARQUET_PATH = V2026_PROCESSED / "hourly_departures.parquet"


def get_connection(read_only: bool = False) -> duckdb.DuckDBPyConnection:
    V2026_PROCESSED.mkdir(parents=True, exist_ok=True)
    return duckdb.connect(str(V2026_DB_PATH), read_only=read_only)


def normalize_user_types(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """Rewrite user_type on trips_raw / trips_clean to canonical Member/Casual."""
    before = con.execute(
        """
        SELECT 'trips_raw' AS table_name, user_type, COUNT(*) AS n
        FROM trips_raw GROUP BY 2
        UNION ALL
        SELECT 'trips_clean', user_type, COUNT(*) AS n
        FROM trips_clean GROUP BY 2
        ORDER BY 1, 3 DESC
        """
    ).fetchdf()

    # Apply via pandas UDF map on distinct values then UPDATE CASE.
    distinct = con.execute(
        "SELECT DISTINCT user_type FROM trips_raw"
    ).fetchdf()["user_type"].tolist()
    mapping = {v: canonicalize_user_type(v) for v in distinct}
    case_sql = " CASE user_type "
    for raw, canon in mapping.items():
        if canon is None:
            case_sql += f" WHEN {duckdb_quote(raw)} THEN NULL "
        else:
            case_sql += f" WHEN {duckdb_quote(raw)} THEN {duckdb_quote(canon)} "
    case_sql += " ELSE user_type END "

    con.execute(f"UPDATE trips_raw SET user_type = {case_sql}")
    con.execute(f"UPDATE trips_clean SET user_type = {case_sql}")

    after = con.execute(
        """
        SELECT 'trips_raw' AS table_name, user_type, COUNT(*) AS n
        FROM trips_raw GROUP BY 2
        UNION ALL
        SELECT 'trips_clean', user_type, COUNT(*) AS n
        FROM trips_clean GROUP BY 2
        ORDER BY 1, 3 DESC
        """
    ).fetchdf()
    REPORTS_PHASE_B.mkdir(parents=True, exist_ok=True)
    before.to_csv(REPORTS_PHASE_B / "user_type_before.csv", index=False)
    after.to_csv(REPORTS_PHASE_B / "user_type_after.csv", index=False)
    mapping_df = pd.DataFrame(
        [{"raw": k, "canonical": v} for k, v in mapping.items()]
    )
    mapping_df.to_csv(REPORTS_PHASE_B / "user_type_mapping.csv", index=False)
    print("User_Type mapping:")
    print(mapping_df.to_string(index=False))
    print("After:")
    print(after.to_string(index=False))
    return after


def duckdb_quote(value: object) -> str:
    if value is None:
        return "NULL"
    return "'" + str(value).replace("'", "''") + "'"


def build_hourly(con: duckdb.DuckDBPyConnection) -> None:
    sql = SQL_PATH.read_text(encoding="utf-8")
    con.execute(sql)
    out = PARQUET_PATH.as_posix().replace("'", "''")
    con.execute(f"COPY hourly_departures TO '{out}' (FORMAT PARQUET)")


def closed_station_report(con: duckdb.DuckDBPyConnection) -> dict:
    bounds = con.execute(
        """
        SELECT DISTINCT
            start_station_id,
            first_hour,
            last_trip_hour,
            spine_end,
            is_active_at_end,
            global_end
        FROM hourly_departures
        """
    ).fetchdf()
    n_active = int(bounds["is_active_at_end"].sum())
    n_closed = int((~bounds["is_active_at_end"]).sum())
    global_end = str(bounds["global_end"].iloc[0]) if len(bounds) else None

    null_starts_raw = con.execute(
        "SELECT COUNT(*) FROM trips_clean WHERE start_station_id IS NULL"
    ).fetchone()[0]
    n_trips_nonnull = con.execute(
        "SELECT COUNT(*) FROM trips_clean WHERE start_station_id IS NOT NULL"
    ).fetchone()[0]
    sum_dep = con.execute(
        "SELECT SUM(departures)::BIGINT FROM hourly_departures"
    ).fetchone()[0]
    n_rows = con.execute("SELECT COUNT(*) FROM hourly_departures").fetchone()[0]
    dupes = con.execute(
        """
        SELECT COUNT(*) FROM (
            SELECT start_station_id, hour_ts
            FROM hourly_departures
            GROUP BY 1, 2 HAVING COUNT(*) > 1
        )
        """
    ).fetchone()[0]

    summary = {
        "global_end": global_end,
        "n_stations": int(len(bounds)),
        "n_active_extended_to_global_end": n_active,
        "n_closed_cut_at_last_departure": n_closed,
        "active_fraction": n_active / len(bounds) if len(bounds) else None,
        "null_start_station_id_in_trips_clean": int(null_starts_raw),
        "trips_clean_nonnull_start": int(n_trips_nonnull),
        "sum_departures": int(sum_dep),
        "sum_departures_matches_trips": int(sum_dep) == int(n_trips_nonnull),
        "n_hourly_rows": int(n_rows),
        "n_duplicate_keys": int(dupes),
        "min_hour": str(
            con.execute("SELECT MIN(hour_ts) FROM hourly_departures").fetchone()[0]
        ),
        "max_hour": str(
            con.execute("SELECT MAX(hour_ts) FROM hourly_departures").fetchone()[0]
        ),
    }

    REPORTS_PHASE_B.mkdir(parents=True, exist_ok=True)
    bounds.to_csv(REPORTS_PHASE_B / "station_spine_bounds.csv", index=False)
    (REPORTS_PHASE_B / "closed_station_summary.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )

    md = [
        "# Phase B — Closed-station spine counts",
        "",
        f"- Global end hour: **{global_end}**",
        f"- Stations total: **{summary['n_stations']}**",
        f"- Active (last trip within 14 days of end → spine to global end): "
        f"**{n_active}**",
        f"- Closed (cut at last departure): **{n_closed}**",
        f"- Null start_station_id rows in trips_clean (excluded from aggregation): "
        f"**{null_starts_raw}**",
        f"- Sum(departures) == non-null-start trips_clean: "
        f"**{summary['sum_departures_matches_trips']}** "
        f"({summary['sum_departures']:,} vs {summary['trips_clean_nonnull_start']:,})",
        f"- Hourly rows: **{summary['n_hourly_rows']:,}**",
        f"- Duplicate keys: **{dupes}**",
        f"- Hour range: {summary['min_hour']} → {summary['max_hour']}",
        "",
    ]
    (REPORTS_PHASE_B / "closed_station_report.md").write_text(
        "\n".join(md), encoding="utf-8"
    )
    print("\n".join(md))
    return summary


def main() -> None:
    con = get_connection()
    try:
        normalize_user_types(con)
        print(f"Building hourly_departures from {SQL_PATH}")
        build_hourly(con)
        closed_station_report(con)
        print(f"Wrote {PARQUET_PATH}")
    finally:
        con.close()


if __name__ == "__main__":
    main()
