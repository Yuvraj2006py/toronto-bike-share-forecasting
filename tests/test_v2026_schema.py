"""Schema-contract tests for v2026 header adapter + timestamp parsing."""

from __future__ import annotations

import pandas as pd
import pytest

from src.v2026.schema import (
    CANONICAL_COLUMNS,
    MAX_PARSE_NULL_RATE,
    normalize_frame,
    parse_timestamps,
    rename_headers,
)


def test_rename_headers_underscore_zip_style() -> None:
    cols = [
        "Trip_Id",
        "Trip_Duration",
        "Start_Station_Id",
        "Start_Time",
        "Start_Station_Name",
        "End_Station_Id",
        "End_Time",
        "End_Station_Name",
        "Bike_Id",
        "User_Type",
        "Bike_Model",
    ]
    mapped = rename_headers(cols)
    assert mapped["Trip_Id"] == "trip_id"
    assert mapped["Trip_Duration"] == "trip_duration_sec"
    assert mapped["End_Station_Id"] == "end_station_id"


def test_rename_headers_spaced_poc_style() -> None:
    cols = [
        "Trip Id",
        "Trip  Duration",
        "Start Station Id",
        "Start Time",
        "End Station Id",
        "End Time",
        "User Type",
    ]
    mapped = rename_headers(cols)
    assert mapped["Trip  Duration"] == "trip_duration_sec"
    assert mapped["Start Station Id"] == "start_station_id"


def test_parse_iso_and_mmdd() -> None:
    iso = parse_timestamps(pd.Series(["2026-01-01 00:00:26", "2025-06-01 12:30:00"]))
    assert iso.iloc[0] == pd.Timestamp("2026-01-01 00:00:26")
    assert iso.iloc[1] == pd.Timestamp("2025-06-01 12:30:00")

    mmdd = parse_timestamps(pd.Series(["01/13/2024 08:05", "09/30/2024 23:59"]))
    assert mmdd.iloc[0] == pd.Timestamp("2024-01-13 08:05:00")
    assert mmdd.iloc[1] == pd.Timestamp("2024-09-30 23:59:00")


def test_normalize_float_end_station_id() -> None:
    raw = pd.DataFrame(
        {
            "Trip_Id": [1],
            "Trip_Duration": [120],
            "Start_Station_Id": [7719],
            "Start_Time": ["2026-01-01 00:00:26"],
            "Start_Station_Name": ["A"],
            "End_Station_Id": [7037.0],
            "End_Time": ["2026-01-01 00:04:34"],
            "End_Station_Name": ["B"],
            "Bike_Id": [122],
            "User_Type": ["Member"],
            "Bike_Model": ["ICONIC"],
        }
    )
    out = normalize_frame(raw, "sample.csv", 2026)
    assert list(out.columns) == CANONICAL_COLUMNS
    assert out.loc[0, "end_station_id"] == 7037
    assert pd.api.types.is_integer_dtype(out["end_station_id"])
    assert out.loc[0, "start_time"] == pd.Timestamp("2026-01-01 00:00:26")


def test_normalize_rejects_high_parse_null_rate() -> None:
    raw = pd.DataFrame(
        {
            "Trip_Id": [1, 2],
            "Trip_Duration": [120, 120],
            "Start_Station_Id": [1, 2],
            "Start_Time": ["not-a-date", "also-bad"],
            "Start_Station_Name": ["A", "B"],
            "End_Station_Id": [3, 4],
            "End_Time": ["not-a-date", "also-bad"],
            "End_Station_Name": ["C", "D"],
            "Bike_Id": [1, 2],
            "User_Type": ["Member", "Casual"],
            "Bike_Model": ["ICONIC", "ICONIC"],
        }
    )
    with pytest.raises(ValueError, match="parse null rate"):
        normalize_frame(raw, "bad.csv", 2026)


def test_max_parse_null_rate_is_one_percent() -> None:
    assert MAX_PARSE_NULL_RATE == 0.01
