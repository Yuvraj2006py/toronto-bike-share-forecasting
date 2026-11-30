"""Phase B: Open-Meteo Previous Runs (`_previous_day1`) weather for v2026.

Run from project root:
    python -m src.v2026.weather

Ruling: do NOT substitute observed weather for null `_previous_day1` hours.
Those hours stay in hourly_departures (for lag/rolling on departures) but are
excluded from model train/score rows via `weather_ok = FALSE`.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import duckdb
import pandas as pd
import requests

from src.db import PROJECT_ROOT
from src.v2026.paths import SPAN_END, SPAN_START, V2026_DB_PATH, V2026_PROCESSED

LAT = 43.65
LON = -79.38
TIMEZONE = "America/Toronto"
API_URL = "https://previous-runs-api.open-meteo.com/v1/forecast"

PREV_VARS = {
    "temperature_2m_previous_day1": "temp_c",
    "precipitation_previous_day1": "precip_mm",
    "wind_speed_10m_previous_day1": "wind_speed_kmh",
}

PARQUET_PATH = V2026_PROCESSED / "weather_previous_day1.parquet"
REPORTS_PHASE_B = PROJECT_ROOT / "reports" / "v2026" / "phase_b"


def _chunks(start: date, end: date, days: int = 60) -> list[tuple[date, date]]:
    out: list[tuple[date, date]] = []
    cur = start
    while cur <= end:
        chunk_end = min(cur + timedelta(days=days - 1), end)
        out.append((cur, chunk_end))
        cur = chunk_end + timedelta(days=1)
    return out


def fetch_previous_day1() -> pd.DataFrame:
    start = date.fromisoformat(SPAN_START)
    end = date.fromisoformat(SPAN_END)
    frames: list[pd.DataFrame] = []
    for a, b in _chunks(start, end):
        print(f"Weather {a} → {b}")
        params = {
            "latitude": LAT,
            "longitude": LON,
            "hourly": ",".join(PREV_VARS.keys()),
            "timezone": TIMEZONE,
            "start_date": a.isoformat(),
            "end_date": b.isoformat(),
        }
        resp = requests.get(API_URL, params=params, timeout=120)
        resp.raise_for_status()
        hourly = resp.json()["hourly"]
        frame = pd.DataFrame({"hour_ts": pd.to_datetime(hourly["time"])})
        for src, dest in PREV_VARS.items():
            frame[dest] = hourly[src]
        frames.append(frame)
    df = pd.concat(frames, ignore_index=True).drop_duplicates(subset=["hour_ts"])
    df = df.sort_values("hour_ts").reset_index(drop=True)
    df["weather_ok"] = df[list(PREV_VARS.values())].notna().all(axis=1)
    return df


def persist_weather(df: pd.DataFrame, con: duckdb.DuckDBPyConnection) -> None:
    V2026_PROCESSED.mkdir(parents=True, exist_ok=True)
    df.to_parquet(PARQUET_PATH, index=False)
    con.execute("DROP TABLE IF EXISTS weather_hourly")
    con.execute(
        """
        CREATE TABLE weather_hourly AS
        SELECT
            hour_ts::TIMESTAMP AS hour_ts,
            temp_c::DOUBLE AS temp_c,
            precip_mm::DOUBLE AS precip_mm,
            wind_speed_kmh::DOUBLE AS wind_speed_kmh,
            weather_ok::BOOLEAN AS weather_ok
        FROM read_parquet(?)
        """,
        [str(PARQUET_PATH)],
    )


def join_hourly_weather(con: duckdb.DuckDBPyConnection) -> dict:
    """Left-join weather onto hourly_departures; report excluded row counts."""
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
            w.temp_c,
            w.precip_mm,
            w.wind_speed_kmh,
            COALESCE(w.weather_ok, FALSE) AS weather_ok
        FROM hourly_departures h
        LEFT JOIN weather_hourly w
          ON w.hour_ts = h.hour_ts
        """
    )
    out = (V2026_PROCESSED / "hourly_with_weather.parquet").as_posix().replace(
        "'", "''"
    )
    # Export can be large; still useful for later phases.
    con.execute(f"COPY hourly_with_weather TO '{out}' (FORMAT PARQUET)")

    summary = con.execute(
        """
        SELECT
            COUNT(*) AS n_hourly_rows,
            SUM(weather_ok)::BIGINT AS n_weather_ok,
            SUM(NOT weather_ok)::BIGINT AS n_weather_excluded,
            SUM(CASE WHEN NOT weather_ok THEN departures ELSE 0 END)::BIGINT
                AS departures_in_excluded_hours,
            MIN(CASE WHEN weather_ok THEN hour_ts END) AS first_weather_ok_hour,
            MAX(CASE WHEN NOT weather_ok THEN hour_ts END) AS last_weather_excluded_hour,
            COUNT(DISTINCT CASE WHEN NOT weather_ok THEN hour_ts END)
                AS n_excluded_clock_hours,
            COUNT(DISTINCT CASE WHEN weather_ok THEN hour_ts END)
                AS n_ok_clock_hours
        FROM hourly_with_weather
        """
    ).fetchdf().iloc[0].to_dict()

    # Coerce timestamps to str for JSON
    for k in ("first_weather_ok_hour", "last_weather_excluded_hour"):
        summary[k] = str(summary[k]) if summary[k] is not None else None
    for k in (
        "n_hourly_rows",
        "n_weather_ok",
        "n_weather_excluded",
        "departures_in_excluded_hours",
        "n_excluded_clock_hours",
        "n_ok_clock_hours",
    ):
        summary[k] = int(summary[k]) if summary[k] is not None else 0

    weather_nulls = con.execute(
        """
        SELECT
            SUM(temp_c IS NULL)::BIGINT AS temp_nulls,
            SUM(precip_mm IS NULL)::BIGINT AS precip_nulls,
            SUM(wind_speed_kmh IS NULL)::BIGINT AS wind_nulls,
            COUNT(*) AS n
        FROM weather_hourly
        """
    ).fetchdf().iloc[0].to_dict()

    REPORTS_PHASE_B.mkdir(parents=True, exist_ok=True)
    payload = {
        "join": summary,
        "weather_table": {
            "n": int(weather_nulls["n"]),
            "temp_nulls": int(weather_nulls["temp_nulls"]),
            "precip_nulls": int(weather_nulls["precip_nulls"]),
            "wind_nulls": int(weather_nulls["wind_nulls"]),
            "source": "Open-Meteo Previous Runs *_previous_day1",
            "no_observed_substitution": True,
        },
    }
    (REPORTS_PHASE_B / "weather_join_summary.json").write_text(
        json.dumps(payload, indent=2), encoding="utf-8"
    )

    md = [
        "# Phase B — Weather join (Previous Runs `_previous_day1`)",
        "",
        "- Source: Open-Meteo Previous Runs (`temperature_2m_previous_day1`, "
        "`precipitation_previous_day1`, `wind_speed_10m_previous_day1`)",
        "- **No observed-weather substitution** for null lead-time hours",
        "",
        "## Exclusion impact (train/score rows)",
        "",
        f"- Hourly station-hour rows total: **{summary['n_hourly_rows']:,}**",
        f"- Rows with `weather_ok` (eligible for train/score): "
        f"**{summary['n_weather_ok']:,}**",
        f"- Rows excluded (`weather_ok = FALSE`): "
        f"**{summary['n_weather_excluded']:,}**",
        f"- Departures sitting in excluded hours: "
        f"**{summary['departures_in_excluded_hours']:,}**",
        f"- Distinct excluded clock hours: **{summary['n_excluded_clock_hours']}**",
        f"- Last excluded hour: **{summary['last_weather_excluded_hour']}**",
        f"- First weather-ok hour: **{summary['first_weather_ok_hour']}**",
        "",
        "Excluded hours remain in `hourly_departures` so lag/rolling features "
        "built from departures can still use them for later rows.",
        "",
    ]
    (REPORTS_PHASE_B / "weather_join_report.md").write_text(
        "\n".join(md), encoding="utf-8"
    )
    print("\n".join(md))
    return payload


def main() -> None:
    df = fetch_previous_day1()
    print(
        f"Weather rows={len(df):,} ok={int(df['weather_ok'].sum()):,} "
        f"null_hours={int((~df['weather_ok']).sum())}"
    )
    con = duckdb.connect(str(V2026_DB_PATH))
    try:
        persist_weather(df, con)
        join_hourly_weather(con)
    finally:
        con.close()


if __name__ == "__main__":
    main()
