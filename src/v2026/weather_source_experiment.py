"""How much does weather-data quality matter? (deployment question)

Refits gbm_full_poisson on the clean Aug–Sep 2026 fold (train < 2026-08-01, same shared mask,
same locked params as the backtest) with three weather inputs:

  A  forecast_day1   Open-Meteo Previous Runs `_previous_day1` (issued 1–2 days earlier) — what the
                     v2026 pipeline already uses; result reused from the backtest fold predictions
  B  observed        Open-Meteo archive (what actually happened) — a leak at prediction time; upper bound
  C  no_weather      temp/precip/wind removed — lower bound

Only latitude/longitude/time range are sent to Open-Meteo.

Run:  python -m src.v2026.weather_source_experiment
"""

from __future__ import annotations

import gc
import json
import time
from datetime import date, timedelta

import numpy as np
import pandas as pd
import requests

from src.db import PROJECT_ROOT
from src.modeling import GBM_FEATURES, TARGET, build_gbm
from src.v2026.paths import SPAN_END, SPAN_START, V2026_PROCESSED
from src.v2026.phase_c_backtest import LOCKED_PARAMS, daily_block_bootstrap, load_frame, score
from src.v2026.weather import LAT, LON, TIMEZONE

OUT = PROJECT_ROOT / "reports" / "v2026" / "phase_c" / "weather_source"
OBS_PATH = V2026_PROCESSED / "weather_observed_archive.parquet"
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
WEATHER = ["temp_c", "precip_mm", "wind_speed_kmh"]
TEST_START, TEST_END = pd.Timestamp("2026-08-01"), pd.Timestamp("2026-10-01")


def fetch_observed() -> pd.DataFrame:
    if OBS_PATH.exists():
        return pd.read_parquet(OBS_PATH)
    frames = []
    start, end = date.fromisoformat(SPAN_START), date.fromisoformat(SPAN_END)
    cur = start
    while cur <= end:
        stop = min(cur + timedelta(days=364), end)
        print(f"archive {cur} -> {stop}", flush=True)
        r = requests.get(ARCHIVE_URL, timeout=120, params={
            "latitude": LAT, "longitude": LON, "timezone": TIMEZONE,
            "start_date": cur.isoformat(), "end_date": stop.isoformat(),
            "hourly": "temperature_2m,precipitation,wind_speed_10m"})
        r.raise_for_status()
        h = r.json()["hourly"]
        frames.append(pd.DataFrame({"hour_ts": pd.to_datetime(h["time"]), "temp_c": h["temperature_2m"],
                                    "precip_mm": h["precipitation"], "wind_speed_kmh": h["wind_speed_10m"]}))
        cur = stop + timedelta(days=1)
    df = pd.concat(frames).drop_duplicates("hour_ts").sort_values("hour_ts").reset_index(drop=True)
    df.to_parquet(OBS_PATH, index=False)
    return df


def forecast_vs_observed(df: pd.DataFrame, obs: pd.DataFrame) -> dict:
    """How wrong were the day-before forecasts, per clock hour (one row per hour, not per station)?"""
    fc = df.drop_duplicates("hour_ts")[["hour_ts", *WEATHER]]
    m = fc.merge(obs, on="hour_ts", suffixes=("_fc", "_obs"))
    out = {"hours_compared": int(len(m))}
    for c in WEATHER:
        a, b = m[f"{c}_fc"], m[f"{c}_obs"]
        out[c] = {"mae": float((a - b).abs().mean()), "bias": float((a - b).mean()), "corr": float(a.corr(b))}
    rain_fc, rain_obs = m["precip_mm_fc"] >= 0.2, m["precip_mm_obs"] >= 0.2
    out["rain_hour_agreement"] = float((rain_fc == rain_obs).mean())
    out["rain_hours_missed_by_forecast"] = float((rain_obs & ~rain_fc).sum() / max(rain_obs.sum(), 1))
    return out


def fit_score(train: pd.DataFrame, test: pd.DataFrame, feats: list[str], name: str) -> np.ndarray:
    p = LOCKED_PARAMS["gbm_full_poisson"]
    t0 = time.time()
    m = build_gbm(loss="poisson", max_iter=p["trees"], learning_rate=p["learning_rate"],
                  max_leaf_nodes=p["max_leaf_nodes"])
    m.fit(train[feats], train[TARGET])
    pred = np.asarray(m.predict(test[feats]), dtype="float64")
    print(f"  {name}: fit {len(train):,} rows in {time.time() - t0:.0f}s", flush=True)
    return pred


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    obs = fetch_observed()
    df = load_frame()
    print(f"loaded {len(df):,} rows", flush=True)
    (OUT / "forecast_vs_observed.json").write_text(json.dumps(forecast_vs_observed(df, obs), indent=2))

    # A: reuse the backtest's clean-fold predictions (same rows, same params, forecast weather).
    a = pd.read_parquet(V2026_PROCESSED / "backtest_preds" / "fold_2026_augsep.parquet",
                        columns=["start_station_id", "hour_ts", "gbm_full_poisson"])

    df_obs = df.drop(columns=WEATHER).merge(obs, on="hour_ts", how="left")
    missing = int(df_obs[WEATHER].isna().any(axis=1).sum())
    print(f"rows missing observed weather: {missing}", flush=True)
    df_obs[WEATHER] = df_obs[WEATHER].astype("float32")

    preds = {}
    for name, frame, feats in [
        ("observed", df_obs, GBM_FEATURES),
        ("no_weather", df, [f for f in GBM_FEATURES if f not in WEATHER]),
    ]:
        tr = frame[frame.hour_ts < TEST_START]
        te = frame[(frame.hour_ts >= TEST_START) & (frame.hour_ts < TEST_END)].reset_index(drop=True)
        preds[name] = te[["start_station_id", "hour_ts", TARGET]].assign(pred=fit_score(tr, te, feats, name))
        del tr
        gc.collect()

    base = preds["no_weather"][["start_station_id", "hour_ts", TARGET]]
    base = base.merge(a.rename(columns={"gbm_full_poisson": "forecast_day1"}), on=["start_station_id", "hour_ts"])
    for name in ("observed", "no_weather"):
        base = base.merge(preds[name][["start_station_id", "hour_ts", "pred"]].rename(columns={"pred": name}),
                          on=["start_station_id", "hour_ts"])
    assert len(base) == len(a), (len(base), len(a))
    base.to_parquet(V2026_PROCESSED / "backtest_preds" / "weather_source_augsep.parquet", index=False)

    y = base[TARGET].to_numpy("f8")
    day = base["hour_ts"].dt.floor("D").to_numpy()
    rows = []
    ref = np.abs(y - base["forecast_day1"].to_numpy("f8"))
    for name in ("forecast_day1", "observed", "no_weather"):
        p = base[name].to_numpy("f8")
        bs = daily_block_bootstrap(day, np.abs(y - p), ref)
        rows.append({"weather_input": name, **{k: score(y, p)[k] for k in ("n", "mae", "rmse", "poisson_deviance", "mean_pred", "mean_y")},
                     "mae_vs_forecast": bs["diff"], "ci_lo": bs["ci_lo"], "ci_hi": bs["ci_hi"]})
    res = pd.DataFrame(rows)
    res.to_csv(OUT / "results.csv", index=False)
    print(res.round(4).to_string(index=False))


if __name__ == "__main__":
    main()
