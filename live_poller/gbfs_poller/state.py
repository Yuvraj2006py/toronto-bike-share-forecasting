"""Persisted poller state for health checks and gap tracking."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def state_path(data_dir: Path) -> Path:
    return data_dir / "poller_state.json"


def load_state(data_dir: Path) -> dict[str, Any]:
    path = state_path(data_dir)
    if not path.exists():
        return {
            "last_success_utc": None,
            "last_attempt_utc": None,
            "last_error": None,
            "consecutive_failures": 0,
            "success_count_total": 0,
            "failure_count_total": 0,
            "rows_today": 0,
            "rows_today_date": None,
            "largest_gap_seconds": 0.0,
            "last_status_path": None,
            "last_information_path": None,
            "last_information_utc": None,
            "feed_urls": {},
        }
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save_state(data_dir: Path, state: dict[str, Any]) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    path = state_path(data_dir)
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2, sort_keys=True)
        f.write("\n")
    tmp.replace(path)


def record_success(
    state: dict[str, Any],
    *,
    poll_ts_utc: datetime,
    n_rows: int,
    status_path: str,
) -> dict[str, Any]:
    now = poll_ts_utc.astimezone(timezone.utc)
    day = now.strftime("%Y-%m-%d")
    prev = state.get("last_success_utc")
    if prev:
        try:
            prev_dt = datetime.fromisoformat(prev.replace("Z", "+00:00"))
            gap = (now - prev_dt).total_seconds()
            state["largest_gap_seconds"] = max(float(state.get("largest_gap_seconds") or 0), gap)
        except ValueError:
            pass
    if state.get("rows_today_date") != day:
        state["rows_today"] = 0
        state["rows_today_date"] = day
    state["rows_today"] = int(state.get("rows_today") or 0) + n_rows
    state["last_success_utc"] = _iso_z(now)
    state["last_attempt_utc"] = _iso_z(now)
    state["last_error"] = None
    state["consecutive_failures"] = 0
    state["success_count_total"] = int(state.get("success_count_total") or 0) + 1
    state["last_status_path"] = status_path
    return state


def record_failure(state: dict[str, Any], *, when: datetime, error: str) -> dict[str, Any]:
    now = when.astimezone(timezone.utc)
    state["last_attempt_utc"] = _iso_z(now)
    state["last_error"] = error[:2000]
    state["consecutive_failures"] = int(state.get("consecutive_failures") or 0) + 1
    state["failure_count_total"] = int(state.get("failure_count_total") or 0) + 1
    return state


def _iso_z(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
