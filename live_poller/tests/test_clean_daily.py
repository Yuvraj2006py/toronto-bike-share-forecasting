"""Tests for clean.py, daily.py and heartbeat.py (no network, no Azure)."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import pytest

from gbfs_poller import backup, clean, daily, heartbeat

DAY = "2026-11-22"
NOW = datetime(2026, 11, 23, 12, 0, tzinfo=timezone.utc)


def _raw_row(ts: str, sid: str, bikes: int, docks: int, **kw) -> dict:
    row = {
        "poll_ts_utc": ts, "feed_last_updated": ts, "station_id": sid,
        "num_vehicles_available": bikes, "num_docks_available": docks,
        "is_renting": True, "is_returning": True, "is_installed": True, "status": None,
        "station_last_reported": ts, "vehicle_ICONIC": bikes, "vehicle_BOOST": 0,
        "vehicle_EFIT": 0, "vehicle_ASTRO": 0, "vehicle_types_json": "{}",
    }
    row.update(kw)
    return row


def _info(caps: dict[str, int]) -> pd.DataFrame:
    return pd.DataFrame({"station_id": list(caps), "capacity": list(caps.values()),
                         "name": "x", "lat": 43.6, "lon": -79.4})


def test_clean_dedupes_and_flags():
    rows = [
        _raw_row(f"{DAY}T00:00:05Z", "1", 0, 10),          # empty
        _raw_row(f"{DAY}T00:00:05Z", "1", 0, 10),          # exact duplicate
        _raw_row(f"{DAY}T00:00:40Z", "1", 1, 9),           # same minute, second poller
        _raw_row(f"{DAY}T00:00:05Z", "2", 12, 0),          # full
        _raw_row(f"{DAY}T00:01:05Z", "2", 15, 5),          # over capacity (20 > 12)
        _raw_row(f"{DAY}T00:01:05Z", "3", 2, 2, vehicle_ICONIC=1),  # type mismatch, unknown station
        _raw_row(f"{DAY}T00:02:05Z", "1", 3, 7, station_last_reported=f"{DAY}T00:00:00Z"),
        _raw_row("2026-11-23T00:00:05Z", "1", 3, 7),       # next day -> dropped
        _raw_row(f"{DAY}T00:03:05Z", "", 3, 7),            # bad key -> dropped
    ]
    out, qa = clean.clean_frame(pd.DataFrame(rows), _info({"1": 10, "2": 12}), DAY)
    assert qa["dropped_exact_duplicates"] == 1
    assert qa["dropped_same_minute_duplicates"] == 1
    assert qa["dropped_outside_day"] == 1 and qa["dropped_bad_key"] == 1
    assert len(out) == 5 and not out.duplicated(["station_id", "poll_minute_utc"]).any()
    s1 = out[out.station_id == "1"].iloc[0]
    assert s1.is_empty and not s1.is_full and s1.capacity == 10
    assert out[(out.station_id == "2")].iloc[0].is_full
    assert qa["flag_counts"]["flag_over_capacity"] == 1
    assert qa["flag_counts"]["flag_vehicle_type_mismatch"] == 1
    assert qa["flag_counts"]["flag_unknown_station"] == 1
    assert qa["flag_counts"]["flag_stale_report"] == 0  # 2 min old is fine
    assert str(out.poll_minute_utc.dt.tz) == "UTC"


def test_coverage_and_status():
    d0 = pd.Timestamp(DAY, tz="UTC")
    full = pd.Series(pd.date_range(d0, periods=1440, freq="min"))
    cov = clean.coverage(full, d0)
    assert cov["minutes_covered"] == 1440 and cov["largest_gap_min"] == 0 and cov["gaps"] == []
    holey = full[(full < d0 + pd.Timedelta(hours=10)) | (full >= d0 + pd.Timedelta(hours=11))]
    cov = clean.coverage(holey, d0)
    assert cov["largest_gap_min"] == 60 and len(cov["gaps"]) == 1
    qa = {"clean_rows": 100, "flag_counts": {}, **cov}
    assert clean.quality_status(qa) == "AMBER"
    qa = {"clean_rows": 100, "flag_counts": {}, **clean.coverage(full[:600], d0)}
    assert clean.quality_status(qa) == "RED"


def _make_raw_day(data_dir: Path, minutes: int = 3) -> Path:
    d = data_dir / "station_status" / f"date={DAY}"
    d.mkdir(parents=True)
    for m in range(minutes):
        ts = f"{DAY}T00:{m:02d}:05Z"
        p = d / f"poll_{DAY.replace('-', '')}T00{m:02d}05Z.parquet"
        pd.DataFrame([_raw_row(ts, "1", 2, 8), _raw_row(ts, "2", 0, 12)]).to_parquet(p, index=False)
        old = NOW.timestamp() - 86400
        os.utime(p, (old, old))
    info = data_dir / "station_information" / f"date={DAY}"
    info.mkdir(parents=True)
    _info({"1": 10, "2": 12}).to_parquet(info / "station_information_x.parquet", index=False)
    return d


def test_daily_without_backup_keeps_minute_files(tmp_path, monkeypatch):
    monkeypatch.delenv("GBFS_BLOB_ACCOUNT", raising=False)
    d = _make_raw_day(tmp_path)
    state = daily.run(tmp_path, now=NOW)
    assert state["last_errors"] == [] and state["latest_qa_status"] == "RED"  # 3 of 1440 minutes
    assert (d / "compacted.parquet").exists()
    assert len(list(d.glob("poll_*.parquet"))) == 3       # not deleted without backup
    assert not (d / daily.DONE_NAME).exists()
    assert (clean.clean_day_dir(tmp_path, DAY) / clean.CLEAN_NAME).exists()
    # rerun is safe (compacted file already exists -> re-verified, clean rebuilt)
    assert daily.run(tmp_path, now=NOW)["last_errors"] == []


def test_daily_with_backup_deletes_after_upload(tmp_path, monkeypatch):
    d = _make_raw_day(tmp_path)
    uploaded = []
    monkeypatch.setattr(backup, "configured", lambda: True)
    monkeypatch.setattr(backup, "upload_verified",
                        lambda p, name: uploaded.append(name) or {"blob": name})
    state = daily.run(tmp_path, now=NOW)
    assert state["last_errors"] == []
    assert any(n.startswith("raw/station_status/") for n in uploaded)
    assert any(n.endswith("clean.parquet") for n in uploaded)
    assert list(d.glob("poll_*.parquet")) == []
    assert json.loads((d / daily.DONE_NAME).read_text())["minute_files_deleted"] == 3
    assert daily.pending_days(tmp_path, NOW) == []


def test_daily_upload_failure_keeps_data(tmp_path, monkeypatch):
    d = _make_raw_day(tmp_path)
    monkeypatch.setattr(backup, "configured", lambda: True)

    def boom(p, name):
        raise backup.BackupError("network down")

    monkeypatch.setattr(backup, "upload_verified", boom)
    state = daily.run(tmp_path, now=NOW)
    assert state["last_errors"] and "last_ok_utc" not in state
    assert len(list(d.glob("poll_*.parquet"))) == 3 and not (d / daily.DONE_NAME).exists()


def test_heartbeat_reports_failures(tmp_path):
    (tmp_path / "poller_state.json").write_text(json.dumps({"last_success_utc": "2020-01-01T00:00:00Z"}))
    r = heartbeat.evaluate(tmp_path)
    assert not r["ok"] and "poller_fresh" in r["failing"]
    fresh = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    (tmp_path / "poller_state.json").write_text(json.dumps({"last_success_utc": fresh}))
    (tmp_path / daily.STATE_NAME).write_text(json.dumps(
        {"last_run_utc": fresh, "last_ok_utc": "2020-01-01T00:00:00Z", "latest_qa_status": "RED"}))
    r = heartbeat.evaluate(tmp_path)
    assert set(r["failing"]) == {"daily_job_ok", "latest_day_quality"}
    (tmp_path / daily.STATE_NAME).write_text(json.dumps(
        {"last_run_utc": fresh, "last_ok_utc": fresh, "latest_qa_status": "GREEN"}))
    assert heartbeat.evaluate(tmp_path, min_free_pct=0)["ok"]
