"""Parquet writers for station_status snapshots and station_information dumps."""

from __future__ import annotations

import os

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

KNOWN_VEHICLE_TYPES = ("ICONIC", "BOOST", "EFIT", "ASTRO")


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def date_partition(ts: datetime) -> str:
    return ts.astimezone(timezone.utc).strftime("%Y-%m-%d")


def status_rows(
    payload: dict[str, Any],
    *,
    poll_ts_utc: datetime,
) -> list[dict[str, Any]]:
    """Flatten GBFS v3 station_status into one dict per station."""
    feed_last_updated = payload.get("last_updated")
    stations = payload.get("data", {}).get("stations") or []
    rows: list[dict[str, Any]] = []
    for st in stations:
        type_counts: dict[str, int] = {vt: 0 for vt in KNOWN_VEHICLE_TYPES}
        extras: dict[str, int] = {}
        for item in st.get("vehicle_types_available") or []:
            vt = str(item.get("vehicle_type_id", ""))
            count = item.get("count")
            try:
                n = int(count)
            except (TypeError, ValueError):
                continue
            if vt in type_counts:
                type_counts[vt] = n
            elif vt:
                extras[vt] = n
        row: dict[str, Any] = {
            "poll_ts_utc": poll_ts_utc.isoformat().replace("+00:00", "Z"),
            "feed_last_updated": feed_last_updated,
            "station_id": str(st.get("station_id", "")),
            "num_vehicles_available": _maybe_int(st.get("num_vehicles_available")),
            "num_docks_available": _maybe_int(st.get("num_docks_available")),
            "is_renting": _maybe_bool(st.get("is_renting")),
            "is_returning": _maybe_bool(st.get("is_returning")),
            "is_installed": _maybe_bool(st.get("is_installed")),
            # GBFS v3 Toronto feed currently omits `status` (verified 2026-11-22).
            "status": st.get("status"),
            "station_last_reported": st.get("last_reported"),
        }
        for vt, n in type_counts.items():
            row[f"vehicle_{vt}"] = n
        row["vehicle_types_json"] = json.dumps(
            {**type_counts, **extras}, separators=(",", ":"), sort_keys=True
        )
        rows.append(row)
    return rows


def information_rows(
    payload: dict[str, Any],
    *,
    poll_ts_utc: datetime,
) -> list[dict[str, Any]]:
    feed_last_updated = payload.get("last_updated")
    stations = payload.get("data", {}).get("stations") or []
    rows: list[dict[str, Any]] = []
    for st in stations:
        rows.append(
            {
                "poll_ts_utc": poll_ts_utc.isoformat().replace("+00:00", "Z"),
                "feed_last_updated": feed_last_updated,
                "station_id": str(st.get("station_id", "")),
                "name": st.get("name"),
                "lat": st.get("lat"),
                "lon": st.get("lon"),
                "capacity": _maybe_int(st.get("capacity")),
                "address": st.get("address"),
                "external_id": st.get("external_id"),
                "is_charging_station": _maybe_bool(st.get("is_charging_station")),
                "is_virtual_station": _maybe_bool(st.get("is_virtual_station")),
                "short_name": st.get("short_name"),
                "raw_json": json.dumps(st, separators=(",", ":"), sort_keys=True),
            }
        )
    return rows


def _write_parquet_atomic(df: pd.DataFrame, path: Path) -> None:
    """Write to a hidden temp file, then rename it into place: a reader (the API reads the newest
    poll every minute) sees the old file or the whole new one, never half of one. The temp name
    doesn't match the readers' `poll_*.parquet` pattern."""
    tmp = path.with_name(f".{path.name}.tmp")
    df.to_parquet(tmp, index=False)
    os.replace(tmp, path)


def write_status_snapshot(data_dir: Path, rows: list[dict[str, Any]], poll_ts_utc: datetime) -> Path:
    if not rows:
        raise ValueError("refusing to write empty station_status snapshot")
    day = date_partition(poll_ts_utc)
    out_dir = data_dir / "station_status" / f"date={day}"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = poll_ts_utc.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = out_dir / f"poll_{stamp}.parquet"
    _write_parquet_atomic(pd.DataFrame(rows), path)
    return path


def write_information_snapshot(
    data_dir: Path, rows: list[dict[str, Any]], poll_ts_utc: datetime
) -> Path:
    if not rows:
        raise ValueError("refusing to write empty station_information snapshot")
    day = date_partition(poll_ts_utc)
    out_dir = data_dir / "station_information" / f"date={day}"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = poll_ts_utc.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = out_dir / f"station_information_{stamp}.parquet"
    _write_parquet_atomic(pd.DataFrame(rows), path)
    return path


def _maybe_int(value: Any) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _maybe_bool(value: Any) -> bool | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    return bool(value)
