"""Dead-man's-switch heartbeat (run every ~10 min by a systemd timer).

Checks everything that should be true on a healthy host; only if ALL pass does it
upload heartbeat/latest.json to Blob. An Azure log alert emails when no heartbeat
has arrived for an hour — so a dead poller, a failed nightly job, a full disk, bad
data, a crashed VM, or lost network all produce the same alert.

Checks:
  poller_fresh       last successful poll <= --stale-after-sec ago
  disk_ok            free space on the data disk >= --min-free-pct
  daily_job_ok       nightly job succeeded within --daily-max-age-h (skipped until it has run once)
  latest_day_quality latest processed day's QA status is not RED

Exit code 0 = healthy (heartbeat sent), 1 = unhealthy (nothing sent; reasons printed).
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

from gbfs_poller import backup
from gbfs_poller.daily import STATE_NAME
from gbfs_poller.health import compute_health


def _age_h(ts: str | None, now: datetime) -> float | None:
    if not ts:
        return None
    try:
        return (now - datetime.fromisoformat(ts.replace("Z", "+00:00"))).total_seconds() / 3600
    except ValueError:
        return None


def evaluate(
    data_dir: Path,
    *,
    stale_after_sec: float = 300,
    min_free_pct: float = 15,
    daily_max_age_h: float = 26,
    now: datetime | None = None,
) -> dict:
    now = now or datetime.now(timezone.utc)
    health = compute_health(data_dir, stale_after_sec=stale_after_sec)
    du = shutil.disk_usage(data_dir)
    free_pct = 100 * du.free / du.total
    state_path = data_dir / STATE_NAME
    daily = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}

    checks: dict[str, dict] = {
        "poller_fresh": {"ok": bool(health["ok"]), "seconds_since_success": health["seconds_since_success"]},
        "disk_ok": {"ok": free_pct >= min_free_pct, "free_pct": round(free_pct, 1),
                    "free_gb": round(du.free / 1e9, 2)},
    }
    if daily.get("last_run_utc"):
        age = _age_h(daily.get("last_ok_utc"), now)
        checks["daily_job_ok"] = {"ok": age is not None and age <= daily_max_age_h,
                                  "hours_since_ok": None if age is None else round(age, 1),
                                  "last_errors": daily.get("last_errors", [])}
        checks["latest_day_quality"] = {"ok": daily.get("latest_qa_status") != "RED",
                                        "day": daily.get("latest_qa_day"),
                                        "status": daily.get("latest_qa_status")}
    else:
        checks["daily_job_ok"] = {"ok": True, "note": "nightly job has not run yet"}

    ok = all(c["ok"] for c in checks.values())
    return {"ok": ok, "checked_at_utc": now.isoformat().replace("+00:00", "Z"),
            "failing": [k for k, c in checks.items() if not c["ok"]], "checks": checks}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--data-dir", type=Path, required=True)
    ap.add_argument("--stale-after-sec", type=float, default=300)
    ap.add_argument("--min-free-pct", type=float, default=15)
    ap.add_argument("--daily-max-age-h", type=float, default=26)
    ap.add_argument("--no-send", action="store_true", help="evaluate only")
    args = ap.parse_args(argv)
    report = evaluate(args.data_dir, stale_after_sec=args.stale_after_sec,
                      min_free_pct=args.min_free_pct, daily_max_age_h=args.daily_max_age_h)
    (args.data_dir / "heartbeat_last.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    if not report["ok"]:
        print(f"UNHEALTHY: {', '.join(report['failing'])} — heartbeat NOT sent", file=sys.stderr)
        return 1
    if not args.no_send and backup.configured():
        backup.put_heartbeat(json.dumps(report).encode())
        print("heartbeat sent")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
