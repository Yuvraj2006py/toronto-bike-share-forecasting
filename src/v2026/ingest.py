"""Phase A: download layout assumed on disk → stage → DuckDB → DQ report.

Run from project root:
    python -m src.v2026.ingest
"""

from __future__ import annotations

import json
from pathlib import Path

import duckdb
import pandas as pd

from src.v2026.paths import (
    RAW_2024_FULL,
    RAW_2025,
    RAW_2026,
    REPORTS_INGESTION,
    SPAN_END,
    SPAN_START,
    V2026_DB_PATH,
    V2026_PROCESSED,
    V2026_STAGED,
)
from src.v2026.schema import CANONICAL_COLUMNS, normalize_frame

CLEANING_RULES = """
Cleaning rules (unchanged from POC unless DQ flags a new systematic issue):
1. Drop trip_duration_sec < 60
2. Drop trip_duration_sec > 86400 (24h)
3. Keep null end_station_id (valid departure)
4. Keep all user_type values
"""


def read_city_csv(path: Path) -> pd.DataFrame:
    last_err: Exception | None = None
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return pd.read_csv(path, encoding=enc, low_memory=False)
        except UnicodeDecodeError as exc:
            last_err = exc
    raise RuntimeError(f"Could not decode {path.name}") from last_err


def discover_raw_csvs() -> list[tuple[Path, int]]:
    """Return (path, source_year) for full-year pipeline inputs."""
    found: list[tuple[Path, int]] = []
    if not RAW_2024_FULL.exists():
        raise FileNotFoundError(f"Missing {RAW_2024_FULL}")
    for path in sorted(RAW_2024_FULL.glob("*.csv")):
        found.append((path, 2024))
    if not RAW_2025.exists():
        raise FileNotFoundError(f"Missing {RAW_2025}")
    for path in sorted(RAW_2025.glob("bikeshare_2025_*.csv")):
        found.append((path, 2025))
    if not RAW_2026.exists():
        raise FileNotFoundError(f"Missing {RAW_2026}")
    for path in sorted(RAW_2026.glob("*.csv")):
        found.append((path, 2026))
    if not found:
        raise FileNotFoundError("No raw CSVs discovered for v2026 ingest")
    return found


def stage_all() -> list[Path]:
    V2026_STAGED.mkdir(parents=True, exist_ok=True)
    staged: list[Path] = []
    for path, year in discover_raw_csvs():
        print(f"Staging {path.name} (year={year})")
        df = read_city_csv(path)
        norm = normalize_frame(df, path.name, year)
        out = V2026_STAGED / f"{path.stem}.parquet"
        norm.to_parquet(out, index=False)
        staged.append(out)
        print(f"  -> {out.name} rows={len(norm):,}")
    return staged


def get_v2026_connection(read_only: bool = False) -> duckdb.DuckDBPyConnection:
    V2026_PROCESSED.mkdir(parents=True, exist_ok=True)
    return duckdb.connect(str(V2026_DB_PATH), read_only=read_only)


def load_trips_raw(con: duckdb.DuckDBPyConnection, staged: list[Path]) -> None:
    con.execute("DROP TABLE IF EXISTS trips_raw")
    glob_sql = (V2026_STAGED / "*.parquet").as_posix().replace("'", "''")
    print(f"Loading {len(staged)} staged parquet files into trips_raw")
    con.execute(
        f"""
        CREATE TABLE trips_raw AS
        SELECT
            trip_id::BIGINT AS trip_id,
            trip_duration_sec::BIGINT AS trip_duration_sec,
            start_station_id::INTEGER AS start_station_id,
            start_time::TIMESTAMP AS start_time,
            start_station_name::VARCHAR AS start_station_name,
            TRY_CAST(end_station_id AS INTEGER) AS end_station_id,
            TRY_CAST(end_time AS TIMESTAMP) AS end_time,
            end_station_name::VARCHAR AS end_station_name,
            TRY_CAST(bike_id AS INTEGER) AS bike_id,
            user_type::VARCHAR AS user_type,
            bike_model::VARCHAR AS bike_model,
            source_file::VARCHAR AS source_file,
            source_year::INTEGER AS source_year
        FROM read_parquet('{glob_sql}', union_by_name = true)
        """
    )


def build_trips_clean(con: duckdb.DuckDBPyConnection) -> None:
    con.execute("DROP TABLE IF EXISTS trips_clean")
    con.execute(
        """
        CREATE TABLE trips_clean AS
        SELECT *
        FROM trips_raw
        WHERE trip_duration_sec >= 60
          AND trip_duration_sec <= 24 * 3600
        """
    )
    out = (V2026_PROCESSED / "trips_clean.parquet").as_posix().replace("'", "''")
    con.execute(f"COPY trips_clean TO '{out}' (FORMAT PARQUET)")


def _write_df(df: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False)


def write_dq_report(con: duckdb.DuckDBPyConnection) -> Path:
    REPORTS_INGESTION.mkdir(parents=True, exist_ok=True)

    overview = con.execute(
        """
        SELECT
            (SELECT COUNT(*) FROM trips_raw) AS n_raw,
            (SELECT COUNT(*) FROM trips_clean) AS n_clean,
            (SELECT COUNT(*) FROM trips_raw) - (SELECT COUNT(*) FROM trips_clean)
                AS n_dropped,
            (SELECT MIN(start_time) FROM trips_raw) AS min_start_raw,
            (SELECT MAX(start_time) FROM trips_raw) AS max_start_raw,
            (SELECT MIN(start_time) FROM trips_clean) AS min_start_clean,
            (SELECT MAX(start_time) FROM trips_clean) AS max_start_clean,
            (SELECT COUNT(DISTINCT start_station_id) FROM trips_clean)
                AS n_start_stations_clean,
            (SELECT SUM(start_station_id IS NULL)::BIGINT FROM trips_raw)
                AS start_station_nulls_raw,
            (SELECT SUM(start_time IS NULL)::BIGINT FROM trips_raw)
                AS start_time_nulls_raw,
            (SELECT SUM(end_station_id IS NULL)::BIGINT FROM trips_raw)
                AS end_station_nulls_raw,
            (SELECT SUM(trip_duration_sec < 60)::BIGINT FROM trips_raw)
                AS dropped_under_60s,
            (SELECT SUM(trip_duration_sec > 24 * 3600)::BIGINT FROM trips_raw)
                AS dropped_over_24h
        """
    ).fetchdf()
    _write_df(overview, REPORTS_INGESTION / "overview.csv")

    by_month = con.execute(
        """
        SELECT
            date_trunc('month', start_time)::DATE AS month,
            source_year,
            COUNT(*) AS n_raw,
            SUM(end_station_id IS NULL)::BIGINT AS end_station_nulls,
            SUM(trip_duration_sec < 60)::BIGINT AS under_60s,
            SUM(trip_duration_sec > 24 * 3600)::BIGINT AS over_24h,
            COUNT(DISTINCT start_station_id) AS n_start_stations
        FROM trips_raw
        GROUP BY 1, 2
        ORDER BY 1
        """
    ).fetchdf()
    _write_df(by_month, REPORTS_INGESTION / "rows_per_month.csv")

    by_year = con.execute(
        """
        SELECT
            source_year,
            COUNT(*) AS n_raw,
            COUNT(DISTINCT start_station_id) AS n_start_stations,
            COUNT(DISTINCT end_station_id) AS n_end_stations,
            MIN(start_time) AS min_start,
            MAX(start_time) AS max_start
        FROM trips_raw
        GROUP BY 1
        ORDER BY 1
        """
    ).fetchdf()
    _write_df(by_year, REPORTS_INGESTION / "by_year.csv")

    stations_by_year = con.execute(
        """
        SELECT source_year, start_station_id
        FROM trips_raw
        WHERE start_station_id IS NOT NULL
        GROUP BY 1, 2
        """
    ).fetchdf()
    years = sorted(stations_by_year["source_year"].unique())
    sets = {
        int(y): set(
            stations_by_year.loc[
                stations_by_year["source_year"] == y, "start_station_id"
            ].astype(int)
        )
        for y in years
    }
    overlap_rows = []
    for y1 in years:
        for y2 in years:
            a, b = sets[int(y1)], sets[int(y2)]
            overlap_rows.append(
                {
                    "year_a": int(y1),
                    "year_b": int(y2),
                    "n_a": len(a),
                    "n_b": len(b),
                    "intersection": len(a & b),
                    "only_a": len(a - b),
                    "only_b": len(b - a),
                    "jaccard": (len(a & b) / len(a | b)) if (a | b) else 0.0,
                }
            )
    overlap = pd.DataFrame(overlap_rows)
    _write_df(overlap, REPORTS_INGESTION / "station_overlap_matrix.csv")

    user_types = con.execute(
        """
        SELECT source_year, user_type, COUNT(*) AS n
        FROM trips_raw
        GROUP BY 1, 2
        ORDER BY 1, n DESC
        """
    ).fetchdf()
    _write_df(user_types, REPORTS_INGESTION / "user_type_counts.csv")

    # Near-zero months / calendar gaps within declared span
    month_index = pd.date_range(SPAN_START, SPAN_END, freq="MS")
    present = set(pd.to_datetime(by_month["month"]).dt.to_period("M").astype(str))
    expected = {d.to_period("M").strftime("%Y-%m") for d in month_index}
    missing_months = sorted(expected - present)
    low_months = by_month.loc[by_month["n_raw"] < 1000, ["month", "n_raw"]].copy()

    # Integer-ness spot check on staged parquet sample
    sample_path = next(V2026_STAGED.glob("*.parquet"))
    sample = pd.read_parquet(sample_path, columns=["start_station_id", "end_station_id"])
    start_int = bool(pd.api.types.is_integer_dtype(sample["start_station_id"]))
    end_int = bool(pd.api.types.is_integer_dtype(sample["end_station_id"]))

    contract = {
        "canonical_columns": CANONICAL_COLUMNS,
        "span_start": SPAN_START,
        "span_end": SPAN_END,
        "db_path": str(V2026_DB_PATH),
        "n_staged_files": len(list(V2026_STAGED.glob("*.parquet"))),
        "start_station_id_integer_dtype_sample": start_int,
        "end_station_id_integer_dtype_sample": end_int,
        "missing_calendar_months_in_span": missing_months,
        "near_zero_months_n_raw_lt_1000": low_months.to_dict(orient="records"),
        "cleaning_rules": CLEANING_RULES.strip(),
    }
    (REPORTS_INGESTION / "schema_contract.json").write_text(
        json.dumps(contract, indent=2, default=str), encoding="utf-8"
    )

    md = _render_markdown(
        overview=overview,
        by_month=by_month,
        by_year=by_year,
        overlap=overlap,
        user_types=user_types,
        contract=contract,
    )
    md_path = REPORTS_INGESTION / "dq_report.md"
    md_path.write_text(md, encoding="utf-8")
    print(f"Wrote DQ report: {md_path}")
    return md_path


def _render_markdown(
    *,
    overview: pd.DataFrame,
    by_month: pd.DataFrame,
    by_year: pd.DataFrame,
    overlap: pd.DataFrame,
    user_types: pd.DataFrame,
    contract: dict,
) -> str:
    o = overview.iloc[0].to_dict()
    lines = [
        "# Phase A — Data quality report (v2026)",
        "",
        "## Scope",
        "",
        f"- Declared span: **{SPAN_START}** → **{SPAN_END}**",
        f"- DuckDB: `{V2026_DB_PATH}`",
        "- Raw sources: `data/raw/2024_full` (official ZIP), `data/raw/2025`, "
        "`data/raw/2026`",
        "- Baseline POC monthly CSVs under `data/raw/2024/` left untouched",
        "",
        "## Overview",
        "",
        f"| Metric | Value |",
        f"|--------|-------|",
        f"| trips_raw | {int(o['n_raw']):,} |",
        f"| trips_clean | {int(o['n_clean']):,} |",
        f"| dropped | {int(o['n_dropped']):,} |",
        f"| under 60s dropped | {int(o['dropped_under_60s']):,} |",
        f"| over 24h dropped | {int(o['dropped_over_24h']):,} |",
        f"| raw start range | {o['min_start_raw']} → {o['max_start_raw']} |",
        f"| clean start range | {o['min_start_clean']} → {o['max_start_clean']} |",
        f"| clean start stations | {int(o['n_start_stations_clean']):,} |",
        f"| start_station_id nulls (raw) | {int(o['start_station_nulls_raw']):,} |",
        f"| start_time nulls (raw) | {int(o['start_time_nulls_raw']):,} |",
        f"| end_station_id nulls (raw) | {int(o['end_station_nulls_raw']):,} |",
        "",
        "## Rows per year",
        "",
        by_year.to_markdown(index=False),
        "",
        "## Station overlap (start_station_id)",
        "",
        overlap.to_markdown(index=False),
        "",
        "## Calendar gaps / near-zero months",
        "",
        f"- Missing months in span: "
        f"`{contract['missing_calendar_months_in_span'] or 'none'}`",
        f"- Months with n_raw < 1000: "
        f"`{contract['near_zero_months_n_raw_lt_1000'] or 'none'}`",
        "",
        "## User type counts",
        "",
        user_types.to_markdown(index=False),
        "",
        "## Rows per month (raw)",
        "",
        by_month.to_markdown(index=False),
        "",
        "## Cleaning rules",
        "",
        "```",
        CLEANING_RULES.strip(),
        "```",
        "",
        "## Schema contract notes",
        "",
        f"- Staged files: {contract['n_staged_files']}",
        f"- Sample parquet start_station_id integer dtype: "
        f"{contract['start_station_id_integer_dtype_sample']}",
        f"- Sample parquet end_station_id integer dtype: "
        f"{contract['end_station_id_integer_dtype_sample']}",
        "",
        "## Approved modeling notes (recorded for later phases)",
        "",
        "- Split: train 2024-01-01→2026-05-31; val Jun–Jul 2026; test Aug–Sep 2026",
        "- Rolling-origin backtest must include winter and spring folds",
        "- Closed-station rule (Phase B): active if last trip within 14 days of "
        "dataset end; else cut at last departure",
        "- Weather (Phase B): Previous Runs `_previous_day1` after coverage probe",
        "- Refit on train+val before one test score; test never used for tuning",
        "",
    ]
    return "\n".join(lines) + "\n"


def main() -> None:
    staged = stage_all()
    con = get_v2026_connection()
    try:
        load_trips_raw(con, staged)
        print(CLEANING_RULES)
        build_trips_clean(con)
        write_dq_report(con)
        print(f"\nDone. DB={V2026_DB_PATH}")
        print(f"trips_clean parquet={V2026_PROCESSED / 'trips_clean.parquet'}")
    finally:
        con.close()


if __name__ == "__main__":
    main()
