"""Robust retrain: the one-hour departures and arrivals GBMs, trained to cope with missing history.

The v2026 models only ever saw rows with `lag_168h` (score_ok), so live, during the first week of
polling or after an outage, they read about 30% low. Here a share of training rows is made to look
like those hours, the way live builds its features (`src/live/forecast.history_features`):

  * `short` of rows: no `lag_168h` (a gap a week ago, or days 2-7 of a warm-up);
  * `day_only` of rows (inside `short`): only one day of history, so the 168 h rolling mean and
    std equal the 24 h ones, which is exactly what live computes after 24 h of polling;
  * `no_day` of rows, independently: no `lag_24h` (an outage yesterday).

Same params and tree counts as the current models (no re-tuning).

  python -m src.v2026.robust_retrain --target departures --stage eval
      fit on data before Aug 2026 with masking; score Aug-Sep against the current model, with
      full history and with the week removed (results JSON, no model saved)
  python -m src.v2026.robust_retrain --target departures --stage final
      fit with masking on everything through 2026-09-30; saves models/v2026/*_robust.joblib
"""

from __future__ import annotations

import argparse
import gc
import json
import time

import duckdb
import joblib
import numpy as np
import pandas as pd

from src.db import PROJECT_ROOT
from src.modeling import GBM_FEATURES, build_gbm, regression_metrics
from src.v2026.paths import TEST_END, TEST_START, V2026_DB_PATH

MASK = {"short": 0.20, "day_only": 0.10, "no_day": 0.05}
SEED = 2026
MODELS_DIR = PROJECT_ROOT / "models" / "v2026"
REPORT_DIR = PROJECT_ROOT / "reports" / "v2026" / "phase_d" / "robust"
TARGETS = {
    # target column, current model, trees
    "departures": ("departures", "gbm_full_poisson", 500),
    "arrivals": ("arrivals", "gbm_arrivals_poisson", 700),
}
LR, LEAVES = 0.05, 63


def mask_history(df: pd.DataFrame, rng: np.random.Generator, short: float, day_only: float,
                 no_day: float) -> dict[str, int]:
    """Mask history columns in place (see the module docstring). Returns row counts."""
    u = rng.random(len(df))
    week, day = u < short, u < day_only
    df["lag_168h"] = df["lag_168h"].mask(week)
    for wk, d in (("roll_mean_168h", "roll_mean_24h"), ("roll_std_168h", "roll_std_24h")):
        df[wk] = df[wk].where(~day, df[d])
    yday = rng.random(len(df)) < no_day
    df["lag_24h"] = df["lag_24h"].mask(yday)
    return {"no_lag_168h": int(week.sum()), "one_day_only": int(day.sum()), "no_lag_24h": int(yday.sum())}


def warmup_view(df: pd.DataFrame, one_day: bool) -> pd.DataFrame:
    """A copy of `df` as live would see it with no history a week back (and only one day if `one_day`)."""
    out = df.copy()
    out["lag_168h"] = np.nan
    if one_day:
        out["roll_mean_168h"] = out["roll_mean_24h"]
        out["roll_std_168h"] = out["roll_std_24h"]
    return out


def load(target: str) -> pd.DataFrame:
    """Shared-mask rows through TEST_END: features, target, station_how_4w, hour_ts."""
    if target == "departures":
        from src.v2026.phase_c_gbm import load_gbm_frame
        df, _ = load_gbm_frame()
        return df.drop(columns=["split"])
    from src.v2026 import arrivals
    con = duckdb.connect(str(V2026_DB_PATH), read_only=True)
    try:
        return arrivals.load_frame(con, f"f.hour_ts <= TIMESTAMP '{TEST_END} 23:00:00'")
    finally:
        con.close()


def score(y: np.ndarray, pred: np.ndarray) -> dict[str, float]:
    m = regression_metrics(y, pred)
    return {"mae": m["mae"], "rmse": m["rmse"], "poisson_deviance": m["poisson_deviance"],
            "total_bias_pct": float((pred.sum() - y.sum()) / y.sum() * 100)}


def fit(rows: pd.DataFrame, col: str, trees: int):
    t0 = time.time()
    model = build_gbm(loss="poisson", max_iter=trees, learning_rate=LR, max_leaf_nodes=LEAVES)
    model.fit(rows[GBM_FEATURES], rows[col])
    print(f"  fit {len(rows):,} rows, {trees} trees in {time.time() - t0:.0f}s")
    return model


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", choices=TARGETS, required=True)
    ap.add_argument("--stage", choices=["eval", "final"], required=True)
    args = ap.parse_args()
    col, current, trees = TARGETS[args.target]
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    t_all = time.time()

    df = load(args.target)
    is_test = (df["hour_ts"] >= pd.Timestamp(TEST_START)).to_numpy()
    test = df.loc[is_test].copy() if args.stage == "eval" else None  # kept unmasked
    counts = mask_history(df, np.random.default_rng(SEED), **MASK)
    print(f"masked: {counts} of {len(df):,} rows")

    if args.stage == "final":
        model = fit(df, col, trees)
        path = MODELS_DIR / f"{current}_robust.joblib"
        joblib.dump(model, path)
        meta = {"target": args.target, "rows": len(df), "masked": counts, "mask": MASK,
                "trees": trees, "lr": LR, "leaves": LEAVES, "through": TEST_END,
                "model": path.relative_to(PROJECT_ROOT).as_posix(),
                "seconds": round(time.time() - t_all)}
        (REPORT_DIR / f"{args.target}_final.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
        print(json.dumps(meta, indent=2))
        return

    train = df.loc[~is_test]
    del df
    gc.collect()
    robust = fit(train, col, trees)
    n_train = len(train)
    del train
    gc.collect()
    old = joblib.load(MODELS_DIR / f"{current}.joblib")

    y = test[col].to_numpy("float64")
    views = {"full_history": test, "no_lag_168h": warmup_view(test, one_day=False),
             "one_day_of_history": warmup_view(test, one_day=True)}
    results = {}
    for name, view in views.items():
        X = view[GBM_FEATURES]
        results[name] = {
            "current": score(y, np.clip(old.predict(X), 0, None)),
            "robust": score(y, np.clip(robust.predict(X), 0, None)),
        }
        print(f"  {name}: current MAE {results[name]['current']['mae']:.4f} "
              f"({results[name]['current']['total_bias_pct']:+.1f}%), robust "
              f"{results[name]['robust']['mae']:.4f} ({results[name]['robust']['total_bias_pct']:+.1f}%)")
    results["full_history"]["four_week_avg"] = score(y, test["station_how_4w"].to_numpy("float64"))
    meta = {"target": args.target, "train_rows": n_train, "test_rows": len(test),
            "test": [TEST_START, TEST_END], "masked_rows": counts, "test_scored_on": "an unmasked copy", "mask": MASK,
            "trees": trees, "results": results, "seconds": round(time.time() - t_all)}
    (REPORT_DIR / f"{args.target}_eval.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
