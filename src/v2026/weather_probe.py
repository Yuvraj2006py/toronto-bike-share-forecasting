"""Probe Open-Meteo Previous Runs coverage for Toronto before Phase B features.

Run:
    python -m src.v2026.weather_probe
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import requests

from src.v2026.paths import REPORTS_INGESTION, SPAN_END, SPAN_START

TORONTO_LAT = 43.65
TORONTO_LON = -79.38
TIMEZONE = "America/Toronto"
BASE_URL = "https://previous-runs-api.open-meteo.com/v1/forecast"

# Variables we intend to use with _previous_day1 lead time.
BASE_VARS = ["temperature_2m", "precipitation", "wind_speed_10m"]
PREV_DAY1_VARS = [f"{v}_previous_day1" for v in BASE_VARS]
REQUEST_VARS = BASE_VARS + PREV_DAY1_VARS


def _chunk_ranges(start: date, end: date, days: int = 90) -> list[tuple[date, date]]:
    chunks: list[tuple[date, date]] = []
    cur = start
    while cur <= end:
        chunk_end = min(cur + timedelta(days=days - 1), end)
        chunks.append((cur, chunk_end))
        cur = chunk_end + timedelta(days=1)
    return chunks


def fetch_chunk(start: date, end: date) -> dict:
    params = {
        "latitude": TORONTO_LAT,
        "longitude": TORONTO_LON,
        "hourly": ",".join(REQUEST_VARS),
        "timezone": TIMEZONE,
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
    }
    resp = requests.get(BASE_URL, params=params, timeout=120)
    resp.raise_for_status()
    return resp.json()


def probe() -> Path:
    REPORTS_INGESTION.mkdir(parents=True, exist_ok=True)
    start = date.fromisoformat(SPAN_START)
    end = date.fromisoformat(SPAN_END)

    frames: list[pd.DataFrame] = []
    errors: list[dict] = []
    for a, b in _chunk_ranges(start, end, days=60):
        print(f"Fetching Previous Runs {a} → {b}")
        try:
            payload = fetch_chunk(a, b)
            hourly = payload.get("hourly") or {}
            if "time" not in hourly:
                errors.append({"start": str(a), "end": str(b), "error": "no hourly.time"})
                continue
            df = pd.DataFrame(hourly)
            df["time"] = pd.to_datetime(df["time"])
            frames.append(df)
        except Exception as exc:  # noqa: BLE001 — probe must record failures
            errors.append({"start": str(a), "end": str(b), "error": str(exc)})
            print(f"  ERROR: {exc}")

    out: dict = {
        "api": BASE_URL,
        "location": {"lat": TORONTO_LAT, "lon": TORONTO_LON, "timezone": TIMEZONE},
        "requested_span": {"start": SPAN_START, "end": SPAN_END},
        "requested_variables": REQUEST_VARS,
        "chunk_errors": errors,
    }

    if not frames:
        out["status"] = "FAILED"
        out["message"] = "No weather chunks returned"
        path = REPORTS_INGESTION / "weather_previous_day1_coverage.json"
        path.write_text(json.dumps(out, indent=2), encoding="utf-8")
        _write_weather_md(out, None)
        return path

    all_df = pd.concat(frames, ignore_index=True).drop_duplicates(subset=["time"])
    all_df = all_df.sort_values("time")
    expected_hours = pd.date_range(
        f"{SPAN_START} 00:00", f"{SPAN_END} 23:00", freq="h"
    )
    got = set(all_df["time"])
    missing_hours = [t for t in expected_hours if t not in got]

    var_nulls = {}
    for col in REQUEST_VARS:
        if col not in all_df.columns:
            var_nulls[col] = {"present": False, "null_count": None, "null_rate": None}
        else:
            nulls = int(all_df[col].isna().sum())
            var_nulls[col] = {
                "present": True,
                "null_count": nulls,
                "null_rate": nulls / len(all_df) if len(all_df) else None,
            }

    out.update(
        {
            "status": "OK" if not errors and not missing_hours else "GAPS",
            "n_hours_returned": int(len(all_df)),
            "n_hours_expected": int(len(expected_hours)),
            "n_missing_hours": len(missing_hours),
            "missing_hour_examples": [str(t) for t in missing_hours[:24]],
            "min_time": str(all_df["time"].min()),
            "max_time": str(all_df["time"].max()),
            "variables": var_nulls,
        }
    )
    path = REPORTS_INGESTION / "weather_previous_day1_coverage.json"
    path.write_text(json.dumps(out, indent=2), encoding="utf-8")
    _write_weather_md(out, all_df)
    print(f"Wrote {path}")
    return path


def _write_weather_md(out: dict, df: pd.DataFrame | None) -> None:
    lines = [
        "# Weather coverage probe — Open-Meteo Previous Runs (`_previous_day1`)",
        "",
        f"- API: `{out['api']}`",
        f"- Location: Toronto ({out['location']['lat']}, {out['location']['lon']}), "
        f"{out['location']['timezone']}",
        f"- Requested span: {out['requested_span']['start']} → "
        f"{out['requested_span']['end']}",
        f"- Status: **{out.get('status')}**",
        "",
        "## Variables",
        "",
    ]
    for name, info in (out.get("variables") or {}).items():
        lines.append(
            f"- `{name}`: present={info.get('present')}, "
            f"nulls={info.get('null_count')}, null_rate={info.get('null_rate')}"
        )
    lines += [
        "",
        "## Gaps",
        "",
        f"- Chunk errors: `{out.get('chunk_errors')}`",
        f"- Missing hours: {out.get('n_missing_hours')} "
        f"(of {out.get('n_hours_expected')} expected)",
        f"- Examples: `{out.get('missing_hour_examples')}`",
        "",
        f"- Returned range: {out.get('min_time')} → {out.get('max_time')}",
        "",
    ]
    if df is not None and not df.empty:
        lines.append(f"- Rows returned: {len(df):,}")
    path = REPORTS_INGESTION / "weather_previous_day1_coverage.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    probe()


if __name__ == "__main__":
    main()
