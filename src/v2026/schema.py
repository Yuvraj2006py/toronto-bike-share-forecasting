"""Header aliases + timestamp parsing for multi-year Bike Share CSVs.

Do not assume FEASIBILITY headers forever — aliases cover the layouts we
probed from the official 2024/2025/2026 ZIPs and the older monthly 2024 files.
"""

from __future__ import annotations

import re

import pandas as pd

from src.v2026.user_type import canonicalize_user_type

# Raw header → canonical name. Covers spaced City headers and underscore ZIPs.
HEADER_ALIASES: dict[str, str] = {
    # 2024 monthly POC style
    "Trip Id": "trip_id",
    "Trip  Duration": "trip_duration_sec",
    "Start Station Id": "start_station_id",
    "Start Time": "start_time_raw",
    "Start Station Name": "start_station_name",
    "End Station Id": "end_station_id",
    "End Time": "end_time_raw",
    "End Station Name": "end_station_name",
    "Bike Id": "bike_id",
    "User Type": "user_type",
    "Model": "bike_model",
    # Official ZIP style (2024_full / 2025 / 2026)
    "Trip_Id": "trip_id",
    "Trip_Duration": "trip_duration_sec",
    "Start_Station_Id": "start_station_id",
    "Start_Time": "start_time_raw",
    "Start_Station_Name": "start_station_name",
    "End_Station_Id": "end_station_id",
    "End_Time": "end_time_raw",
    "End_Station_Name": "end_station_name",
    "Bike_Id": "bike_id",
    "User_Type": "user_type",
    "Bike_Model": "bike_model",
}

CANONICAL_COLUMNS = [
    "trip_id",
    "trip_duration_sec",
    "start_station_id",
    "start_time",
    "start_station_name",
    "end_station_id",
    "end_time",
    "end_station_name",
    "bike_id",
    "user_type",
    "bike_model",
    "source_file",
    "source_year",
]

REQUIRED_RAW_CANONICAL = [
    "trip_id",
    "trip_duration_sec",
    "start_station_id",
    "start_time_raw",
    "end_station_id",
    "end_time_raw",
    "user_type",
]

# Fail a file if more than this share of timestamps fail to parse.
MAX_PARSE_NULL_RATE = 0.01

_MMDD_RE = re.compile(
    r"^\s*(?P<month>\d{1,2})/(?P<day>\d{1,2})/(?P<year>\d{4})\s+"
    r"(?P<hour>\d{1,2}):(?P<minute>\d{2})(?::(?P<second>\d{2}))?\s*$"
)
_ISO_RE = re.compile(
    r"^\s*(?P<year>\d{4})-(?P<month>\d{2})-(?P<day>\d{2})[ T]"
    r"(?P<hour>\d{1,2}):(?P<minute>\d{2})(?::(?P<second>\d{2}))?"
)


def rename_headers(columns: list[str] | pd.Index) -> dict[str, str]:
    """Map present raw headers to canonical names; ignore unknown extras."""
    return {c: HEADER_ALIASES[c] for c in columns if c in HEADER_ALIASES}


def parse_timestamps(series: pd.Series) -> pd.Series:
    """Parse MM/DD/YYYY or ISO timestamps; coerce failures to NaT."""
    as_str = series.astype(str)
    # Prefer ISO when the majority looks ISO (annual ZIP files).
    iso_hits = as_str.str.match(_ISO_RE.pattern, na=False).mean()
    mmdd_hits = as_str.str.match(_MMDD_RE.pattern, na=False).mean()

    if iso_hits >= mmdd_hits and iso_hits > 0:
        parts = as_str.str.extract(_ISO_RE)
    elif mmdd_hits > 0:
        parts = as_str.str.extract(_MMDD_RE)
    else:
        # Fallback: let pandas try both styles.
        return pd.to_datetime(as_str, errors="coerce")

    if "second" not in parts.columns:
        parts["second"] = "0"
    seconds = parts["second"].fillna("0").astype(str)
    return pd.to_datetime(
        {
            "year": parts["year"],
            "month": parts["month"],
            "day": parts["day"],
            "hour": parts["hour"],
            "minute": parts["minute"],
            "second": seconds,
        },
        errors="coerce",
    )


def normalize_frame(df: pd.DataFrame, source_file: str, source_year: int) -> pd.DataFrame:
    """Rename, cast, parse timestamps → canonical schema."""
    rename = rename_headers(df.columns)
    missing = [c for c in REQUIRED_RAW_CANONICAL if c not in rename.values()]
    if missing:
        raise ValueError(
            f"{source_file}: missing required columns after alias map: {missing}; "
            f"raw headers={list(df.columns)}"
        )

    out = df.rename(columns=rename).copy()
    if "bike_model" not in out.columns:
        out["bike_model"] = ""
    if "start_station_name" not in out.columns:
        out["start_station_name"] = ""
    if "end_station_name" not in out.columns:
        out["end_station_name"] = ""
    if "bike_id" not in out.columns:
        out["bike_id"] = pd.NA

    out["trip_id"] = pd.to_numeric(out["trip_id"], errors="coerce").astype("Int64")
    out["trip_duration_sec"] = pd.to_numeric(
        out["trip_duration_sec"], errors="coerce"
    ).astype("Int64")
    out["start_station_id"] = pd.to_numeric(
        out["start_station_id"], errors="coerce"
    ).astype("Int64")
    out["end_station_id"] = pd.to_numeric(
        out["end_station_id"], errors="coerce"
    ).astype("Int64")
    out["bike_id"] = pd.to_numeric(out["bike_id"], errors="coerce").astype("Int64")
    out["bike_model"] = out["bike_model"].fillna("").astype(str)
    out["user_type"] = out["user_type"].map(canonicalize_user_type).astype("string")
    out["start_station_name"] = out["start_station_name"].fillna("").astype(str)
    out["end_station_name"] = out["end_station_name"].fillna("").astype(str)

    out["start_time"] = parse_timestamps(out["start_time_raw"])
    out["end_time"] = parse_timestamps(out["end_time_raw"])

    n = len(out)
    if n:
        start_null_rate = float(out["start_time"].isna().mean())
        if start_null_rate > MAX_PARSE_NULL_RATE:
            raise ValueError(
                f"{source_file}: start_time parse null rate {start_null_rate:.2%} "
                f"> {MAX_PARSE_NULL_RATE:.0%}"
            )

    out["source_file"] = source_file
    out["source_year"] = source_year
    return out[CANONICAL_COLUMNS]
