"""Compare official 2024 ZIP staged data vs POC monthly CSVs (Jan–Sep).

Writes reports/v2026/ingestion/compare_2024_zip_vs_poc.md (+ CSVs).
"""

from __future__ import annotations

import json
from pathlib import Path

import duckdb
import pandas as pd

from src.phase1_load_explore import parse_city_timestamp, read_city_csv
from src.v2026.paths import RAW_2024_BASELINE, REPORTS_INGESTION, V2026_DB_PATH

OUT = REPORTS_INGESTION


def poc_monthly_counts() -> pd.DataFrame:
    rows = []
    for path in sorted(RAW_2024_BASELINE.glob("Bike share ridership 2024-*.csv")):
        df = read_city_csv(path)
        # POC header style
        start = parse_city_timestamp(df["Start Time"])
        trip_ids = pd.to_numeric(df["Trip Id"], errors="coerce")
        month = path.stem.split("-")[-1]  # 01..09
        rows.append(
            {
                "month": f"2024-{month}",
                "n_poc": len(df),
                "n_poc_trip_id_nonnull": int(trip_ids.notna().sum()),
                "min_start_poc": str(start.min()),
                "max_start_poc": str(start.max()),
            }
        )
    return pd.DataFrame(rows)


def zip_monthly_counts(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    return con.execute(
        """
        SELECT
            strftime(date_trunc('month', start_time), '%Y-%m') AS month,
            COUNT(*) AS n_zip,
            COUNT(trip_id) AS n_zip_trip_id_nonnull,
            MIN(start_time)::VARCHAR AS min_start_zip,
            MAX(start_time)::VARCHAR AS max_start_zip
        FROM trips_raw
        WHERE source_year = 2024
          AND start_time >= TIMESTAMP '2024-01-01'
          AND start_time < TIMESTAMP '2024-10-01'
        GROUP BY 1
        ORDER BY 1
        """
    ).fetchdf()


def spot_check_trip_ids(con: duckdb.DuckDBPyConnection, n_per_month: int = 5) -> pd.DataFrame:
    """Sample trip IDs from POC files and look them up in ZIP trips_raw."""
    records = []
    for path in sorted(RAW_2024_BASELINE.glob("Bike share ridership 2024-*.csv")):
        df = read_city_csv(path)
        sample = df.sample(n=min(n_per_month, len(df)), random_state=42)
        month = f"2024-{path.stem.split('-')[-1]}"
        for _, row in sample.iterrows():
            tid = int(pd.to_numeric(row["Trip Id"], errors="coerce"))
            zip_hit = con.execute(
                """
                SELECT trip_id, start_station_id, trip_duration_sec, start_time::VARCHAR AS start_time
                FROM trips_raw
                WHERE source_year = 2024 AND trip_id = ?
                """,
                [tid],
            ).fetchdf()
            poc_start = parse_city_timestamp(pd.Series([row["Start Time"]])).iloc[0]
            poc_station = int(pd.to_numeric(row["Start Station Id"], errors="coerce"))
            poc_dur = int(pd.to_numeric(row["Trip  Duration"], errors="coerce"))
            if zip_hit.empty:
                records.append(
                    {
                        "month": month,
                        "trip_id": tid,
                        "in_zip": False,
                        "poc_start": str(poc_start),
                        "poc_start_station_id": poc_station,
                        "poc_duration": poc_dur,
                        "zip_start": None,
                        "zip_start_station_id": None,
                        "zip_duration": None,
                        "station_match": None,
                        "duration_match": None,
                    }
                )
            else:
                z = zip_hit.iloc[0]
                records.append(
                    {
                        "month": month,
                        "trip_id": tid,
                        "in_zip": True,
                        "poc_start": str(poc_start),
                        "poc_start_station_id": poc_station,
                        "poc_duration": poc_dur,
                        "zip_start": z["start_time"],
                        "zip_start_station_id": int(z["start_station_id"])
                        if pd.notna(z["start_station_id"])
                        else None,
                        "zip_duration": int(z["trip_duration_sec"])
                        if pd.notna(z["trip_duration_sec"])
                        else None,
                        "station_match": int(z["start_station_id"]) == poc_station
                        if pd.notna(z["start_station_id"])
                        else False,
                        "duration_match": int(z["trip_duration_sec"]) == poc_dur
                        if pd.notna(z["trip_duration_sec"])
                        else False,
                    }
                )
    return pd.DataFrame(records)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    print("Counting POC monthly files…")
    poc = poc_monthly_counts()
    con = duckdb.connect(str(V2026_DB_PATH), read_only=True)
    try:
        print("Counting ZIP Jan–Sep from trips_raw…")
        z = zip_monthly_counts(con)
        cmp = poc.merge(z, on="month", how="outer")
        cmp["delta_n"] = cmp["n_zip"] - cmp["n_poc"]
        cmp["pct_delta"] = (cmp["delta_n"] / cmp["n_poc"]) * 100.0
        cmp.to_csv(OUT / "compare_2024_monthly_counts.csv", index=False)

        print("Spot-checking trip IDs…")
        spot = spot_check_trip_ids(con, n_per_month=5)
        spot.to_csv(OUT / "compare_2024_trip_id_spotcheck.csv", index=False)

        # Set overlap for Jan–Sep trip_ids (may be heavy — do via SQL + POC sample months)
        # Full set compare in DuckDB after staging POC trip_ids for Jan only as a lighter check
        # plus SQL distinct counts.
        zip_ids = con.execute(
            """
            SELECT COUNT(DISTINCT trip_id) AS n_distinct_zip
            FROM trips_raw
            WHERE source_year = 2024
              AND start_time >= TIMESTAMP '2024-01-01'
              AND start_time < TIMESTAMP '2024-10-01'
            """
        ).fetchone()[0]
    finally:
        con.close()

    summary = {
        "months_compared": cmp["month"].tolist(),
        "total_poc": int(cmp["n_poc"].sum()),
        "total_zip_jan_sep": int(cmp["n_zip"].sum()),
        "total_delta": int(cmp["delta_n"].sum()),
        "spot_n": int(len(spot)),
        "spot_in_zip": int(spot["in_zip"].sum()),
        "spot_station_match": int(spot["station_match"].fillna(False).sum()),
        "spot_duration_match": int(spot["duration_match"].fillna(False).sum()),
        "zip_distinct_trip_ids_jan_sep": int(zip_ids),
    }
    (OUT / "compare_2024_summary.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )

    lines = [
        "# 2024 official ZIP vs POC monthly (Jan–Sep)",
        "",
        "## Monthly row counts",
        "",
        cmp.to_markdown(index=False),
        "",
        f"- Total POC: **{summary['total_poc']:,}**",
        f"- Total ZIP Jan–Sep: **{summary['total_zip_jan_sep']:,}**",
        f"- Delta (ZIP − POC): **{summary['total_delta']:,}**",
        f"- ZIP distinct trip_id Jan–Sep: **{summary['zip_distinct_trip_ids_jan_sep']:,}**",
        "",
        "## Trip ID spot check (5 random IDs per POC month, seed=42)",
        "",
        f"- Sampled: {summary['spot_n']}",
        f"- Found in ZIP: {summary['spot_in_zip']}/{summary['spot_n']}",
        f"- Start station match: {summary['spot_station_match']}/{summary['spot_n']}",
        f"- Duration match: {summary['spot_duration_match']}/{summary['spot_n']}",
        "",
        spot.to_markdown(index=False),
        "",
    ]
    (OUT / "compare_2024_zip_vs_poc.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote {OUT / 'compare_2024_zip_vs_poc.md'}")
    print(cmp.to_string(index=False))
    print(summary)


if __name__ == "__main__":
    main()
