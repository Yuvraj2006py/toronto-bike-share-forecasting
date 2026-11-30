"""Build the CLEAN station_status table for one completed UTC day, plus a data-quality report.

Raw poll files are never modified here. The clean table is what analysis should read:

  * one row per (station_id, poll_minute_utc) — duplicate polls (retries, two pollers) collapsed
  * real UTC timestamps instead of ISO strings
  * capacity joined from the newest station_information snapshot on or before the day
  * derived state flags: is_operational, is_empty, is_full
  * data-quality flags (rows are kept and flagged, never silently dropped):
      flag_negative_counts, flag_vehicle_type_mismatch, flag_over_capacity,
      flag_unknown_station, flag_stale_report (station hasn't reported for > 30 min)

Usage (from live_poller/):
    python -m gbfs_poller.clean --data-dir ../data/live --date 2026-11-29
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

VEHICLE_COLS = ("vehicle_ICONIC", "vehicle_BOOST", "vehicle_EFIT", "vehicle_ASTRO")
RAW_COLS = (
    "poll_ts_utc", "feed_last_updated", "station_id", "num_vehicles_available", "num_docks_available",
    "is_renting", "is_returning", "is_installed", "station_last_reported", *VEHICLE_COLS,
)
STALE_REPORT_SEC = 30 * 60
GAP_REPORT_MIN = 5  # gaps longer than this are listed in the QA report
MINUTES_PER_DAY = 1440
CLEAN_NAME = "clean.parquet"
QA_NAME = "qa.json"


class CleanError(RuntimeError):
    pass


def raw_day_dir(data_dir: Path, day: str) -> Path:
    return data_dir / "station_status" / f"date={day}"


def clean_day_dir(data_dir: Path, day: str) -> Path:
    return data_dir / "clean" / "station_status" / f"date={day}"


def read_raw_day(data_dir: Path, day: str) -> pd.DataFrame:
    """Read a day's raw rows from the compacted file if present, else the minute files."""
    d = raw_day_dir(data_dir, day)
    compacted = d / "compacted.parquet"
    files = [compacted] if compacted.exists() else sorted(d.glob("poll_*.parquet"))
    if not files:
        raise CleanError(f"no raw station_status files for {day} in {d}")
    # Read only the columns the clean table uses (skips vehicle_types_json, a long string per row).
    import pyarrow.parquet as pq

    present = set(pq.ParquetFile(files[0]).schema_arrow.names)
    cols = [c for c in RAW_COLS if c in present]
    frames = [pd.read_parquet(p, columns=cols) for p in files]
    df = pd.concat(frames, ignore_index=True)
    df["station_id"] = df["station_id"].astype(str).str.strip().astype("category")
    return df


def latest_station_info(data_dir: Path, day: str) -> pd.DataFrame | None:
    """Newest station_information snapshot dated on or before `day` (falls back to any snapshot)."""
    root = data_dir / "station_information"
    files = sorted(root.glob("date=*/station_information_*.parquet"))
    if not files:
        return None
    on_or_before = [p for p in files if p.parent.name[5:] <= day]
    path = (on_or_before or files)[-1]
    info = pd.read_parquet(path, columns=["station_id", "capacity", "name", "lat", "lon"])
    info["station_id"] = info["station_id"].astype(str).str.strip()
    return info.drop_duplicates("station_id", keep="last")


def _to_utc(s: pd.Series) -> pd.Series:
    return pd.to_datetime(s, utc=True, errors="coerce", format="ISO8601")


def clean_frame(raw: pd.DataFrame, info: pd.DataFrame | None, day: str) -> tuple[pd.DataFrame, dict]:
    """Pure transformation: raw rows for one day -> (clean rows, QA counts)."""
    qa: dict = {"day": day, "raw_rows": int(len(raw))}
    df = raw  # not copied: callers pass a frame they no longer need (keeps memory low)
    if not isinstance(df["station_id"].dtype, pd.CategoricalDtype):
        df["station_id"] = df["station_id"].astype(str).str.strip().astype("category")
    df["poll_ts_utc"] = _to_utc(df["poll_ts_utc"])
    bad_key = df["station_id"].isin(["", "None", "nan"]) | df["poll_ts_utc"].isna()
    qa["dropped_bad_key"] = int(bad_key.sum())
    df = df.loc[~bad_key]

    # Keep only rows that belong to this UTC day (defensive; poller partitions by poll time).
    d0 = pd.Timestamp(day, tz="UTC")
    in_day = (df["poll_ts_utc"] >= d0) & (df["poll_ts_utc"] < d0 + pd.Timedelta(days=1))
    qa["dropped_outside_day"] = int((~in_day).sum())
    df = df.loc[in_day]

    df = df.sort_values(["poll_ts_utc", "station_id"])
    n0 = len(df)
    df = df.drop_duplicates(["station_id", "poll_ts_utc"], keep="first")
    qa["dropped_exact_duplicates"] = int(n0 - len(df))

    df["poll_minute_utc"] = df["poll_ts_utc"].dt.floor("min")
    n1 = len(df)
    df = df.drop_duplicates(["station_id", "poll_minute_utc"], keep="first")
    qa["dropped_same_minute_duplicates"] = int(n1 - len(df))

    out = pd.DataFrame(
        {
            "poll_minute_utc": df["poll_minute_utc"],
            "poll_ts_utc": df["poll_ts_utc"],
            "feed_last_updated_utc": _to_utc(df["feed_last_updated"]),
            "station_id": df["station_id"],
            "num_bikes": pd.to_numeric(df["num_vehicles_available"], errors="coerce").astype("Int16"),
            "num_docks": pd.to_numeric(df["num_docks_available"], errors="coerce").astype("Int16"),
        }
    )
    for c in VEHICLE_COLS:
        out[c.replace("vehicle_", "bikes_")] = (
            pd.to_numeric(df[c], errors="coerce").astype("Int16") if c in df else pd.array([pd.NA] * len(df), "Int16")
        )
    for c in ("is_installed", "is_renting", "is_returning"):
        out[c] = df[c].astype("boolean")
    out["station_last_reported_utc"] = _to_utc(df["station_last_reported"])
    out["report_age_sec"] = (out["poll_ts_utc"] - out["station_last_reported_utc"]).dt.total_seconds()

    if info is not None:
        out = out.merge(info[["station_id", "capacity"]], on="station_id", how="left")
    else:
        out["capacity"] = np.nan
    out["capacity"] = out["capacity"].astype("Int16")

    bikes, docks = out["num_bikes"], out["num_docks"]
    out["is_operational"] = (out["is_installed"] & out["is_renting"] & out["is_returning"]).fillna(False)
    out["is_empty"] = (out["is_operational"] & (bikes == 0)).fillna(False)
    out["is_full"] = (out["is_operational"] & (docks == 0)).fillna(False)

    type_sum = sum(out[c.replace("vehicle_", "bikes_")].fillna(0) for c in VEHICLE_COLS)
    out["flag_negative_counts"] = ((bikes < 0) | (docks < 0)).fillna(False)
    out["flag_vehicle_type_mismatch"] = (type_sum != bikes).fillna(False)
    out["flag_over_capacity"] = ((bikes + docks) > out["capacity"]).fillna(False)
    out["flag_unknown_station"] = out["capacity"].isna()
    out["flag_stale_report"] = (out["report_age_sec"] > STALE_REPORT_SEC).fillna(False)
    out = out.sort_values(["poll_minute_utc", "station_id"]).reset_index(drop=True)

    flags = [c for c in out.columns if c.startswith("flag_")]
    qa["clean_rows"] = int(len(out))
    qa["stations"] = int(out["station_id"].nunique())
    qa["flag_counts"] = {c: int(out[c].sum()) for c in flags}
    qa["empty_station_minutes"] = int(out["is_empty"].sum())
    qa["full_station_minutes"] = int(out["is_full"].sum())
    qa["not_operational_station_minutes"] = int((~out["is_operational"]).sum())
    qa.update(coverage(out["poll_minute_utc"], d0))
    qa["status"] = quality_status(qa)
    return out, qa


def coverage(minutes: pd.Series, d0: pd.Timestamp) -> dict:
    """How many of the day's 1440 minutes have a poll, and where the gaps are."""
    got = pd.DatetimeIndex(minutes.unique()).sort_values()
    if len(got) == 0:
        return {"minutes_covered": 0, "coverage_pct": 0.0, "largest_gap_min": MINUTES_PER_DAY, "gaps": []}
    edges = pd.DatetimeIndex([d0 - pd.Timedelta(minutes=1)]).append(got).append(
        pd.DatetimeIndex([d0 + pd.Timedelta(days=1)])
    )
    steps = (edges[1:] - edges[:-1]).total_seconds() / 60 - 1  # missing minutes between polls
    gaps = [
        {"after_utc": edges[i].isoformat(), "missing_min": int(m)}
        for i, m in enumerate(steps)
        if m > GAP_REPORT_MIN
    ]
    return {
        "minutes_covered": int(len(got)),
        "coverage_pct": round(100 * len(got) / MINUTES_PER_DAY, 2),
        "largest_gap_min": int(max(steps.max(), 0)),
        "gaps": gaps,
    }


def quality_status(qa: dict) -> str:
    """GREEN = analysis-ready; AMBER = usable with gaps; RED = do not trust without review."""
    flags = qa.get("flag_counts", {})
    rows = max(qa.get("clean_rows", 0), 1)
    structural = flags.get("flag_negative_counts", 0) + flags.get("flag_vehicle_type_mismatch", 0)
    if qa.get("clean_rows", 0) == 0 or qa["coverage_pct"] < 50 or structural / rows > 0.01:
        return "RED"
    if qa["coverage_pct"] < 95 or qa["largest_gap_min"] > 30:
        return "AMBER"
    return "GREEN"


def check_completed(day: str, now: datetime | None = None) -> None:
    now = now or datetime.now(timezone.utc)
    if date.fromisoformat(day) >= now.date():
        raise CleanError(f"refusing: {day} is today or in the future (UTC)")


def clean_day(data_dir: Path, day: str, *, now: datetime | None = None, overwrite: bool = False) -> dict:
    check_completed(day, now)
    out_dir = clean_day_dir(data_dir, day)
    final = out_dir / CLEAN_NAME
    if final.exists() and not overwrite:
        raise CleanError(f"refusing: {final} already exists (use --overwrite)")
    raw = read_raw_day(data_dir, day)
    clean, qa = clean_frame(raw, latest_station_info(data_dir, day), day)
    out_dir.mkdir(parents=True, exist_ok=True)
    tmp = out_dir / f".{CLEAN_NAME}.tmp"
    clean.to_parquet(tmp, index=False)
    if pd.read_parquet(tmp, columns=["station_id"]).shape[0] != len(clean):
        tmp.unlink()
        raise CleanError("clean file verification failed (row count)")
    os.replace(tmp, final)
    qa["clean_path"] = str(final)
    qa["clean_bytes"] = final.stat().st_size
    qa["built_at_utc"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    (out_dir / QA_NAME).write_text(json.dumps(qa, indent=2), encoding="utf-8")
    return qa


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--data-dir", type=Path, required=True)
    ap.add_argument("--date", help="UTC day YYYY-MM-DD (default: yesterday UTC)")
    ap.add_argument("--overwrite", action="store_true")
    args = ap.parse_args(argv)
    day = args.date or (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()
    try:
        qa = clean_day(args.data_dir, day, overwrite=args.overwrite)
    except CleanError as e:
        print(f"RED: {e}", file=sys.stderr)
        return 1
    print(json.dumps({k: v for k, v in qa.items() if k != "gaps"}, indent=2))
    return 0 if qa["status"] != "RED" else 2


if __name__ == "__main__":
    raise SystemExit(main())
