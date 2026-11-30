"""Integration schema-contract checks against the v2026 DuckDB (if present)."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from src.v2026.paths import SPAN_END, SPAN_START, V2026_DB_PATH, V2026_STAGED
from src.v2026.schema import CANONICAL_COLUMNS

pytestmark = pytest.mark.skipif(
    not V2026_DB_PATH.exists(),
    reason="v2026 DuckDB not built yet — run python -m src.v2026.ingest",
)


def test_staged_parquet_has_canonical_columns() -> None:
    paths = sorted(V2026_STAGED.glob("*.parquet"))
    assert paths, "no staged parquet files"
    sample = pd.read_parquet(paths[0])
    assert list(sample.columns) == CANONICAL_COLUMNS
    assert pd.api.types.is_integer_dtype(sample["start_station_id"])
    assert pd.api.types.is_integer_dtype(sample["end_station_id"])


def test_trips_raw_contract() -> None:
    import duckdb

    con = duckdb.connect(str(V2026_DB_PATH), read_only=True)
    try:
        row = con.execute(
            """
            SELECT
                COUNT(*) AS n,
                SUM(start_station_id IS NULL)::BIGINT AS start_nulls,
                SUM(start_time IS NULL)::BIGINT AS time_nulls,
                MIN(start_time) AS min_t,
                MAX(start_time) AS max_t
            FROM trips_raw
            """
        ).fetchone()
        n, start_nulls, time_nulls, min_t, max_t = row
        assert n > 0
        assert start_nulls / n < 0.001
        assert time_nulls / n < 0.01
        assert pd.Timestamp(min_t) >= pd.Timestamp(SPAN_START)
        # Inclusive calendar end: trips may occur through 23:59:59 on SPAN_END.
        assert pd.Timestamp(max_t) <= pd.Timestamp(SPAN_END) + pd.Timedelta(days=1) - pd.Timedelta(
            microseconds=1
        )
    finally:
        con.close()


def test_trips_clean_subset_of_raw() -> None:
    import duckdb

    con = duckdb.connect(str(V2026_DB_PATH), read_only=True)
    try:
        n_raw, n_clean = con.execute(
            "SELECT (SELECT COUNT(*) FROM trips_raw), (SELECT COUNT(*) FROM trips_clean)"
        ).fetchone()
        assert n_clean <= n_raw
        bad = con.execute(
            """
            SELECT COUNT(*) FROM trips_clean
            WHERE trip_duration_sec < 60 OR trip_duration_sec > 24 * 3600
            """
        ).fetchone()[0]
        assert bad == 0
    finally:
        con.close()
