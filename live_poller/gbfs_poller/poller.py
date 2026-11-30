"""Long-running GBFS station_status poller with backoff and daily metadata dumps."""

from __future__ import annotations

import argparse
import logging
import signal
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests

from gbfs_poller.discover import DEFAULT_GBFS_URL, discover_feeds, parse_max_age
from gbfs_poller.state import load_state, record_failure, record_success, save_state
from gbfs_poller.write import (
    information_rows,
    status_rows,
    utc_now,
    write_information_snapshot,
    write_status_snapshot,
)

LOG = logging.getLogger("gbfs_poller")

DEFAULT_INTERVAL_SEC = 60
DEFAULT_MAX_BACKOFF_SEC = 900
DEFAULT_INFO_EVERY_HOURS = 24


class _StopFlag:
    def __init__(self) -> None:
        self.stop = False

    def request_stop(self, *_args: Any) -> None:
        self.stop = True
        LOG.info("stop requested; finishing current cycle")


def configure_logging(verbose: bool = False) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)sZ %(levelname)s %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
    )
    logging.Formatter.converter = time.gmtime


def fetch_json(
    session: requests.Session,
    url: str,
    *,
    timeout: float = 30.0,
) -> tuple[dict[str, Any], str | None, int | None]:
    resp = session.get(url, timeout=timeout)
    resp.raise_for_status()
    payload = resp.json()
    if not isinstance(payload, dict):
        raise ValueError(f"expected JSON object from {url}")
    cache_control = resp.headers.get("Cache-Control")
    ttl = payload.get("ttl")
    ttl_int = int(ttl) if ttl is not None else None
    return payload, cache_control, ttl_int


def sleep_interval(
    *,
    base_interval: int,
    ttl: int | None,
    cache_control: str | None,
) -> float:
    """Respect feed freshness hints: never poll faster than max(ttl, max-age, base)."""
    max_age = parse_max_age(cache_control)
    floor = base_interval
    if ttl is not None:
        floor = max(floor, int(ttl))
    if max_age is not None:
        floor = max(floor, int(max_age))
    # User asked for ~60s; feed ttl/max-age are usually ~10s, so base wins.
    return float(floor)


def maybe_save_station_information(
    session: requests.Session,
    *,
    info_url: str,
    data_dir: Path,
    state: dict[str, Any],
    info_every_hours: float,
    force: bool,
) -> dict[str, Any]:
    last = state.get("last_information_utc")
    due = True
    if last and not force:
        try:
            last_dt = datetime.fromisoformat(str(last).replace("Z", "+00:00"))
            due = utc_now() - last_dt >= timedelta(hours=info_every_hours)
        except ValueError:
            due = True
    if not due:
        return state
    poll_ts = utc_now()
    payload, _, _ = fetch_json(session, info_url)
    rows = information_rows(payload, poll_ts_utc=poll_ts)
    path = write_information_snapshot(data_dir, rows, poll_ts)
    state["last_information_utc"] = poll_ts.isoformat().replace("+00:00", "Z")
    state["last_information_path"] = str(path)
    LOG.info("wrote station_information %s (%s stations)", path, len(rows))
    return state


def poll_once(
    session: requests.Session,
    *,
    status_url: str,
    data_dir: Path,
    state: dict[str, Any],
) -> tuple[dict[str, Any], int | None, str | None]:
    poll_ts = utc_now()
    payload, cache_control, ttl = fetch_json(session, status_url)
    stations = payload.get("data", {}).get("stations")
    if not isinstance(stations, list) or not stations:
        raise ValueError("station_status payload missing data.stations")
    rows = status_rows(payload, poll_ts_utc=poll_ts)
    path = write_status_snapshot(data_dir, rows, poll_ts)
    state = record_success(state, poll_ts_utc=poll_ts, n_rows=len(rows), status_path=str(path))
    LOG.info(
        "poll ok stations=%s path=%s feed_last_updated=%s ttl=%s cache=%s",
        len(rows),
        path.name,
        payload.get("last_updated"),
        ttl,
        cache_control,
    )
    return state, ttl, cache_control


def run_loop(
    *,
    data_dir: Path,
    gbfs_url: str,
    interval_sec: int,
    max_backoff_sec: int,
    info_every_hours: float,
    save_info_now: bool,
    rediscover_every: int = 60,
) -> int:
    data_dir.mkdir(parents=True, exist_ok=True)
    stop = _StopFlag()
    signal.signal(signal.SIGINT, stop.request_stop)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, stop.request_stop)

    session = requests.Session()
    session.headers.update({"User-Agent": "toronto-bike-share-gbfs-poller/0.1 (research)"})

    state = load_state(data_dir)
    backoff = interval_sec
    polls_since_discover = rediscover_every  # force discovery on first loop
    status_url = ""
    info_url = ""
    last_ttl: int | None = None
    last_cache: str | None = None

    LOG.info("starting poller data_dir=%s gbfs=%s interval=%ss", data_dir, gbfs_url, interval_sec)
    LOG.info(
        "attribution: Bike Share Toronto GBFS via Mobility Database; license CC-BY-4.0"
    )

    if save_info_now:
        try:
            discovered = discover_feeds(gbfs_url, session=session)
            info_url = discovered["feeds"]["station_information"]
            status_url = discovered["feeds"]["station_status"]
            state["feed_urls"] = discovered["feeds"]
            state = maybe_save_station_information(
                session,
                info_url=info_url,
                data_dir=data_dir,
                state=state,
                info_every_hours=0,
                force=True,
            )
            save_state(data_dir, state)
        except Exception as exc:  # noqa: BLE001 — never crash on bad response
            LOG.exception("on-demand station_information failed: %s", exc)
            state = record_failure(state, when=utc_now(), error=str(exc))
            save_state(data_dir, state)

    while not stop.stop:
        try:
            if polls_since_discover >= rediscover_every or not status_url:
                discovered = discover_feeds(gbfs_url, session=session)
                status_url = discovered["feeds"]["station_status"]
                info_url = discovered["feeds"]["station_information"]
                state["feed_urls"] = discovered["feeds"]
                polls_since_discover = 0
                LOG.info("discovered station_status=%s", status_url)

            state = maybe_save_station_information(
                session,
                info_url=info_url,
                data_dir=data_dir,
                state=state,
                info_every_hours=info_every_hours,
                force=False,
            )
            state, last_ttl, last_cache = poll_once(
                session, status_url=status_url, data_dir=data_dir, state=state
            )
            save_state(data_dir, state)
            backoff = interval_sec
            polls_since_discover += 1
            sleep_for = sleep_interval(
                base_interval=interval_sec, ttl=last_ttl, cache_control=last_cache
            )
        except Exception as exc:  # noqa: BLE001 — keep process alive
            LOG.exception("poll failed: %s", exc)
            state = record_failure(state, when=utc_now(), error=str(exc))
            save_state(data_dir, state)
            # Gap note when we already had a prior success
            if state.get("last_success_utc"):
                LOG.warning(
                    "gap risk: last success was %s; backing off %ss",
                    state["last_success_utc"],
                    backoff,
                )
            sleep_for = float(backoff)
            backoff = min(max_backoff_sec, max(interval_sec, backoff * 2))

        # Interruptible sleep
        end = time.monotonic() + sleep_for
        while not stop.stop and time.monotonic() < end:
            time.sleep(min(1.0, end - time.monotonic()))

    LOG.info("poller stopped cleanly")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Toronto Bike Share GBFS v3 inventory poller")
    p.add_argument(
        "--data-dir",
        type=Path,
        default=Path("data/live"),
        help="Root for partitioned parquet + poller_state.json (default: data/live)",
    )
    p.add_argument("--gbfs-url", default=DEFAULT_GBFS_URL)
    p.add_argument("--interval-sec", type=int, default=DEFAULT_INTERVAL_SEC)
    p.add_argument("--max-backoff-sec", type=int, default=DEFAULT_MAX_BACKOFF_SEC)
    p.add_argument(
        "--info-every-hours",
        type=float,
        default=DEFAULT_INFO_EVERY_HOURS,
        help="How often to dump station_information (default: 24)",
    )
    p.add_argument(
        "--save-info-now",
        action="store_true",
        help="Write station_information once at startup, then continue polling",
    )
    p.add_argument(
        "--once",
        action="store_true",
        help="Discover + one station_status poll (+ optional info) then exit",
    )
    p.add_argument("-v", "--verbose", action="store_true")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    configure_logging(args.verbose)
    data_dir = args.data_dir.resolve()

    if args.once:
        session = requests.Session()
        session.headers.update({"User-Agent": "toronto-bike-share-gbfs-poller/0.1 (research)"})
        state = load_state(data_dir)
        try:
            discovered = discover_feeds(args.gbfs_url, session=session)
            state["feed_urls"] = discovered["feeds"]
            if args.save_info_now:
                state = maybe_save_station_information(
                    session,
                    info_url=discovered["feeds"]["station_information"],
                    data_dir=data_dir,
                    state=state,
                    info_every_hours=0,
                    force=True,
                )
            state, _, _ = poll_once(
                session,
                status_url=discovered["feeds"]["station_status"],
                data_dir=data_dir,
                state=state,
            )
            save_state(data_dir, state)
            return 0
        except Exception as exc:  # noqa: BLE001
            LOG.exception("once-mode failed: %s", exc)
            state = record_failure(state, when=utc_now(), error=str(exc))
            save_state(data_dir, state)
            return 1

    return run_loop(
        data_dir=data_dir,
        gbfs_url=args.gbfs_url,
        interval_sec=args.interval_sec,
        max_backoff_sec=args.max_backoff_sec,
        info_every_hours=args.info_every_hours,
        save_info_now=args.save_info_now,
    )


if __name__ == "__main__":
    sys.exit(main())
