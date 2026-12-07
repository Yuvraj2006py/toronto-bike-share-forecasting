"""Hourly live forecast: departures per station for the hour in progress.

Each run (a few minutes past the hour):
  1. updates the hourly departure estimates from the newest poller snapshots
     (`data/live/derived/hourly_flow.parquet`, only the last two days are recomputed);
  2. builds the v2026 GBM features for the current hour T from those estimates
     (lags at T-1h, T-24h, T-168h; 24 h and 168 h rolling mean/std over [T-168h, T-1h]);
  3. adds the Open-Meteo forecast weather for T and the calendar;
  4. predicts with the v2026 one-hour model (`models/v2026/gbm_full_poisson.joblib`), which also
     reads what the nearby stations did last hour and the station's arrivals (src/live/neighbours.py);
  5. writes `data/live/forecast/latest.parquet` + `latest.json`, a copy per hour under
     `forecast/history/`, and scores earlier forecasts against their estimated departures.

The model handles missing values, so it runs while the live history is still short; the
summary says how much history the features had (`history`), since a missing lag_168h was
never seen in training (`score_ok` required it).

Run:
    python -m src.live.forecast            # forecast the current hour
    python -m src.live.forecast --hour 2026-11-30T17:00
    python -m src.live.forecast --backfill 2026-11-30T06:00   # every hour since then
"""

from __future__ import annotations

import argparse
import json
import os
import time
import warnings
from datetime import datetime, timezone
from pathlib import Path

import holidays
import joblib
import numpy as np
import pandas as pd
import requests
from scipy.stats import poisson

from src.live import departures as dep
from src.live import neighbours as nb

# Runs on the poller VM too, so only src.live is imported; the model carries its own feature order.
MODEL_PATH = dep.PROJECT_ROOT / "models" / "v2026" / "gbm_full_poisson.joblib"
# Arrivals model (src/v2026/arrivals.py); optional: without it the job forecasts departures only.
ARRIVALS_MODEL_PATH = dep.PROJECT_ROOT / "models" / "v2026" / "gbm_arrivals_poisson.joblib"
WEATHER_URL = "https://api.open-meteo.com/v1/forecast"
LAT, LON = 43.65, -79.38  # same point as the training weather (src/v2026/weather.py)
RECOMPUTE_HOURS = 48
SCORE_WINDOW_H = 24


def write_atomic(path: Path, write) -> None:
    """Write through a hidden temp file and rename it into place, so the API (reading these files
    while the job runs) never sees half a file."""
    tmp = path.with_name(f".{path.name}.tmp")
    write(tmp)
    os.replace(tmp, path)


def derived_path(live_dir: Path) -> Path:
    return live_dir / "derived" / "hourly_flow.parquet"


def forecast_dir(live_dir: Path) -> Path:
    return live_dir / "forecast"


# ---------- 1. hourly estimates ----------

def update_hourly(live_dir: Path, now_utc: pd.Timestamp) -> pd.DataFrame:
    path = derived_path(live_dir)
    old = pd.read_parquet(path) if path.exists() else None
    # an hourly table from before arrivals were estimated is rebuilt once
    have_old = old is not None and not old.empty and "arrivals" in old.columns
    # first run: the last 8 days are enough for every feature (and keep memory small on the VM)
    since = now_utc - (pd.Timedelta(hours=RECOMPUTE_HOURS) if have_old else pd.Timedelta(days=8))
    snaps = dep.read_snapshots(live_dir, since_utc=since)
    fresh = dep.hourly_flow(snaps)
    del snaps
    if not have_old:
        hourly = fresh
    elif fresh.empty:
        hourly = old
    else:
        # the first recomputed hour may be partial (the window starts mid-hour): keep the old copy
        first = fresh["hour_ts"].min()
        fresh = fresh[fresh["hour_ts"] > first]
        hourly = pd.concat([old[old["hour_ts"] <= first], fresh], ignore_index=True)
    hourly = hourly.sort_values(["station_id", "hour_ts"], ignore_index=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(path, lambda tmp: hourly.to_parquet(tmp, index=False))
    return hourly


# ---------- 2-3. features ----------

def history_features(hourly: pd.DataFrame, target: pd.Timestamp, col: str = "departures") -> pd.DataFrame:
    """Lag and rolling features of `col` for hour `target` (local, naive), one row per station."""
    win = hourly[(hourly["hour_ts"] >= target - pd.Timedelta(hours=168)) & (hourly["hour_ts"] < target)]
    piv = win.pivot_table(index="station_id", columns="hour_ts", values=col, aggfunc="first",
                          dropna=False)
    hours = pd.date_range(target - pd.Timedelta(hours=168), target - pd.Timedelta(hours=1), freq="h")
    piv = piv.reindex(columns=hours)
    vals = piv.to_numpy(dtype="float64")
    last24 = vals[:, -24:]
    with np.errstate(all="ignore"):
        feats = pd.DataFrame({
            "lag_1h": vals[:, -1],
            "lag_24h": vals[:, -24],
            "lag_168h": vals[:, 0],
            "roll_mean_24h": np.nanmean(last24, axis=1),
            "roll_std_24h": _nanstd_samp(last24),
            "roll_mean_168h": np.nanmean(vals, axis=1),
            "roll_std_168h": _nanstd_samp(vals),
            "hours_seen_168h": np.isfinite(vals).sum(axis=1),
        }, index=piv.index)
    return feats


def _nanstd_samp(a: np.ndarray) -> np.ndarray:
    n = np.isfinite(a).sum(axis=1)
    with np.errstate(all="ignore"), warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)  # rows with < 2 values; set to NaN below
        sd = np.nanstd(a, axis=1, ddof=1)
    return np.where(n >= 2, sd, np.nan)


def calendar_features(target: pd.Timestamp) -> dict[str, float]:
    on = holidays.Canada(subdiv="ON", years=[target.year])
    dow = (target.day_of_week + 1) % 7  # DuckDB EXTRACT(dow): Sunday = 0
    return {
        "hour_of_day": target.hour,
        "day_of_week": dow,
        "month": target.month,
        "is_weekend": int(dow in (0, 6)),
        "is_holiday": int(target.date() in on),
    }


def fetch_weather(target: pd.Timestamp) -> dict[str, float | None]:
    """Open-Meteo forecast for the target hour (Toronto local time)."""
    params = {
        "latitude": LAT, "longitude": LON, "timezone": dep.LOCAL_TZ,
        "hourly": "temperature_2m,precipitation,wind_speed_10m",
        "past_days": 1, "forecast_days": 2,
    }
    try:
        r = requests.get(WEATHER_URL, params=params, timeout=20)
        r.raise_for_status()
        h = r.json()["hourly"]
        key = target.strftime("%Y-%m-%dT%H:00")
        i = h["time"].index(key)
        return {"temp_c": h["temperature_2m"][i], "precip_mm": h["precipitation"][i],
                "wind_speed_kmh": h["wind_speed_10m"][i]}
    except Exception as exc:  # noqa: BLE001 — weather barely moves the 1-h model; run without it
        print(f"weather unavailable ({type(exc).__name__}: {exc}); predicting without it")
        return {"temp_c": None, "precip_mm": None, "wind_speed_kmh": None}


# ---------- 4-5. predict, save, score ----------

def _recent_forecasts(live_dir: Path, target: pd.Timestamp) -> pd.DataFrame | None:
    hist = forecast_dir(live_dir) / "history"
    rows = []
    for k in range(1, SCORE_WINDOW_H + 1):
        h = target - pd.Timedelta(hours=k)
        p = hist / f"date={h:%Y-%m-%d}" / f"hour={h:%H}.parquet"
        if p.exists():
            rows.append(pd.read_parquet(p))
    return pd.concat(rows, ignore_index=True) if rows else None


def _score(f: pd.DataFrame, hourly: pd.DataFrame, pred: str, actual: str, base: str) -> dict:
    if pred not in f.columns or actual not in hourly.columns:
        return {"hours": 0}
    j = f[["station_id", "hour_ts", pred, base]].merge(
        hourly[["station_id", "hour_ts", actual]], on=["station_id", "hour_ts"])
    j = j[j[actual].notna() & j[pred].notna()]
    if j.empty:
        return {"hours": 0}
    out = {
        "hours": int(j["hour_ts"].nunique()),
        "rows": int(len(j)),
        "gbm_mae": float((j[pred] - j[actual]).abs().mean()),
        f"mean_{actual}": float(j[actual].mean()),
        "predicted_total": float(j[pred].sum()),
        "estimated_total": float(j[actual].sum()),
    }
    b = j[j[base].notna()]
    if len(b):
        out["baseline_rows"] = int(len(b))
        out["baseline_mae"] = float((b[base] - b[actual]).abs().mean())
        out["gbm_mae_on_baseline_rows"] = float((b[pred] - b[actual]).abs().mean())
    return out


def score_recent(live_dir: Path, hourly: pd.DataFrame, target: pd.Timestamp) -> dict:
    """MAE of the last day's forecasts against the estimated departures, and the same-hour-last-week
    baseline (lag_168h) on the same rows when it existed. Arrivals are scored the same way under
    `arrivals` once the job forecasts them."""
    f = _recent_forecasts(live_dir, target)
    if f is None:
        return {"hours": 0}
    out = _score(f, hourly, "gbm_pred", "departures", "lag_168h")
    if "arr_pred" in f.columns:
        out["arrivals"] = _score(f, hourly, "arr_pred", "arrivals", "arr_lag_168h")
    return out


def arrivals_forecast(hourly: pd.DataFrame, target: pd.Timestamp, dep_feats: pd.DataFrame,
                      context: dict, model_path: Path) -> pd.DataFrame:
    """Arrivals for hour `target`: arrival history features, the same calendar and weather, and the
    departures context the model may use (the station's and the city's departures last hour)."""
    a = history_features(hourly, target, "arrivals").reindex(dep_feats.index)
    for k, v in context.items():
        a[k] = np.nan if v is None else v
    prev = hourly[hourly["hour_ts"] == target - pd.Timedelta(hours=1)]
    a["dep_lag_1h"] = dep_feats["lag_1h"]
    a["city_dep_lag_1h"] = float(prev["departures"].sum()) if prev["departures"].notna().any() else np.nan
    model = joblib.load(model_path)
    cols = list(model.feature_names_in_)
    pred = (np.clip(np.asarray(model.predict(a[cols].astype("float64")), dtype="float64"), 0, None)
            if len(a) else np.zeros(0))
    return pd.DataFrame({
        "station_id": a.index.to_numpy(),
        "arr_pred": pred,
        "arr_median": poisson.ppf(0.5, np.clip(pred, 1e-9, None)),
        "arr_lag_1h": a["lag_1h"].to_numpy(),
        "arr_lag_168h": a["lag_168h"].to_numpy(),
    })


def station_geo(live_dir: Path) -> pd.DataFrame | None:
    """Station locations from the newest station_information snapshot (index station_id)."""
    days = sorted((live_dir / "station_information").glob("date=*"))
    for d in reversed(days):
        files = sorted(d.glob("station_information_*.parquet"))
        if files:
            g = pd.read_parquet(files[-1], columns=["station_id", "lat", "lon"])
            g = g[g["station_id"].astype(str).str.fullmatch(r"\d+")]
            return g.assign(station_id=g["station_id"].astype(int)).set_index("station_id")
    return None


def neighbour_features(hourly: pd.DataFrame, target: pd.Timestamp, stations: pd.Index,
                       live_dir: Path) -> pd.DataFrame:
    """The neighbour inputs (src/live/neighbours.py) and the station's arrivals last hour, for
    `stations`. NaN where a station has no location or the hour before has no estimates."""
    prev = hourly[hourly["hour_ts"] == target - pd.Timedelta(hours=1)].set_index("station_id")
    geo = station_geo(live_dir)
    feats = (nb.one_hour(prev["departures"], geo) if geo is not None and not prev.empty
             else pd.DataFrame(columns=nb.COLUMNS, dtype="float64"))
    out = feats.reindex(stations)
    out["arr_lag_1h"] = prev["arrivals"].reindex(stations) if "arrivals" in prev else np.nan
    return out


def current_hour_local(now_utc: pd.Timestamp) -> pd.Timestamp:
    return dep.local_hour(now_utc.floor("h"))


# The timer runs at :03 and :50. At :03 it forecasts the hour that just began (the hour before it is
# complete); from :50 it forecasts the next hour, with the 50 minutes seen of this one scaled to a
# full hour (hourly_flow keeps any hour with 75% of its minutes), so the map always looks ahead.
# The :03 run then replaces that forecast with one made from the complete hour.
LOOKAHEAD_MIN = 50


def target_hour(now_utc: pd.Timestamp) -> pd.Timestamp:
    base = current_hour_local(now_utc)
    return base + pd.Timedelta(hours=1) if now_utc.minute >= LOOKAHEAD_MIN else base


def run(live_dir: Path = dep.LIVE_DIR, target: pd.Timestamp | None = None,
        model_path: Path = MODEL_PATH, weather: dict | None = None,
        hourly: pd.DataFrame | None = None, arrivals_model_path: Path | None = ARRIVALS_MODEL_PATH) -> dict:
    t0 = time.time()
    now_utc = pd.Timestamp.now(tz="UTC")
    target = target if target is not None else target_hour(now_utc)
    if hourly is None:
        hourly = update_hourly(live_dir, now_utc)
    feats = history_features(hourly, target)
    feats = feats[feats["hours_seen_168h"] > 0]
    cal = calendar_features(target)
    wx = weather if weather is not None else fetch_weather(target)
    X = feats.copy()
    for k, v in {**cal, **wx}.items():
        X[k] = np.nan if v is None else v
    model = joblib.load(model_path)
    features = list(model.feature_names_in_)  # the order it was fitted with
    # the neighbour model (reports/v2026/phase_e/neighbours) also reads the area's last hour; those
    # inputs feed the prediction only (the arrivals step writes its own arr_lag_1h)
    Xp = X.join(neighbour_features(hourly, target, X.index, live_dir)) if "nb500_lag_1h" in features else X
    # no station has history (e.g. after a long poller outage): an empty forecast, not a crash
    pred = (np.clip(np.asarray(model.predict(Xp[features].astype("float64")), dtype="float64"), 0, None)
            if len(X) else np.zeros(0))

    out = X.reset_index().rename(columns={"index": "station_id"})
    out["hour_ts"] = target
    out["gbm_pred"] = pred
    out["gbm_median"] = poisson.ppf(0.5, np.clip(pred, 1e-9, None))
    arr_total = None
    if arrivals_model_path is not None and Path(arrivals_model_path).exists() and "arrivals" in hourly.columns:
        arr = arrivals_forecast(hourly, target, feats, {**cal, **wx}, Path(arrivals_model_path))
        out = out.merge(arr, on="station_id", how="left")
        arr_total = float(arr["arr_pred"].sum())
    fdir = forecast_dir(live_dir)
    (fdir / "history" / f"date={target:%Y-%m-%d}").mkdir(parents=True, exist_ok=True)
    hist_path = fdir / "history" / f"date={target:%Y-%m-%d}" / f"hour={target:%H}.parquet"
    write_atomic(hist_path, lambda tmp: out.to_parquet(tmp, index=False))
    write_atomic(fdir / "latest.parquet", lambda tmp: out.to_parquet(tmp, index=False))

    usable = hourly[hourly["departures"].notna()]
    hist_hours = int(usable["hour_ts"].nunique())
    lag168_share = float(feats["lag_168h"].notna().mean()) if len(feats) else 0.0
    summary = {
        "hour_ts": target.isoformat(),
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "model": model_path.name,
        "stations": int(len(out)),
        "predicted_total": float(pred.sum()),
        "predicted_arrivals_total": arr_total,
        "arrivals_model": Path(arrivals_model_path).name if arr_total is not None else None,
        "weather": wx,
        "calendar": cal,
        "history": {
            "hours_with_estimates": hist_hours,
            "first_hour": usable["hour_ts"].min().isoformat() if hist_hours else None,
            "lag_168h_share": round(lag168_share, 3),
            "full": lag168_share >= 0.8,
        },
        "recent_score": score_recent(live_dir, hourly, target),
        "seconds": round(time.time() - t0, 1),
    }
    write_atomic(fdir / "latest.json", lambda tmp: tmp.write_text(json.dumps(summary, indent=2), encoding="utf-8"))
    return summary


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--live-dir", type=Path, default=dep.LIVE_DIR)
    ap.add_argument("--hour", help="local hour to forecast, e.g. 2026-11-30T17:00 (default: now)")
    ap.add_argument("--model", type=Path, default=MODEL_PATH)
    ap.add_argument("--arrivals-model", type=Path, default=ARRIVALS_MODEL_PATH)
    ap.add_argument("--backfill", help="forecast every hour from this local hour up to now")
    a = ap.parse_args()
    if a.backfill:
        # forecast each past hour from a.backfill up to now (fills the track record after a gap)
        hourly = update_hourly(a.live_dir, pd.Timestamp.now(tz="UTC"))
        now = current_hour_local(pd.Timestamp.now(tz="UTC"))
        for h in pd.date_range(pd.Timestamp(a.backfill).floor("h"), now, freq="h"):
            s = run(a.live_dir, h, a.model, hourly=hourly, arrivals_model_path=a.arrivals_model)
            print(h, round(s["predicted_total"]))
        return
    target = pd.Timestamp(a.hour).floor("h") if a.hour else None
    s = run(a.live_dir, target, a.model, arrivals_model_path=a.arrivals_model)
    print(json.dumps({k: s[k] for k in ("hour_ts", "stations", "predicted_total", "predicted_arrivals_total", "history",
                                         "recent_score", "seconds")}, indent=2))


if __name__ == "__main__":
    main()
