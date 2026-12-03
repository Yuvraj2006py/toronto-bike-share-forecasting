"""Read side of the live track, for the API.

Joins, per station:
  * where it is: the newest `station_information` snapshot (name, lat, lon, capacity);
  * what it holds now: the newest `station_status` poll file (bikes, docks, renting);
  * what is expected: `forecast/latest.parquet` from `python -m src.live.forecast`;
  * what happened: `derived/hourly_flow.parquet` (departures and arrivals estimated from the poller).

Files are re-read only when they change, so a request costs a dictionary lookup.
The payloads have the same shape as the replay (`src/app_store.py`), plus a `live` block.
"""

from __future__ import annotations

import json
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from src.app_data import build_hour_context
from src.live import departures as dep
from src.live.availability import GRID_STEP_MIN, GRID_STEPS
from src.live.ops import station_need, track_record

# GBFS vehicle types with propulsion electric_assist in Toronto's feed (ICONIC is the classic bike)
EBIKE_COLS = ["vehicle_EFIT", "vehicle_ASTRO", "vehicle_BOOST"]
STALE_AFTER_SEC = 10 * 60  # the poller writes every minute; ten quiet minutes is a problem
SERIES_HOURS = 24
RECORD_DAYS = 14        # the launch bar asks for two weeks of track record
OPS_LIST_LEN = 25       # rows per "needs" list; the rest are counted
OPS_MIN_TURNED_AWAY = 0.5  # a station "needs" bikes / space from half a rider turned away an hour


_NAME_TEXT = re.compile(r"""'text':\s*(['"])(.*?)\1""")


def station_name(raw: Any) -> str:
    """GBFS v3 names are a list of {text, language}; the poller saved its string form."""
    text = str(raw)
    m = _NAME_TEXT.search(text)
    if m:
        text = m.group(2)
    return re.sub(r"\s+", " ", text).strip()


def forecast_window(forecast_hour: str, now_utc: pd.Timestamp) -> dict[str, Any]:
    """The hour the live forecast covers, against the clock: minutes left in it (or until it starts),
    and whether it is current (this hour, or the next one once the :50 run has made it)."""
    start = pd.Timestamp(forecast_hour)
    end = start + pd.Timedelta(hours=1)
    hour = dep.local_hour(now_utc.floor("h"))
    now_local = hour + pd.Timedelta(minutes=now_utc.minute)
    mins = lambda td: int(td.total_seconds() // 60)  # noqa: E731
    return {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "minutes_left": max(0, min(60, mins(end - now_local))),
        "starts_in_min": max(0, mins(start - now_local)),
        "current": start in (hour, hour + pd.Timedelta(hours=1)),
    }


class LiveUnavailable(RuntimeError):
    pass


class LiveStationNotFound(LookupError):
    pass


def _r(value: Any, digits: int = 2) -> float | None:
    if value is None:
        return None
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    return None if np.isnan(f) else round(f, digits)


@dataclass
class _Cached:
    key: tuple
    value: Any


class LiveStore:
    def __init__(self, live_dir: Path, now: Callable[[], datetime] | None = None) -> None:
        self.dir = Path(live_dir)
        self._now = now or (lambda: datetime.now(timezone.utc))
        self._cache: dict[str, _Cached] = {}
        self._outlook_lock = threading.Lock()
        self._outlook_thread: threading.Thread | None = None

    # ---------- cached file reads ----------

    def _load(self, name: str, path: Path | None, reader: Callable[[Path], Any]) -> Any:
        if path is None or not path.exists():
            return None
        st = path.stat()
        key = (str(path), st.st_mtime_ns, st.st_size)
        hit = self._cache.get(name)
        if hit is None or hit.key != key:
            hit = _Cached(key, reader(path))
            self._cache[name] = hit
        return hit.value

    def _newest(self, pattern: str) -> Path | None:
        days = sorted(self.dir.glob(pattern.split("/")[0] + "/date=*"))
        for d in reversed(days):
            files = sorted(d.glob(pattern.split("/")[1]))
            if files:
                return files[-1]
        return None

    def stations(self) -> pd.DataFrame:
        def read(p: Path) -> pd.DataFrame:
            info = pd.read_parquet(p, columns=["station_id", "name", "lat", "lon", "capacity"])
            info = info[info["station_id"].astype(str).str.fullmatch(r"\d+")].copy()
            info["station_id"] = info["station_id"].astype(int)
            info["name"] = info["name"].map(station_name)
            return info.set_index("station_id")
        info = self._load("info", self._newest("station_information/station_information_*.parquet"), read)
        if info is None:
            raise LiveUnavailable("no station_information snapshot in the live data folder yet")
        return info

    def status_now(self) -> tuple[pd.DataFrame, pd.Timestamp]:
        def read(p: Path) -> tuple[pd.DataFrame, pd.Timestamp]:
            import pyarrow.parquet as pq

            names = set(pq.ParquetFile(p).schema_arrow.names)
            ebike_cols = [c for c in EBIKE_COLS if c in names]
            raw = pd.read_parquet(p, columns=dep.RAW_COLS + ebike_cols)
            raw = raw[raw["station_id"].astype(str).str.fullmatch(r"\d+")]
            out = pd.DataFrame({
                "bikes": raw["num_vehicles_available"].astype(int).to_numpy(),
                "docks": raw["num_docks_available"].astype(int).to_numpy(),
                "renting": (raw["is_renting"] & raw["is_installed"]).astype(bool).to_numpy(),
                "ebikes": raw[ebike_cols].fillna(0).astype(int).sum(axis=1).to_numpy() if ebike_cols else 0,
            }, index=raw["station_id"].astype(int).to_numpy())
            ts = pd.to_datetime(raw["poll_ts_utc"].iloc[0], utc=True, format="ISO8601")
            return out, ts
        got = self._load("status", self._newest("station_status/poll_*.parquet"), read)
        if got is None:
            raise LiveUnavailable("no station_status poll in the live data folder yet")
        return got

    def forecast(self) -> tuple[pd.DataFrame | None, dict]:
        fdir = self.dir / "forecast"
        rows = self._load("fc", fdir / "latest.parquet",
                          lambda p: pd.read_parquet(p).set_index("station_id"))
        summary = self._load("fc_json", fdir / "latest.json",
                             lambda p: json.loads(p.read_text(encoding="utf-8"))) or {}
        return rows, summary

    def hourly(self) -> pd.DataFrame | None:
        return self._load("hourly", self.dir / "derived" / "hourly_flow.parquet", pd.read_parquet)

    def forecast_history(self, day: pd.Timestamp) -> pd.DataFrame | None:
        d = self.dir / "forecast" / "history" / f"date={day:%Y-%m-%d}"
        files = sorted(d.glob("hour=*.parquet"))
        if not files:
            return None
        key = tuple((f.name, f.stat().st_mtime_ns) for f in files)
        name = f"hist{day:%Y%m%d}"
        hit = self._cache.get(name)
        if hit is None or hit.key != key:
            cols = ["station_id", "hour_ts", "gbm_pred"]
            hit = _Cached(key, pd.concat([pd.read_parquet(f, columns=cols) for f in files], ignore_index=True))
            self._cache[name] = hit
            # the API only shows today and yesterday: drop older days so memory stays flat
            keep = {name, f"hist{day - pd.Timedelta(days=1):%Y%m%d}", f"hist{day + pd.Timedelta(days=1):%Y%m%d}"}
            # a copy of the keys: other request threads and the outlook rebuild add entries meanwhile
            for old in [k for k in list(self._cache) if k.startswith("hist") and k not in keep]:
                self._cache.pop(old, None)
        return hit.value

    # ---------- payloads ----------

    def live_block(self) -> dict[str, Any]:
        _, polled = self.status_now()
        _, summary = self.forecast()
        now = pd.Timestamp(self._now()).tz_convert("UTC")
        age = max(0.0, (now - polled).total_seconds())
        fc_hour = summary.get("hour_ts")
        window = forecast_window(fc_hour, now) if fc_hour else None
        return {
            "polled_at_utc": polled.isoformat(),
            "age_sec": round(age),
            "stale": age > STALE_AFTER_SEC,
            "forecast_hour": fc_hour,
            "forecast_generated_at_utc": summary.get("generated_at_utc"),
            "forecast_is_current": bool(window and window["current"]),
            "forecast_window": window,
            "history": summary.get("history"),
            "recent_score": summary.get("recent_score"),
            "source": "Bike Share Toronto GBFS (CC BY 4.0), polled every minute",
        }

    def _context(self, summary: dict) -> dict[str, Any]:
        hour = summary.get("hour_ts")
        if hour is None:
            hour = dep.local_hour(pd.Timestamp(self._now()).tz_convert("UTC").floor("h")).isoformat()
        cal = summary.get("calendar", {})
        wx = summary.get("weather", {}) or {}
        ts = pd.Timestamp(hour)
        row = pd.Series({
            "hour_ts": ts,
            "hour_of_day": cal.get("hour_of_day", ts.hour),
            "is_weekend": cal.get("is_weekend", int(ts.day_of_week >= 5)),
            "is_holiday": cal.get("is_holiday", 0),
            **wx,
        })
        return build_hour_context(row)

    def map_payload(self) -> dict[str, Any]:
        self.stations(), self.status_now(), self.forecast()
        keys = tuple(self._cache[k].key for k in ("info", "status", "fc") if k in self._cache)
        hit = self._cache.get("map")
        if hit is None or hit.key != keys:
            hit = _Cached(keys, self._build_map())
            self._cache["map"] = hit
        return {**hit.value, "live": self.live_block()}

    def _build_map(self) -> dict[str, Any]:
        info = self.stations()
        status, _ = self.status_now()
        forecast, summary = self.forecast()
        ids = info.index
        status_by_id = status.reindex(ids)
        forecast_by_id = forecast.reindex(ids) if forecast is not None else None
        has_arr = forecast_by_id is not None and "arr_pred" in forecast_by_id.columns
        features = []
        for sid, row in info.iterrows():
            now = status_by_id.loc[sid]
            pred = None if forecast_by_id is None else _r(forecast_by_id.at[sid, "gbm_pred"])
            med = None if forecast_by_id is None else _r(forecast_by_id.at[sid, "gbm_median"], 0)
            extra: dict[str, Any] = {"arr_pred": _r(forecast_by_id.at[sid, "arr_pred"])} if has_arr else {}
            features.append({
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [round(float(row["lon"]), 6),
                                                               round(float(row["lat"]), 6)]},
                "properties": {
                    "station_id": int(sid),
                    "name": str(row["name"]),
                    "gbm_pred": pred,
                    "gbm_median": med,
                    "actual": None,
                    "bikes": None if pd.isna(now["bikes"]) else int(now["bikes"]),
                    "docks": None if pd.isna(now["docks"]) else int(now["docks"]),
                    "capacity": None if pd.isna(row["capacity"]) else int(row["capacity"]),
                    "renting": bool(now["renting"]) if not pd.isna(now["renting"]) else False,
                    **extra,
                },
            })
        preds = [p["properties"]["gbm_pred"] for p in features if p["properties"]["gbm_pred"] is not None]
        return {
            "context": self._context(summary),
            "demo": {"from_clock": True, "clock_local": None, "note": "Live: this hour, right now"},
            "stats": {
                "stations_on_map": len(features),
                "stations_missing_geo": 0,
                "predicted_total": _r(sum(preds), 1) if preds else None,
                "actual_total": None,
                "empty": int(sum(1 for p in features if p["properties"]["bikes"] == 0
                                 and p["properties"]["renting"])),
                "full": int(sum(1 for p in features if p["properties"]["docks"] == 0
                                and p["properties"]["renting"])),
            },
            "features": {"type": "FeatureCollection", "features": features},
        }

    def day_payload(self) -> dict[str, Any]:
        """Today so far: estimated departures per hour and what the model expected for each."""
        _, summary = self.forecast()
        ctx = self._context(summary)
        day = pd.Timestamp(ctx["hour_ts"]).normalize()
        hourly = self.hourly()
        est = (hourly[(hourly["hour_ts"] >= day) & (hourly["hour_ts"] < day + pd.Timedelta(days=1))]
               .groupby("hour_ts")["departures"].sum(min_count=1)) if hourly is not None else pd.Series(dtype=float)
        hist = self.forecast_history(day)
        pred = hist.groupby("hour_ts")["gbm_pred"].sum() if hist is not None else pd.Series(dtype=float)
        hours = pd.date_range(day, day + pd.Timedelta(hours=23), freq="h")
        return {
            "day": day.date().isoformat(),
            "hours": [
                {"hour_ts": h.isoformat(), "predicted_total": _r(pred.get(h), 1),
                 "actual_total": _r(est.get(h), 0)}
                for h in hours
            ],
        }

    def station_payload(self, station_id: int) -> dict[str, Any]:
        info = self.stations()
        if station_id not in info.index:
            raise LiveStationNotFound(f"station {station_id} is not in the live feed")
        geo = info.loc[station_id]
        status, polled = self.status_now()
        forecast, summary = self.forecast()
        forecast_row = forecast.loc[station_id] if forecast is not None and station_id in forecast.index else None
        ctx = self._context(summary)
        hour = pd.Timestamp(ctx["hour_ts"])
        start = hour - pd.Timedelta(hours=SERIES_HOURS - 1)

        hourly = self.hourly()
        est = pd.Series(dtype=float)
        if hourly is not None:
            h = hourly[(hourly["station_id"] == station_id) & (hourly["hour_ts"] >= start)]
            est = h.set_index("hour_ts")["departures"]
        preds: dict[pd.Timestamp, float] = {}
        for d in sorted({start.normalize(), hour.normalize()}):
            hist = self.forecast_history(d)
            if hist is not None:
                m = hist[hist["station_id"] == station_id]
                preds.update(zip(pd.to_datetime(m["hour_ts"]), m["gbm_pred"]))
        series = [
            {"hour_ts": t.isoformat(), "actual": _r(est.get(t), 0) if t < hour else None,
             "gbm_pred": _r(preds.get(t)), "weekly_naive": None, "baseline": None}
            for t in pd.date_range(start, hour, freq="h")
        ]
        s = status.loc[station_id] if station_id in status.index else None
        lag = (lambda c: None if forecast_row is None else _r(forecast_row.get(c)))
        live = self.live_block()
        return {
            "station": {
                "station_id": int(station_id),
                "name": str(geo["name"]),
                "lat": float(geo["lat"]),
                "lon": float(geo["lon"]),
                "capacity": None if pd.isna(geo["capacity"]) else int(geo["capacity"]),
            },
            "context": ctx,
            "predictions": {
                "actual": None,
                "weekly_naive": None,
                "gbm_pred": lag("gbm_pred"),
                "gbm_median": None if forecast_row is None else _r(forecast_row.get("gbm_median"), 0),
                "arr_pred": lag("arr_pred"),
            },
            "accuracy": None,
            "lags": {c: lag(c) for c in ("lag_1h", "lag_24h", "lag_168h", "roll_mean_24h")},
            "series": series,
            "now": None if s is None else {
                "bikes": int(s["bikes"]), "docks": int(s["docks"]), "renting": bool(s["renting"]),
                "polled_at_utc": polled.isoformat(),
            },
            "outlook": self._station_hour_end(station_id, live["forecast_window"]),
            "live": live,
        }

    def _station_hour_end(self, station_id: int, window: dict[str, Any] | None) -> dict[str, float | int] | None:
        """Chance of a bike and of a free dock when the forecast hour ends, read off the shared outlook
        build (5, 10, ... 60 minutes ahead): the step nearest the end, so "by 11 AM" means 11 AM."""
        row = next((s for s in self._outlook_hit().value["rider"]["stations"] if s["id"] == station_id), None)
        if not row or not row["p_bike"]:
            return None
        steps = len(row["p_bike"])
        to_end = 60 if window is None else window["starts_in_min"] + window["minutes_left"]
        i = min(steps, max(1, round(to_end / GRID_STEP_MIN))) - 1
        return {"p_bike_end": row["p_bike"][i], "p_dock_end": row["p_dock"][i], "minutes": (i + 1) * GRID_STEP_MIN}

    def outlook_payload(self) -> dict[str, Any]:
        """Every station: where it is, what it holds now, and the chance of a bike / a free dock at
        5, 10, ... 60 minutes. The rider app reads these at the person's own walking time, on the phone,
        so their location never reaches the server.

        Rebuilding takes about 2 s (one chain per station) and every minute's poll makes it stale, so
        nobody waits for it: once an outlook exists, a newer poll or forecast is rebuilt in one
        background thread while requests keep getting the previous one (at most a poll behind).
        Only the very first build is synchronous, and concurrent first requests share it."""
        return {**self._outlook_hit().value["rider"], "live": self.live_block()}

    def _outlook_hit(self) -> _Cached:
        keys = self._outlook_keys()
        hit = self._cache.get("outlook")
        if hit is None:
            with self._outlook_lock:
                hit = self._cache.get("outlook")
                if hit is None:
                    hit = self._build_outlook()
                    self._cache["outlook"] = hit
        elif hit.key != keys:
            self._refresh_outlook_async()
        return hit

    def warm(self) -> None:
        """Build the first outlook ahead of the first visitor (the API calls this at startup)."""
        try:
            self.outlook_payload()
        except LiveUnavailable:
            pass

    def _outlook_keys(self) -> tuple:
        self.stations(), self.status_now(), self.forecast()
        return tuple(self._cache[k].key for k in ("info", "status", "fc") if k in self._cache)

    def _refresh_outlook_async(self) -> None:
        if not self._outlook_lock.acquire(blocking=False):
            return  # a rebuild is already running
        def run() -> None:
            try:
                fresh = self._build_outlook()
                current = self._cache.get("outlook")
                if current is None or current.key != fresh.key:
                    self._cache["outlook"] = fresh
            except Exception as exc:  # noqa: BLE001 — keep serving the previous outlook
                print(f"[live] outlook rebuild failed: {type(exc).__name__}: {exc}")
            finally:
                self._outlook_lock.release()
        self._outlook_thread = threading.Thread(target=run, name="outlook-rebuild", daemon=True)
        self._outlook_thread.start()

    def _build_outlook(self) -> _Cached:
        info = self.stations()
        status, polled = self.status_now()
        forecast, summary = self.forecast()
        keys = self._outlook_keys()
        have_rates = forecast is not None and "arr_pred" in forecast.columns
        rows, needs = [], {}
        for sid, geo in info.iterrows():
            if sid not in status.index:
                continue
            now = status.loc[sid]
            row: dict[str, Any] = {
                "id": int(sid), "name": str(geo["name"]),
                "lat": round(float(geo["lat"]), 6), "lon": round(float(geo["lon"]), 6),
                "bikes": int(now["bikes"]), "ebikes": int(now["ebikes"]), "docks": int(now["docks"]),
                "renting": bool(now["renting"]), "p_bike": None, "p_dock": None, "trend": None,
            }
            if have_rates and sid in forecast.index and bool(now["renting"]):
                departures, arrivals = forecast.at[sid, "gbm_pred"], forecast.at[sid, "arr_pred"]
                if not (pd.isna(departures) or pd.isna(arrivals)):
                    need = station_need(int(now["bikes"]), int(now["docks"]), float(departures), float(arrivals))
                    row["p_bike"] = [round(v, 3) for v in need.pop("p_bike")]
                    row["p_dock"] = [round(v, 3) for v in need.pop("p_dock")]
                    needs[int(sid)] = {**need, "dep_rate": float(departures), "arr_rate": float(arrivals)}
                    # bikes per hour: + filling, - emptying
                    row["trend"] = round(float(arrivals) - float(departures), 2)
            rows.append(row)
        rider = {"step_min": GRID_STEP_MIN, "steps": GRID_STEPS, "forecast_hour": summary.get("hour_ts"),
                 "as_of_utc": polled.isoformat(), "stations": rows}
        return _Cached(keys, {"rider": rider, "needs": needs})

    # ---------- operator view ----------

    def ops_payload(self) -> dict[str, Any]:
        """Stations that need bikes or space in the next hour, ranked by riders turned away, the
        map of every station's pressure, and the track record against the launch bar."""
        value = self._outlook_hit().value
        stations = {s["id"]: s for s in value["rider"]["stations"]}
        cap = self.stations()["capacity"]
        listed: dict[str, list[dict]] = {"needs_bikes": [], "needs_space": []}
        points = []
        for sid, n in value["needs"].items():
            s = stations[sid]
            c = cap.get(sid)
            row = {"id": sid, "name": s["name"], "lat": s["lat"], "lon": s["lon"],
                   "bikes": s["bikes"], "docks": s["docks"],
                   "capacity": None if c is None or pd.isna(c) else int(c),
                   "dep_rate": _r(n["dep_rate"]), "arr_rate": _r(n["arr_rate"]),
                   "turned_away_pickup": _r(n["turned_away_pickup"]),
                   "turned_away_dropoff": _r(n["turned_away_dropoff"])}
            points.append({k: row[k] for k in ("id", "name", "lat", "lon", "bikes", "docks",
                                                "turned_away_pickup", "turned_away_dropoff")})
            if n["turned_away_pickup"] >= OPS_MIN_TURNED_AWAY:
                listed["needs_bikes"].append({**row, "by_min": n["empty_by_min"], "move": n["bring"],
                                              "all_of_it": n["fill"], "_key": n["turned_away_pickup"]})
            if n["turned_away_dropoff"] >= OPS_MIN_TURNED_AWAY:
                listed["needs_space"].append({**row, "by_min": n["full_by_min"], "move": n["clear"],
                                              "all_of_it": n["clear_all"], "_key": n["turned_away_dropoff"]})
        # no rates at all means no forecast to rank by: never an "all clear"
        out: dict[str, Any] = {"forecast_hour": value["rider"]["forecast_hour"], "have_forecast": bool(value["needs"]),
                               "as_of_utc": value["rider"]["as_of_utc"], "map": points}
        for name, rows in listed.items():
            rows.sort(key=lambda r: -r["_key"])
            out[name] = {
                "count": len(rows),
                "turned_away": _r(sum(r["_key"] for r in rows), 1),
                "move": int(sum(r["move"] for r in rows)),
                "stations": [{k: v for k, v in r.items() if k != "_key"} for r in rows[:OPS_LIST_LEN]],
            }
        out["record"] = self.record()
        out["live"] = self.live_block()
        return out

    def record(self) -> dict[str, Any]:
        """The track record over the last RECORD_DAYS days (re-scored only when a file changes)."""
        hourly = self.hourly()
        now = dep.local_hour(pd.Timestamp(self._now()).tz_convert("UTC").floor("h"))
        days = pd.date_range(now.normalize() - pd.Timedelta(days=RECORD_DAYS), now.normalize(), freq="D")
        parts = [h for h in (self._record_day(d) for d in days) if h is not None]
        odds = self._load("odds", self.dir / "derived" / "availability_check.json",
                          lambda p: json.loads(p.read_text(encoding="utf-8")))
        names = [f"rec{d:%Y%m%d}" for d in days]
        keys = tuple(self._cache[k].key if k in self._cache else None for k in (*names, "hourly", "odds"))
        hit = self._cache.get("record")
        if hit is None or hit.key != keys:
            if hourly is None or not parts:
                value = track_record(pd.DataFrame(columns=["station_id", "hour_ts", "gbm_pred", "lag_168h"]),
                                     pd.DataFrame(columns=["station_id", "hour_ts", "departures"]), odds)
            else:
                value = track_record(pd.concat(parts, ignore_index=True), hourly, odds)
            value["record_days"] = RECORD_DAYS
            value["odds_span"] = (odds or {}).get("span")
            hit = _Cached(keys, value)
            self._cache["record"] = hit
        return hit.value

    def _record_day(self, day: pd.Timestamp) -> pd.DataFrame | None:
        d = self.dir / "forecast" / "history" / f"date={day:%Y-%m-%d}"
        files = sorted(d.glob("hour=*.parquet"))
        if not files:
            return None
        key = tuple((f.name, f.stat().st_mtime_ns) for f in files)
        name = f"rec{day:%Y%m%d}"
        hit = self._cache.get(name)
        if hit is None or hit.key != key:
            cols = ["station_id", "hour_ts", "gbm_pred", "lag_168h"]
            hit = _Cached(key, pd.concat([pd.read_parquet(f, columns=cols) for f in files], ignore_index=True))
            self._cache[name] = hit
            # keep only the window: other threads add entries meanwhile, so work on a copy of the keys
            oldest = f"rec{day - pd.Timedelta(days=RECORD_DAYS + 1):%Y%m%d}"
            for old in [k for k in list(self._cache) if k.startswith("rec") and k[3:].isdigit() and k < oldest]:
                self._cache.pop(old, None)
        return hit.value
