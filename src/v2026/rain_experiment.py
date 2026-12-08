"""Does training on short-notice weather forecasts fix the too-high forecasts on rain hours?

The live job reads a forecast issued hours before the hour; the model was trained on forecasts
issued the day before (reports/v2026/phase_c/weather_source). Short-notice history here is
Open-Meteo's Historical Forecast API (the first hours of each run stitched together), which is a
little fresher than what the live job reads, so read its gain as the upper end.

Same rows, inputs (neighbour model), masking and locked settings; only the training weather differs.
  day_model/day_wx    trained and fed day-before   (the backtest so far)
  day_model/short_wx  trained day-before, fed short (what the live site does today)
  short_model/short_wx                              (proposed)
  short_model/day_wx  proposed model when its forecast is poor

Run:  python -m src.v2026.rain_experiment fetch
      python -m src.v2026.rain_experiment run      # ~1 h, all eight folds
      python -m src.v2026.rain_experiment report
      python -m src.v2026.rain_experiment final    # candidate model, not shipped
"""

from __future__ import annotations

import gc
import sys
import time

import numpy as np
import pandas as pd
import requests

from src.db import PROJECT_ROOT
from src.modeling import GBM_FEATURES, TARGET, build_gbm
from src.v2026 import neighbours as nbx
from src.v2026.paths import V2026_PROCESSED
from src.v2026.phase_c_backtest import FOLDS, LOCKED_PARAMS, daily_block_bootstrap
from src.v2026.robust_retrain import MASK, SEED, mask_history
from src.v2026.weather import LAT, LON, TIMEZONE

API = "https://historical-forecast-api.open-meteo.com/v1/forecast"
SHORT = V2026_PROCESSED / "weather_short_lead.parquet"
OUT = PROJECT_ROOT / "reports" / "v2026" / "phase_e" / "rain"
VARS = {"temperature_2m": "temp_c", "precipitation": "precip_mm", "wind_speed_10m": "wind_speed_kmh"}
WX = list(VARS.values())
RAIN_MM = 0.3


def fetch() -> None:
    r = requests.get(API, params={"latitude": LAT, "longitude": LON, "timezone": TIMEZONE, "hourly": ",".join(VARS),
                                  "start_date": "2024-01-01", "end_date": "2026-09-30"}, timeout=300)
    r.raise_for_status()
    h = r.json()["hourly"]
    df = pd.DataFrame({"hour_ts": pd.to_datetime(h["time"]), **{new: h[old] for old, new in VARS.items()}})
    df = df.drop_duplicates("hour_ts")
    df.to_parquet(SHORT, index=False)
    # is it really better at rain than the day-before forecast?
    obs = pd.read_parquet(V2026_PROCESSED / "weather_observed_archive.parquet").set_index("hour_ts")["precip_mm"]
    day = pd.read_parquet(V2026_PROCESSED / "weather_previous_day1.parquet").set_index("hour_ts")["precip_mm"]
    for name, s in (("day-before", day), ("short-notice", df.set_index("hour_ts")["precip_mm"])):
        j = pd.concat([obs.rename("o"), s.rename("f")], axis=1).dropna()
        wet, said = j.o >= RAIN_MM, j.f >= RAIN_MM
        print(f"{name:13s} hours {len(j):,}: caught {100 * said[wet].mean():.0f}% of rain hours, "
              f"{100 * wet[said].mean():.0f}% of its rain calls came true")


def with_weather(df: pd.DataFrame, wx: pd.DataFrame) -> pd.DataFrame:
    """A copy of `df` with the three weather inputs taken from `wx` (index hour_ts)."""
    out = df.copy(deep=False)
    for c in WX:
        out[c] = df["hour_ts"].map(wx[c]).astype("float32")
    return out


def run() -> None:
    short = pd.read_parquet(SHORT).set_index("hour_ts")
    obs = pd.read_parquet(V2026_PROCESSED / "weather_observed_archive.parquet").set_index("hour_ts")["precip_mm"]
    feats = [*GBM_FEATURES, *nbx.SHIPPED]
    g = LOCKED_PARAMS["gbm_full_poisson"]
    OUT.mkdir(parents=True, exist_ok=True)
    days: list[pd.DataFrame] = []
    for spec in FOLDS:
        t0 = time.time()
        train, test = nbx.load(spec["test_start"], spec["test_end"], 5)
        mask_history(train, np.random.default_rng(SEED), **MASK)
        tests = {"day_wx": test, "short_wx": with_weather(test, short)}
        pred: dict[str, np.ndarray] = {}
        for model_name in ("day_model", "short_model"):
            tr = train if model_name == "day_model" else with_weather(train, short)
            m = build_gbm(loss="poisson", max_iter=g["trees"], learning_rate=g["learning_rate"],
                          max_leaf_nodes=g["max_leaf_nodes"]).fit(tr[feats], tr[TARGET])
            for wx_name, te in tests.items():
                pred[f"{model_name}/{wx_name}"] = np.asarray(m.predict(te[feats]), dtype="float64")
            del tr, m
            gc.collect()
        y = test[TARGET].to_numpy("float64")
        daytime = test["hour_ts"].dt.hour.between(7, 21).to_numpy()
        wet = (test["hour_ts"].map(obs) >= RAIN_MM).to_numpy()
        day = test["hour_ts"].dt.floor("D")
        for kind, sel in (("all", np.ones(len(y), bool)), ("rain", daytime & wet), ("dry", daytime & ~wet)):
            for name, p in pred.items():
                d = pd.DataFrame({"day": day[sel].to_numpy(), "rows": 1, "y": y[sel], "pred": p[sel],
                                  "err": np.abs(y[sel] - p[sel])}).groupby("day").sum().reset_index()
                days.append(d.assign(fold=spec["fold"], kind=kind, setup=name))
        pd.concat(days, ignore_index=True).to_csv(OUT / "by_day.csv", index=False)
        print(f"{spec['fold']} done in {time.time() - t0:.0f}s", flush=True)
        del train, test, tests, pred
        gc.collect()


def report() -> None:
    d = pd.read_csv(OUT / "by_day.csv", parse_dates=["day"])
    s = d.groupby(["kind", "setup"])[["rows", "y", "pred", "err"]].sum()
    s = s.assign(mae=s.err / s["rows"], high_pct=100 * (s.pred / s.y - 1))[["mae", "high_pct"]]
    print(s.round(4).to_string())
    for kind in ("all", "rain", "dry"):
        k = d[d.kind == kind]
        a = k[k.setup == "short_model/short_wx"].sort_values(["fold", "day"])
        b = k[k.setup == "day_model/short_wx"].sort_values(["fold", "day"])
        # one row per day: resample days, weighting each by its rows
        rep = a["rows"].to_numpy()
        bs = daily_block_bootstrap(np.repeat(a.day.to_numpy(), rep), np.repeat(a.err.to_numpy() / rep, rep),
                                   np.repeat(b.err.to_numpy() / rep, rep))
        base = b.err.sum() / rep.sum()
        wins = sum(x.err.sum() < b[b.fold == f].err.sum() for f, x in a.groupby("fold"))
        print(f"{kind:4s} proposed vs live today: {100 * bs['diff'] / base:+.2f}% "
              f"[{100 * bs['ci_lo'] / base:+.2f}, {100 * bs['ci_hi'] / base:+.2f}], better in {wins} of 8 folds")


def final() -> None:
    """The live model's recipe (neighbours.retrain final, 1 in 4 rows through Sep 2026) on
    short-notice weather. Saved beside the live model, not over it."""
    import joblib

    train, _ = nbx.load("2026-10-01", "2026-10-02", 4)
    mask_history(train, np.random.default_rng(SEED), **MASK)
    train = with_weather(train, pd.read_parquet(SHORT).set_index("hour_ts"))
    g = LOCKED_PARAMS["gbm_full_poisson"]
    feats = [*GBM_FEATURES, *nbx.SHIPPED]
    model = build_gbm(loss="poisson", max_iter=g["trees"], learning_rate=g["learning_rate"],
                      max_leaf_nodes=g["max_leaf_nodes"]).fit(train[feats], train[TARGET])
    path = nbx.MODELS_DIR / "gbm_full_poisson_shortwx.joblib"
    joblib.dump(model, path)
    print(f"saved {path} ({len(train):,} rows)")


if __name__ == "__main__":
    {"fetch": fetch, "run": run, "report": report, "final": final}[sys.argv[1]]()
