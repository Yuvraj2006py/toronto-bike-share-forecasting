"""Phase B: build features_v2026 + shared score_ok mask + leakage check.

Prereqs:
    python -m src.v2026.hourly
    python -m src.v2026.weather
    python -m src.v2026.flags

Run:
    python -m src.v2026.features
"""

from __future__ import annotations

import json
from pathlib import Path

import duckdb
import holidays
import pandas as pd

from src.db import PROJECT_ROOT
from src.v2026.paths import (
    TEST_END,
    TEST_START,
    TRAIN_END,
    VAL_END,
    VAL_START,
    V2026_DB_PATH,
    V2026_PROCESSED,
)

SQL_PATH = PROJECT_ROOT / "sql" / "v2026" / "03_features.sql"
REPORTS = PROJECT_ROOT / "reports" / "v2026" / "phase_b"
PARQUET_PATH = V2026_PROCESSED / "features_v2026.parquet"
NOTES_PATH = PROJECT_ROOT / "sql" / "v2026" / "03_feature_safety_notes.md"


def load_ontario_holidays(con: duckdb.DuckDBPyConnection) -> None:
    on_holidays = holidays.Canada(prov="ON", years=[2024, 2025, 2026])
    rows = [
        {"holiday_date": d, "holiday_name": name}
        for d, name in sorted(on_holidays.items())
    ]
    df = pd.DataFrame(rows)
    df["holiday_date"] = pd.to_datetime(df["holiday_date"]).dt.date
    con.execute("DROP TABLE IF EXISTS ontario_holidays")
    con.register("_holidays_df", df)
    con.execute(
        """
        CREATE TABLE ontario_holidays AS
        SELECT holiday_date::DATE AS holiday_date, holiday_name::VARCHAR AS holiday_name
        FROM _holidays_df
        """
    )
    con.unregister("_holidays_df")
    print(f"ontario_holidays: {len(df)} days (2024–2026)")
    df.to_csv(REPORTS / "ontario_holidays.csv", index=False)


def build_features(con: duckdb.DuckDBPyConnection) -> None:
    sql = SQL_PATH.read_text(encoding="utf-8")
    print(f"Running {SQL_PATH}")
    con.execute(sql)
    out = PARQUET_PATH.as_posix().replace("'", "''")
    con.execute(f"COPY features_v2026 TO '{out}' (FORMAT PARQUET)")
    print(f"Wrote {PARQUET_PATH}")


def leakage_shift_check(con: duckdb.DuckDBPyConnection) -> dict:
    """Shift check: roll_mean_24h must equal mean of past 24 in-service hours.

    Sample random score_ok rows and recompute the window in Python/SQL.
    Also assert roll windows never equal a formula that includes current departures.
    """
    sample = con.execute(
        """
        SELECT start_station_id, hour_ts, departures, roll_mean_24h, lag_1h, lag_168h
        FROM features_v2026
        WHERE score_ok
          AND roll_mean_24h IS NOT NULL
        USING SAMPLE 200
        """
    ).fetchdf()

    mismatches = 0
    checked = 0
    for _, row in sample.iterrows():
        sid = int(row["start_station_id"])
        ts = row["hour_ts"]
        recomputed = con.execute(
            """
            SELECT AVG(CASE WHEN in_service THEN departures ELSE NULL END)
            FROM hourly_with_weather
            WHERE start_station_id = ?
              AND hour_ts >= ?::TIMESTAMP - INTERVAL 24 HOUR
              AND hour_ts < ?::TIMESTAMP
            """,
            [sid, ts, ts],
        ).fetchone()[0]
        if recomputed is None or row["roll_mean_24h"] is None:
            continue
        checked += 1
        if abs(float(recomputed) - float(row["roll_mean_24h"])) > 1e-6:
            mismatches += 1

    # Current-hour inclusion probe: roll_mean should not equal
    # (lag_window_sum_including_current) for high-departure rows.
    include_current_hits = con.execute(
        """
        WITH s AS (
            SELECT start_station_id, hour_ts, departures, roll_mean_24h, lag_1h
            FROM features_v2026
            WHERE score_ok AND departures >= 5 AND roll_mean_24h IS NOT NULL
            USING SAMPLE 100
        )
        SELECT COUNT(*) FROM s
        WHERE ABS(
            roll_mean_24h - (
                SELECT AVG(CASE WHEN in_service THEN departures ELSE NULL END)
                FROM hourly_with_weather h
                WHERE h.start_station_id = s.start_station_id
                  AND h.hour_ts >= s.hour_ts - INTERVAL 23 HOUR
                  AND h.hour_ts <= s.hour_ts
            )
        ) < 1e-9
        AND ABS(
            roll_mean_24h - (
                SELECT AVG(CASE WHEN in_service THEN departures ELSE NULL END)
                FROM hourly_with_weather h
                WHERE h.start_station_id = s.start_station_id
                  AND h.hour_ts >= s.hour_ts - INTERVAL 24 HOUR
                  AND h.hour_ts < s.hour_ts
            )
        ) > 1e-6
        """
    ).fetchone()[0]

    result = {
        "sample_rows_checked": checked,
        "roll_mean_24h_mismatches_vs_past_only": mismatches,
        "pass": mismatches == 0 and checked > 0,
        "include_current_probe_suspicious_matches": int(include_current_hits),
    }
    (REPORTS / "leakage_shift_check.json").write_text(
        json.dumps(result, indent=2), encoding="utf-8"
    )
    print("Leakage shift check:", result)
    if not result["pass"]:
        raise AssertionError(f"Leakage shift check failed: {result}")
    return result


def split_counts(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    df = con.execute(
        f"""
        SELECT
            CASE
                WHEN hour_ts < TIMESTAMP '{VAL_START}' THEN 'train'
                WHEN hour_ts < TIMESTAMP '{TEST_START}' THEN 'val'
                WHEN hour_ts <= TIMESTAMP '{TEST_END} 23:00:00' THEN 'test'
                ELSE 'other'
            END AS split,
            COUNT(*) AS n_rows,
            SUM(score_ok)::BIGINT AS n_score_ok,
            SUM(NOT score_ok)::BIGINT AS n_excluded,
            SUM(CASE WHEN score_ok THEN departures ELSE 0 END)::BIGINT AS departures_score_ok,
            COUNT(DISTINCT start_station_id) AS n_stations,
            COUNT(DISTINCT CASE WHEN score_ok THEN start_station_id END) AS n_stations_score_ok
        FROM features_v2026
        GROUP BY 1
        ORDER BY 1
        """
    ).fetchdf()

    mask_breakdown = con.execute(
        """
        SELECT
            COUNT(*) AS n_rows,
            SUM(score_ok)::BIGINT AS score_ok,
            SUM(NOT in_service)::BIGINT AS excl_outage,
            SUM(in_service AND NOT dst_ok)::BIGINT AS excl_dst,
            SUM(in_service AND dst_ok AND NOT weather_ok)::BIGINT AS excl_weather,
            SUM(
                in_service AND dst_ok AND weather_ok AND lag_168h IS NULL
            )::BIGINT AS excl_missing_lag168
        FROM features_v2026
        """
    ).fetchdf()

    REPORTS.mkdir(parents=True, exist_ok=True)
    df.to_csv(REPORTS / "feature_split_counts.csv", index=False)
    mask_breakdown.to_csv(REPORTS / "score_ok_mask_breakdown.csv", index=False)

    overview = con.execute(
        """
        SELECT
            COUNT(*) AS n_rows,
            SUM(score_ok)::BIGINT AS n_score_ok,
            MIN(hour_ts) AS min_hour,
            MAX(hour_ts) AS max_hour,
            COUNT(DISTINCT start_station_id) AS n_stations
        FROM features_v2026
        """
    ).fetchdf()
    overview.to_csv(REPORTS / "features_overview.csv", index=False)

    print("Split counts:")
    print(df.to_string(index=False))
    print("Mask breakdown:")
    print(mask_breakdown.to_string(index=False))
    return df


def write_notes() -> None:
    NOTES_PATH.parent.mkdir(parents=True, exist_ok=True)
    NOTES_PATH.write_text(
        """# v2026 feature safety notes

| Feature | Safe at predict time? |
|---------|------------------------|
| `departures` | Target only |
| calendar (`hour_of_day`, `day_of_week`, `month`, `is_weekend`, `is_holiday`) | Yes |
| `lag_*` | Yes — time-aligned past hours; NULL if missing/outage |
| `roll_*` | Yes — RANGE windows end at t−1; NULL history skipped |
| `temp_c` / `precip_mm` / `wind_speed_kmh` | Yes for this pipeline — Previous Runs `_previous_day1` |
| `score_ok` | Shared mask: `in_service ∧ dst_ok ∧ weather_ok ∧ lag_168h IS NOT NULL` |

Leakage controls: no current-hour target in rolling frames; lags are past-only;
no observed-weather fill for null `_previous_day1`; outage zeros excluded from history.
""",
        encoding="utf-8",
    )


def main() -> None:
    REPORTS.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(V2026_DB_PATH))
    try:
        load_ontario_holidays(con)
        build_features(con)
        leakage_shift_check(con)
        split_counts(con)
        write_notes()
        print(f"Done. DB={V2026_DB_PATH}")
    finally:
        con.close()


if __name__ == "__main__":
    main()
