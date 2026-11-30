"""Health check: last success, rows today, largest gap."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from gbfs_poller.state import load_state, state_path


def compute_health(data_dir: Path, *, stale_after_sec: float = 180.0) -> dict:
    state = load_state(data_dir)
    now = datetime.now(timezone.utc)
    last_success = state.get("last_success_utc")
    age_sec = None
    if last_success:
        try:
            last_dt = datetime.fromisoformat(str(last_success).replace("Z", "+00:00"))
            age_sec = (now - last_dt).total_seconds()
        except ValueError:
            age_sec = None

    today = now.strftime("%Y-%m-%d")
    rows_today = int(state.get("rows_today") or 0) if state.get("rows_today_date") == today else 0

    # Also count parquet files on disk for today (authoritative row count if state reset)
    status_dir = data_dir / "station_status" / f"date={today}"
    files_today = sorted(status_dir.glob("poll_*.parquet")) if status_dir.exists() else []

    ok = age_sec is not None and age_sec <= stale_after_sec and not state.get("last_error")
    # If last_error is set but we also succeeded recently, prefer success age
    if age_sec is not None and age_sec <= stale_after_sec:
        ok = True

    return {
        "ok": ok,
        "checked_at_utc": now.isoformat().replace("+00:00", "Z"),
        "last_success_utc": last_success,
        "seconds_since_success": age_sec,
        "stale_after_sec": stale_after_sec,
        "rows_today": rows_today,
        "rows_today_date": state.get("rows_today_date"),
        "snapshot_files_today": len(files_today),
        "largest_gap_seconds": state.get("largest_gap_seconds"),
        "consecutive_failures": state.get("consecutive_failures"),
        "last_error": state.get("last_error"),
        "last_status_path": state.get("last_status_path"),
        "last_information_utc": state.get("last_information_utc"),
        "state_file": str(state_path(data_dir)),
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="GBFS poller health check")
    p.add_argument("--data-dir", type=Path, default=Path("data/live"))
    p.add_argument("--stale-after-sec", type=float, default=180.0)
    p.add_argument("--json", action="store_true", help="Print machine-readable JSON")
    args = p.parse_args(argv)

    data_dir = args.data_dir.resolve()
    report = compute_health(data_dir, stale_after_sec=args.stale_after_sec)

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print("GBFS poller health")
        print(f"  ok:                    {report['ok']}")
        print(f"  last_success_utc:      {report['last_success_utc']}")
        print(f"  seconds_since_success: {report['seconds_since_success']}")
        print(f"  rows_today:            {report['rows_today']}")
        print(f"  snapshot_files_today:  {report['snapshot_files_today']}")
        print(f"  largest_gap_seconds:   {report['largest_gap_seconds']}")
        print(f"  consecutive_failures:  {report['consecutive_failures']}")
        print(f"  last_error:            {report['last_error']}")
        print(f"  last_information_utc:  {report['last_information_utc']}")

    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
