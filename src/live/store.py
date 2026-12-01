"""Read side of the live track, for the API.

Joins, per station:
  * where it is: the newest `station_information` snapshot (name, lat, lon, capacity);
  * what it holds now: the newest `station_status` poll file (bikes, docks, renting);
  * what is expected: `forecast/latest.parquet` from `python -m src.live.forecast`;
  * what happened: `derived/hourly_departures.parquet` (departures estimated from the poller).

Files are re-read only when they change, so a request costs a dictionary lookup.
The payloads have the same shape as the replay (`src/app_store.py`), plus a `live` block.
"""

from __future__ import annotations

import json
import re
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import numpy as np
import pandas as pd

from src.app_data import build_hour_context
from src.live import departures as dep
from src.live.availability import GRID_STEP_MIN, GRID_STEPS, HORIZONS_MIN, outlook_grid, outlook_table

# GBFS vehicle types with propulsion electric_assist in Toronto's feed (ICONIC is the classic bike)
EBIKE_COLS = ["vehicle_EFIT", "vehicle_ASTRO", "vehicle_BOOST"]
STALE_AFTER_SEC = 10 * 60  # the poller writes every minute; ten quiet minutes is a problem
SERIES_HOURS = 24


_NAME_TEXT = re.compile(r"""'text':\s*(['"])(.*?)\1""")


def station_name(raw: Any) -> str:
    """GBFS v3 names are a list of {text, language}; the poller saved its string form."""
    text = str(raw)
    m = _NAME_TEXT.search(text)
    if m:
        text = m.group(2)
    return re.sub(r"\s+", " ", text).strip()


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
        return self._load("hourly", self.dir / "derived" / "hourly_departures.parquet", pd.read_parquet)

    def forecast_history(self, day: pd.Timestamp) -> pd.DataFrame | None:
        d = self.dir / "forecast" / "history" / f"date={day:%Y-%m-%d}"
        files = sorted(d.glob("hour=*.parquet"))
        if not files:
            return None
        key = tuple((f.name, f.stat().st_mtime_ns) for f in files)
        hit = self._cache.get(f"hist{day:%Y%m%d}")
        if hit is None or hit.key != key:
            cols = ["station_id", "hour_ts", "gbm_pred"]
            hit = _Cached(key, pd.concat([pd.read_parquet(f, columns=cols) for f in files], ignore_index=True))
            self._cache[f"hist{day:%Y%m%d}"] = hit
        return hit.value

    # ---------- payloads ----------

    def live_block(self) -> dict[str, Any]:
        _, polled = self.status_now()
        _, summary = self.forecast()
        now = pd.Timestamp(self._now()).tz_convert("UTC")
        age = max(0.0, (now - polled).total_seconds())
        fc_hour = summary.get("hour_ts")
        current = now.tz_convert(dep.LOCAL_TZ).floor("h").tz_localize(None)
        return {
            "polled_at_utc": polled.isoformat(),
            "age_sec": round(age),
            "stale": age > STALE_AFTER_SEC,
            "forecast_hour": fc_hour,
            "forecast_generated_at_utc": summary.get("generated_at_utc"),
            "forecast_is_current": fc_hour is not None and pd.Timestamp(fc_hour) == current,
            "history": summary.get("history"),
            "recent_score": summary.get("recent_score"),
            "source": "Bike Share Toronto GBFS (CC BY 4.0), polled every minute",
        }

    def _context(self, summary: dict) -> dict[str, Any]:
        hour = summary.get("hour_ts")
        if hour is None:
            hour = pd.Timestamp(self._now()).tz_convert(dep.LOCAL_TZ).floor("h").tz_localize(None).isoformat()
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

    def availability(self) -> pd.DataFrame:
        """Chance of a bike / a free dock in 15, 30, 60 min for every renting station, from the newest
        poll and this hour's departure and arrival forecasts. Recomputed when either changes (~0.7 s)."""
        status, _ = self.status_now()
        forecast, _ = self.forecast()
        keys = tuple(self._cache[k].key for k in ("status", "forecast") if k in self._cache)
        hit = self._cache.get("avail")
        if hit is None or hit.key != keys:
            if forecast is None or "arr_pred" not in forecast.columns:
                table = pd.DataFrame()
            else:
                rates = pd.DataFrame({"dep_rate": forecast["gbm_pred"], "arr_rate": forecast["arr_pred"]})
                table = outlook_table(status, rates)
            hit = _Cached(keys, table)
            self._cache["avail"] = hit
        return hit.value

    def _build_map(self) -> dict[str, Any]:
        info = self.stations()
        status, _ = self.status_now()
        forecast, summary = self.forecast()
        ids = info.index
        status_by_id = status.reindex(ids)
        forecast_by_id = forecast.reindex(ids) if forecast is not None else None
        outlook = self.availability()
        outlook = outlook.reindex(ids) if not outlook.empty else None
        has_arr = forecast_by_id is not None and "arr_pred" in forecast_by_id.columns
        features = []
        for sid, row in info.iterrows():
            now = status_by_id.loc[sid]
            pred = None if forecast_by_id is None else _r(forecast_by_id.at[sid, "gbm_pred"])
            med = None if forecast_by_id is None else _r(forecast_by_id.at[sid, "gbm_median"], 0)
            extra: dict[str, Any] = {"arr_pred": _r(forecast_by_id.at[sid, "arr_pred"])} if has_arr else {}
            if outlook is not None:
                extra.update({
                    "p_bike_15": _r(outlook.at[sid, "p_bike_15"], 3),
                    "p_bike_30": _r(outlook.at[sid, "p_bike_30"], 3),
                    "p_dock_30": _r(outlook.at[sid, "p_dock_30"], 3),
                    "exp_bikes_60": _r(outlook.at[sid, "expected_bikes_60"], 1),
                })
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
            "flow": {
                "arrivals_total": _r(sum(p["properties"].get("arr_pred") or 0 for p in features), 1)
                if has_arr else None,
                # stations with a bike now that are more likely than not to have none in 30 minutes
                "likely_empty_30": int(sum(1 for p in features if (p["properties"].get("bikes") or 0) > 0
                                           and (p["properties"].get("p_bike_30") or 1) < 0.5)),
                "likely_full_30": int(sum(1 for p in features if (p["properties"].get("docks") or 0) > 0
                                          and (p["properties"].get("p_dock_30") or 1) < 0.5)),
            },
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
            },
            "accuracy": None,
            "lags": {c: lag(c) for c in ("lag_1h", "lag_24h", "lag_168h", "roll_mean_24h")},
            "series": series,
            "now": None if s is None else {
                "bikes": int(s["bikes"]), "docks": int(s["docks"]), "renting": bool(s["renting"]),
                "polled_at_utc": polled.isoformat(),
            },
            "flow": None if forecast_row is None or "arr_pred" not in forecast_row.index else {
                "departures": _r(forecast_row.get("gbm_pred")),
                "arrivals": _r(forecast_row.get("arr_pred")),
                "net": _r(float(forecast_row.get("arr_pred")) - float(forecast_row.get("gbm_pred"))),
            },
            "availability": self._station_availability(station_id),
            "live": self.live_block(),
        }

    def outlook_payload(self) -> dict[str, Any]:
        """Every station: where it is, what it holds now, and the chance of a bike / a free dock at
        5, 10, ... 60 minutes. The rider app reads these at the person's own walking time, on the phone,
        so their location never reaches the server.

        Rebuilding takes about 2 s (one chain per station) and every minute's poll makes it stale, so
        nobody waits for it: once an outlook exists, a newer poll or forecast is rebuilt in one
        background thread while requests keep getting the previous one (at most a poll behind).
        Only the very first build is synchronous, and concurrent first requests share it."""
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
        return {**hit.value, "live": self.live_block()}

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
        rows = []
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
                    pb, pdk = outlook_grid(int(now["bikes"]), int(now["docks"]), float(departures), float(arrivals))
                    row["p_bike"] = [round(v, 3) for v in pb]
                    row["p_dock"] = [round(v, 3) for v in pdk]
                    # bikes per hour: + filling, - emptying
                    row["trend"] = round(float(arrivals) - float(departures), 2)
            rows.append(row)
        return _Cached(keys, {"step_min": GRID_STEP_MIN, "steps": GRID_STEPS,
                              "forecast_hour": summary.get("hour_ts"),
                              "as_of_utc": polled.isoformat(), "stations": rows})

    def _station_availability(self, station_id: int) -> list[dict[str, Any]] | None:
        outlook = self.availability()
        if outlook.empty or station_id not in outlook.index:
            return None
        r = outlook.loc[station_id]
        return [
            {"minutes": h, "p_bike": _r(r[f"p_bike_{h}"], 3), "p_dock": _r(r[f"p_dock_{h}"], 3),
             "expected_bikes": _r(r[f"expected_bikes_{h}"], 1),
             "bikes_low": int(r[f"bikes_p10_{h}"]), "bikes_high": int(r[f"bikes_p90_{h}"])}
            for h in HORIZONS_MIN
        ]
