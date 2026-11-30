"""Unit tests for the compaction job (no network)."""

from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq
import pytest

from gbfs_poller import compact
from gbfs_poller.compact import Counts, CompactionError, compact_day, verify

NOW = datetime(2026, 11, 23, 12, 0, tzinfo=timezone.utc)
DAY = "2026-11-22"


def _make_day(data_dir: Path, day: str = DAY, polls: int = 3, stations: int = 4) -> Path:
    d = data_dir / "station_status" / f"date={day}"
    d.mkdir(parents=True)
    for i in range(polls):
        ts = f"{day}T00:0{i}:00Z"
        pd.DataFrame(
            {"poll_ts_utc": [ts] * stations, "station_id": [str(s) for s in range(stations)], "v": range(stations)}
        ).to_parquet(f := d / f"poll_{day.replace('-', '')}T00{i:02d}00Z.parquet", index=False)
        old = NOW.timestamp() - 86400
        os.utime(f, (old, old))
    return d


def test_compaction_matches_row_counts(tmp_path):
    d = _make_day(tmp_path)
    r = compact_day(tmp_path, DAY, now=NOW)
    assert r["source_rows"] == r["output_rows"] == 12
    assert r["source_distinct_keys"] == r["output_distinct_keys"] == 12
    assert pq.ParquetFile(d / "compacted.parquet").read().num_rows == 12
    assert len(list(d.glob("poll_*.parquet"))) == 3  # sources kept
    assert not (d / compact.TMP_NAME).exists()


def test_verify_fails_if_row_counts_differ():
    with pytest.raises(CompactionError, match="row count"):
        verify(Counts(10, 10), Counts(9, 9))
    with pytest.raises(CompactionError, match="distinct"):
        verify(Counts(10, 10), Counts(10, 9))


def test_row_loss_during_write_blocks_rename(tmp_path, monkeypatch):
    d = _make_day(tmp_path)
    real = compact.write_merged

    def lossy(sources, schema, out):
        real(sources[:-1], schema, out)  # silently drop one file

    monkeypatch.setattr(compact, "write_merged", lossy)
    with pytest.raises(CompactionError, match="row count"):
        compact_day(tmp_path, DAY, now=NOW)
    assert not (d / "compacted.parquet").exists()
    assert not (d / compact.TMP_NAME).exists()
    assert len(list(d.glob("poll_*.parquet"))) == 3


def test_dry_run_writes_nothing(tmp_path):
    d = _make_day(tmp_path)
    before = sorted(p.name for p in d.iterdir())
    r = compact_day(tmp_path, DAY, dry_run=True, now=NOW)
    assert r["mode"] == "dry-run" and r["verified"]
    assert sorted(p.name for p in d.iterdir()) == before


def test_refuses_today(tmp_path):
    _make_day(tmp_path, "2026-11-23")
    with pytest.raises(CompactionError, match="today"):
        compact_day(tmp_path, "2026-11-23", now=NOW)


def test_delete_sources_off_by_default_and_works_when_verified(tmp_path):
    d = _make_day(tmp_path)
    compact_day(tmp_path, DAY, delete_sources=True, now=NOW)
    assert list(d.glob("poll_*.parquet")) == []
    assert pq.ParquetFile(d / "compacted.parquet").read().num_rows == 12


def test_delete_sources_refused_when_verification_fails(tmp_path, monkeypatch):
    d = _make_day(tmp_path)
    real = compact.write_merged
    monkeypatch.setattr(compact, "write_merged", lambda s, sc, o: real(s[:-1], sc, o))
    with pytest.raises(CompactionError):
        compact_day(tmp_path, DAY, delete_sources=True, now=NOW)
    assert len(list(d.glob("poll_*.parquet"))) == 3
