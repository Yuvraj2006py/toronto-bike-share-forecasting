"""Nightly job: for every completed UTC day not yet processed —

  1. compact the minute poll files into one verified raw file   (gbfs_poller.compact)
  2. build the clean table + QA report                           (gbfs_poller.clean)
  3. back up raw, clean, QA and station_information to Blob      (gbfs_poller.backup)
  4. only after verified upload: delete the minute files, mark the day _DONE.json

Without backup configured it still compacts and cleans but never deletes minute files.
Writes <data-dir>/daily_state.json, which the heartbeat checks.

Usage (from live_poller/):
    python -m gbfs_poller.daily --data-dir /var/lib/bike-share-gbfs/live
    python -m gbfs_poller.daily --data-dir ... --date 2026-11-29     # one day only
"""

from __future__ import annotations

import argparse
import json
import sys
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path

from gbfs_poller import backup, clean, compact

DONE_NAME = "_DONE.json"
STATE_NAME = "daily_state.json"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def pending_days(data_dir: Path, now: datetime | None = None) -> list[str]:
    today = (now or _now()).date().isoformat()
    root = data_dir / "station_status"
    days = []
    for d in sorted(root.glob("date=*")):
        day = d.name[5:]
        if day < today and not (d / DONE_NAME).exists():
            days.append(day)
    return days


def process_day(data_dir: Path, day: str, *, now: datetime | None = None) -> dict:
    raw_dir = compact.day_dir(data_dir, day)
    out: dict = {"day": day}
    final = raw_dir / compact.FINAL_NAME
    if not final.exists():
        out["compact"] = compact.compact_day(data_dir, day, now=now)
    sources = compact.list_sources(raw_dir)
    if sources:  # re-verify compacted file against whatever minute files remain
        src_counts, _ = compact.count_sources(sources)
        compact.verify(src_counts, compact.count_output(final))

    qa = clean.clean_day(data_dir, day, now=now, overwrite=True)
    out["qa_status"] = qa["status"]
    out["coverage_pct"] = qa["coverage_pct"]
    out["clean_rows"] = qa["clean_rows"]

    if not backup.configured():
        out["backup"] = "skipped (GBFS_BLOB_ACCOUNT not set); minute files kept"
        return out

    cdir = clean.clean_day_dir(data_dir, day)
    uploads = [
        (final, f"raw/station_status/date={day}/{compact.FINAL_NAME}"),
        (cdir / clean.CLEAN_NAME, f"clean/station_status/date={day}/{clean.CLEAN_NAME}"),
        (cdir / clean.QA_NAME, f"clean/station_status/date={day}/{clean.QA_NAME}"),
    ]
    info_dir = data_dir / "station_information" / f"date={day}"
    for p in sorted(info_dir.glob("*.parquet")):
        uploads.append((p, f"raw/station_information/date={day}/{p.name}"))
    out["uploaded"] = [backup.upload_verified(src, name) for src, name in uploads]

    for p in sources:
        p.unlink()
    out["minute_files_deleted"] = len(sources)
    out["done_at_utc"] = _now().isoformat().replace("+00:00", "Z")
    (raw_dir / DONE_NAME).write_text(json.dumps(out, indent=2), encoding="utf-8")
    return out


def run(data_dir: Path, days: list[str] | None = None, now: datetime | None = None) -> dict:
    state_path = data_dir / STATE_NAME
    state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}
    state["last_run_utc"] = _now().isoformat().replace("+00:00", "Z")
    todo = days if days is not None else pending_days(data_dir, now)
    results, errors = [], []
    for day in todo:
        try:
            r = process_day(data_dir, day, now=now)
            results.append(r)
            print(f"{day}: {r.get('qa_status')} coverage={r.get('coverage_pct')}% rows={r.get('clean_rows')} "
                  f"deleted={r.get('minute_files_deleted', 0)}", flush=True)
        except Exception as exc:  # noqa: BLE001 — record and continue with other days
            errors.append({"day": day, "error": f"{type(exc).__name__}: {exc}"})
            print(f"{day}: ERROR {exc}\n{traceback.format_exc()}", file=sys.stderr, flush=True)
    state["last_days_processed"] = [r["day"] for r in results]
    state["last_errors"] = errors
    # Only the scheduled run (no explicit --date) updates the status the heartbeat alerts on,
    # so a manual backfill of known-partial historical days can't trigger a false alarm.
    if results and days is None:
        state["latest_qa_status"] = results[-1]["qa_status"]
        state["latest_qa_day"] = results[-1]["day"]
    if not errors:
        state["last_ok_utc"] = state["last_run_utc"]
    state_path.write_text(json.dumps(state, indent=2), encoding="utf-8")
    return state


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--data-dir", type=Path, required=True)
    ap.add_argument("--date", action="append", help="process only this UTC day (repeatable)")
    args = ap.parse_args(argv)
    state = run(args.data_dir, args.date)
    return 1 if state["last_errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
