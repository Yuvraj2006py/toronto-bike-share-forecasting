"""Task 2: GBM retune on VALIDATION ONLY (1500-tree cap, staged_predict).

- DuckDB opened read_only=True; test rows (>= TEST_START) are never read.
- Same split/mask as phase_c_gbm: score_ok AND station_how_4w IS NOT NULL.
- Train subsample 3M rows (DuckDB reservoir, seed 42) as in the original tuning.
- No sklearn early stopping, no refit on train+val.

Run:
    python -m src.v2026.retune_gbm_val full
    python -m src.v2026.retune_gbm_val dayahead
"""

from __future__ import annotations

import gc
import json
import sys
import time

import duckdb
import numpy as np
import pandas as pd

from src.db import PROJECT_ROOT
from src.modeling import DAY_AHEAD_FEATURES, GBM_FEATURES, TARGET, build_gbm, regression_metrics
from src.v2026.paths import TEST_START, TRAIN_END, V2026_DB_PATH

OUT = PROJECT_ROOT / "reports" / "v2026" / "phase_c" / "retune"
MAX_TREES = 1500
STAGE_EVERY = 25
TUNE_TRAIN = 3_000_000

GRIDS = {
    # (lr, leaves): original best + neighbours
    "full": [(0.05, 63), (0.1, 63), (0.05, 127), (0.1, 127)],
    "dayahead": [(0.05, 31), (0.03, 31), (0.05, 15), (0.03, 15)],
}
FEATS = {"full": GBM_FEATURES, "dayahead": DAY_AHEAD_FEATURES}

COLS = [
    "f.hour_ts", "f.departures", "f.hour_of_day", "f.day_of_week", "f.month",
    "f.is_weekend", "f.is_holiday", "f.lag_1h", "f.lag_24h", "f.lag_168h",
    "f.roll_mean_24h", "f.roll_std_24h", "f.roll_mean_168h", "f.roll_std_168h",
    "f.temp_c", "f.precip_mm", "f.wind_speed_kmh",
]
BASE = """
FROM features_v2026 f
JOIN station_how_4w h ON h.start_station_id=f.start_station_id AND h.hour_ts=f.hour_ts
WHERE f.score_ok AND h.station_how_4w IS NOT NULL
"""


def _cast(df: pd.DataFrame) -> pd.DataFrame:
    for c in df.columns:
        if c in ("hour_ts",):
            continue
        if c not in ("hour_of_day", "day_of_week", "month"):
            df[c] = df[c].astype("float32")
    return df


def load() -> tuple[pd.DataFrame, pd.DataFrame]:
    con = duckdb.connect(str(V2026_DB_PATH), read_only=True)
    try:
        sel = ", ".join(COLS)
        tr = con.execute(
            f"""SELECT * FROM (SELECT {sel} {BASE}
                 AND f.hour_ts <= TIMESTAMP '{TRAIN_END} 23:59:59')
                 USING SAMPLE reservoir({TUNE_TRAIN} ROWS) REPEATABLE (42)"""
        ).fetchdf()
        va = con.execute(
            f"""SELECT {sel} {BASE}
                 AND f.hour_ts > TIMESTAMP '{TRAIN_END} 23:59:59'
                 AND f.hour_ts < TIMESTAMP '{TEST_START}'"""
        ).fetchdf()
    finally:
        con.close()
    assert va["hour_ts"].max() < pd.Timestamp(TEST_START)
    return _cast(tr), _cast(va)


def main(which: str) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    feats = FEATS[which]
    tr, va = load()
    print(f"train(sample)={len(tr):,} val={len(va):,} val_max={va['hour_ts'].max()}", flush=True)
    y_va = va[TARGET].to_numpy("float64")
    Xtr, ytr, Xva = tr[feats], tr[TARGET], va[feats]
    curves, trials = [], []
    for lr, leaves in GRIDS[which]:
        t0 = time.time()
        m = build_gbm(loss="poisson", max_iter=MAX_TREES, learning_rate=lr, max_leaf_nodes=leaves)
        m.fit(Xtr, ytr)
        print(f"  fitted lr={lr} leaves={leaves} n_iter={m.n_iter_} ({time.time()-t0:.0f}s)", flush=True)
        pts = []
        for i, p in enumerate(m.staged_predict(Xva), start=1):
            if i % STAGE_EVERY and i != m.n_iter_:
                continue
            r = regression_metrics(y_va, np.asarray(p, dtype="float64"))
            pts.append({"iteration": i, "mae": r["mae"], "rmse": r["rmse"],
                        "poisson_deviance": r["poisson_deviance"]})
        c = pd.DataFrame(pts)
        c.insert(0, "max_leaf_nodes", leaves)
        c.insert(0, "learning_rate", lr)
        c.insert(0, "model", which)
        curves.append(c)
        b = c.loc[c["mae"].idxmin()]
        trials.append({"learning_rate": lr, "max_leaf_nodes": leaves,
                       "best_trees_mae": int(b["iteration"]), "mae": float(b["mae"]),
                       "rmse_at_best": float(b["rmse"]), "dev_at_best": float(b["poisson_deviance"]),
                       "best_trees_dev": int(c.loc[c["poisson_deviance"].idxmin(), "iteration"]),
                       "dev_min": float(c["poisson_deviance"].min()),
                       "fit_seconds": time.time() - t0})
        print("  ->", trials[-1], flush=True)
        pd.concat(curves).to_csv(OUT / f"retune_val_curves_{which}.csv", index=False)
        (OUT / f"retune_val_trials_{which}.json").write_text(json.dumps(trials, indent=2))
        del m
        gc.collect()
    print("done", flush=True)


if __name__ == "__main__":
    main(sys.argv[1])
