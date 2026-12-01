"""Arrivals model: bikes docking at each station per hour, the other half of the flow.

Mirrors the departures pipeline exactly, so the two are comparable and can be combined:

  * target: trips whose END falls in the station-hour (`trips_clean.end_station_id`,
    `date_trunc('hour', end_time)`), on the same station-hour spine as departures
    (`hourly_with_weather`: same in_service / dst_ok / weather_ok flags and weather);
  * features: `sql/v2026/03_features.sql` with departures swapped for arrivals
    (lags 1h/24h/168h, 24h/168h rolling mean/std, calendar, weather);
  * mask: score_ok AND the 4-week same-hour baseline exists (as for departures);
  * split: train < 2026-06-01, val Jun–Jul (tree count, feature set), test Aug–Sep 2026;
  * GBM: HistGradientBoosting Poisson, lr 0.05, 63 leaves (the departures model's locked params).

Experiment, chosen on val only: set A = the 15 departures-style features on arrival history;
set B = A + the station's departures last hour + citywide departures last hour (bikes that
just left somewhere are about to arrive somewhere). Both are known at forecast time live.

Run:
    python -m src.v2026.arrivals
Writes models/v2026/gbm_arrivals_poisson.joblib, reports/v2026/phase_d/arrivals/*,
data/processed/v2026/arrivals_test_preds.parquet.
"""

from __future__ import annotations

import gc
import json
import time
from pathlib import Path
from typing import Any

import duckdb
import joblib
import numpy as np
import pandas as pd

from src.db import PROJECT_ROOT
from src.modeling import GBM_FEATURES, build_gbm, regression_metrics
from src.v2026.paths import TEST_END, TEST_START, V2026_DB_PATH, V2026_PROCESSED, VAL_END, VAL_START

FEATURES_SQL = PROJECT_ROOT / "sql" / "v2026" / "03_features.sql"
REPORT_DIR = PROJECT_ROOT / "reports" / "v2026" / "phase_d" / "arrivals"
MODEL_PATH = PROJECT_ROOT / "models" / "v2026" / "gbm_arrivals_poisson.joblib"
PREDS_PATH = V2026_PROCESSED / "arrivals_test_preds.parquet"

TARGET = "arrivals"
FLOW_FEATURES = ["dep_lag_1h", "city_dep_lag_1h"]
FEATURE_SETS = {"A_arrival_history": GBM_FEATURES, "B_plus_departures": GBM_FEATURES + FLOW_FEATURES}
LR, LEAVES, MAX_TREES, STAGE_EVERY = 0.05, 63, 700, 25
TUNE_CAP = 3_000_000
FIT_ATTEMPTS = (None, 12_000_000, 8_000_000)


# ---------- 1. tables ----------

def build_tables(con: duckdb.DuckDBPyConnection) -> dict[str, int]:
    t0 = time.time()
    con.execute(
        """
        CREATE OR REPLACE TABLE hourly_arrivals_v2026 AS
        WITH counts AS (
            SELECT end_station_id AS sid, date_trunc('hour', end_time) AS hour_ts, COUNT(*)::BIGINT AS n
            FROM trips_clean
            WHERE end_station_id IS NOT NULL
            GROUP BY 1, 2
        )
        SELECT h.start_station_id, h.hour_ts,
               COALESCE(c.n, 0)::BIGINT AS arrivals,
               h.departures,
               h.in_service, h.dst_ok, h.weather_ok, h.temp_c, h.precip_mm, h.wind_speed_kmh
        FROM hourly_with_weather h
        LEFT JOIN counts c ON c.sid = h.start_station_id AND c.hour_ts = h.hour_ts
        """
    )
    # Same feature SQL as departures, on arrival history.
    sql = FEATURES_SQL.read_text(encoding="utf-8")
    sql = (sql.replace("features_v2026", "features_arrivals_v2026")
              .replace("hourly_with_weather", "hourly_arrivals_v2026")
              .replace("departures", "arrivals"))
    con.execute(sql)
    con.execute(
        """
        CREATE OR REPLACE TABLE arrivals_extra AS
        WITH city AS (
            SELECT hour_ts, SUM(departures)::DOUBLE AS city_dep
            FROM hourly_arrivals_v2026 GROUP BY 1
        )
        SELECT h.start_station_id, h.hour_ts + INTERVAL 1 HOUR AS hour_ts,
               CASE WHEN h.in_service THEN h.departures::DOUBLE END AS dep_lag_1h,
               c.city_dep AS city_dep_lag_1h
        FROM hourly_arrivals_v2026 h JOIN city c ON c.hour_ts = h.hour_ts
        """
    )
    con.execute(
        """
        CREATE OR REPLACE TABLE arrivals_how_4w AS
        WITH b AS (
            SELECT start_station_id, hour_ts, CASE WHEN in_service THEN arrivals END AS a
            FROM features_arrivals_v2026
        )
        SELECT b.start_station_id, b.hour_ts,
               CASE WHEN ((l1.a IS NOT NULL)::INT + (l2.a IS NOT NULL)::INT
                          + (l3.a IS NOT NULL)::INT + (l4.a IS NOT NULL)::INT) >= 2
                    THEN (COALESCE(l1.a, 0) + COALESCE(l2.a, 0) + COALESCE(l3.a, 0) + COALESCE(l4.a, 0))::DOUBLE
                         / ((l1.a IS NOT NULL)::INT + (l2.a IS NOT NULL)::INT
                            + (l3.a IS NOT NULL)::INT + (l4.a IS NOT NULL)::INT)
               END AS station_how_4w
        FROM b
        LEFT JOIN b l1 ON l1.start_station_id = b.start_station_id AND l1.hour_ts = b.hour_ts - INTERVAL 168 HOUR
        LEFT JOIN b l2 ON l2.start_station_id = b.start_station_id AND l2.hour_ts = b.hour_ts - INTERVAL 336 HOUR
        LEFT JOIN b l3 ON l3.start_station_id = b.start_station_id AND l3.hour_ts = b.hour_ts - INTERVAL 504 HOUR
        LEFT JOIN b l4 ON l4.start_station_id = b.start_station_id AND l4.hour_ts = b.hour_ts - INTERVAL 672 HOUR
        """
    )
    counts = con.execute(
        """
        SELECT (SELECT COUNT(*) FROM hourly_arrivals_v2026) AS spine_rows,
               (SELECT SUM(arrivals) FROM hourly_arrivals_v2026)::BIGINT AS arrivals_on_spine,
               (SELECT COUNT(*) FROM trips_clean WHERE end_station_id IS NOT NULL) AS trips_with_end,
               (SELECT SUM(departures) FROM hourly_arrivals_v2026)::BIGINT AS departures_on_spine
        """
    ).fetchdf().iloc[0].to_dict()
    print(f"tables built in {time.time() - t0:.0f}s: {counts}")
    return {k: int(v) for k, v in counts.items()}


# ---------- 2. frame ----------

def load_frame(con: duckdb.DuckDBPyConnection, where: str) -> pd.DataFrame:
    """Shared-mask rows matching `where` (loaded per split to keep memory near one copy)."""
    cols = ", ".join([f"f.{c}" for c in ["start_station_id", "hour_ts", TARGET] + GBM_FEATURES]
                     + [f"x.{c}" for c in FLOW_FEATURES] + ["h.station_how_4w"])
    df = con.execute(
        f"""
        SELECT {cols}
        FROM features_arrivals_v2026 f
        JOIN arrivals_how_4w h USING (start_station_id, hour_ts)
        LEFT JOIN arrivals_extra x USING (start_station_id, hour_ts)
        WHERE f.score_ok AND h.station_how_4w IS NOT NULL AND {where}
        """
    ).fetchdf()
    for c in df.columns:
        if c not in ("start_station_id", "hour_ts", "hour_of_day", "day_of_week", "month"):
            df[c] = df[c].astype("float32")
    df["hour_ts"] = pd.to_datetime(df["hour_ts"])
    print(f"frame [{where}]: {len(df):,} rows, {df.memory_usage(deep=True).sum() / 1e9:.2f} GB")
    return df


# ---------- 3. val: tree count and feature set ----------

def tune(train: pd.DataFrame, val: pd.DataFrame) -> dict[str, Any]:
    sample = train.sample(n=min(TUNE_CAP, len(train)), random_state=42)
    y_val = val[TARGET].to_numpy("float64")
    out: dict[str, Any] = {}
    for name, feats in FEATURE_SETS.items():
        t0 = time.time()
        m = build_gbm(loss="poisson", max_iter=MAX_TREES, learning_rate=LR, max_leaf_nodes=LEAVES)
        m.fit(sample[feats], sample[TARGET])
        curve = []
        for i, p in enumerate(m.staged_predict(val[feats]), start=1):
            if i % STAGE_EVERY == 0 or i == m.n_iter_:
                curve.append({"trees": i, "mae": float(np.abs(np.asarray(p) - y_val).mean())})
        best = min(curve, key=lambda r: r["mae"])
        out[name] = {"features": feats, "best_trees": best["trees"], "val_mae": best["mae"],
                     "curve": curve, "seconds": round(time.time() - t0)}
        print(f"  {name}: val MAE {best['mae']:.4f} at {best['trees']} trees ({time.time() - t0:.0f}s)")
        del m
        gc.collect()
    return out


def fit_largest(fit: pd.DataFrame, feats: list[str], trees: int):
    last = None
    for n in FIT_ATTEMPTS:
        rows = fit if n is None or n >= len(fit) else fit.sample(n=n, random_state=7)
        try:
            t0 = time.time()
            m = build_gbm(loss="poisson", max_iter=trees, learning_rate=LR, max_leaf_nodes=LEAVES)
            m.fit(rows[feats], rows[TARGET])
            note = "full train+val" if rows is fit else f"subsample {len(rows):,} of {len(fit):,} (memory)"
            print(f"  refit on {len(rows):,} rows in {time.time() - t0:.0f}s ({note})")
            return m, len(rows), note
        except MemoryError as exc:
            last = exc
            del rows
            gc.collect()
    raise RuntimeError(f"refit failed: {last}")


# ---------- 4. test ----------

def evaluate(test: pd.DataFrame, pred: np.ndarray) -> dict[str, Any]:
    y = test[TARGET].to_numpy("float64")
    base = test["station_how_4w"].to_numpy("float64")
    naive = test["lag_168h"].to_numpy("float64")
    res = {
        "rows": int(len(test)),
        "mean_arrivals": float(y.mean()),
        "gbm": regression_metrics(y, pred),
        "station_how_4w": regression_metrics(y, base),
        "weekly_naive": regression_metrics(y, naive),
        "totals": {"actual": float(y.sum()), "gbm": float(pred.sum()), "how_4w": float(base.sum()),
                   "gbm_bias_pct": float((pred.sum() - y.sum()) / y.sum() * 100)},
    }
    res["gbm_vs_how4w_mae_pct"] = (res["gbm"]["mae"] - res["station_how_4w"]["mae"]) / res["station_how_4w"]["mae"] * 100
    # paired bootstrap over days: is the MAE gain real?
    day = test["hour_ts"].dt.normalize().to_numpy()
    diff = np.abs(pred - y) - np.abs(base - y)
    per_day = pd.Series(diff).groupby(day).agg(["sum", "size"])
    rng = np.random.default_rng(0)
    boots = []
    for _ in range(2000):
        idx = rng.integers(0, len(per_day), len(per_day))
        s = per_day.iloc[idx]
        boots.append(s["sum"].sum() / s["size"].sum())
    res["mae_diff_ci95"] = [float(np.percentile(boots, 2.5)), float(np.percentile(boots, 97.5))]
    # by volume tier (station mean arrivals in train-like test window)
    st_mean = test.groupby("start_station_id")[TARGET].transform("mean")
    tiers = pd.qcut(st_mean.rank(method="first"), 4, labels=["quiet", "low", "mid", "busy"])
    by_tier = {}
    for t in ["quiet", "low", "mid", "busy"]:
        m = (tiers == t).to_numpy()
        by_tier[t] = {"gbm_mae": float(np.abs(pred[m] - y[m]).mean()),
                      "how4w_mae": float(np.abs(base[m] - y[m]).mean()),
                      "mean_arrivals": float(y[m].mean())}
    res["by_tier"] = by_tier
    return res


def write_report(meta: dict[str, Any]) -> None:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    (REPORT_DIR / "arrivals_results.json").write_text(json.dumps(meta, indent=2, default=str), encoding="utf-8")
    r = meta["test"]
    g, b, w = r["gbm"], r["station_how_4w"], r["weekly_naive"]
    lines = [
        "# Arrivals model (Phase D)",
        "",
        f"Target: trips ending at each station-hour. Test Aug–Sep 2026, {r['rows']:,} station-hours "
        f"(shared mask), mean {r['mean_arrivals']:.3f} arrivals per station-hour.",
        "",
        f"Feature set chosen on val: **{meta['chosen']}** ({meta['trees']} trees).",
        "",
        "| Model | MAE | RMSE | Poisson deviance |",
        "|---|---|---|---|",
        f"| GBM (Poisson) | {g['mae']:.3f} | {g['rmse']:.3f} | {g['poisson_deviance']:.3f} |",
        f"| 4-week same-hour average | {b['mae']:.3f} | {b['rmse']:.3f} | {b['poisson_deviance']:.3f} |",
        f"| Same hour last week | {w['mae']:.3f} | {w['rmse']:.3f} | {w['poisson_deviance']:.3f} |",
        "",
        f"GBM vs 4-week average: **{r['gbm_vs_how4w_mae_pct']:+.1f}% MAE** "
        f"(95% CI of the per-row MAE difference, days resampled: "
        f"{r['mae_diff_ci95'][0]:+.4f} to {r['mae_diff_ci95'][1]:+.4f}).",
        f"Total arrivals: actual {r['totals']['actual']:,.0f}, GBM {r['totals']['gbm']:,.0f} "
        f"({r['totals']['gbm_bias_pct']:+.1f}%).",
        "",
        "Val (Jun–Jul 2026, 3M-row tuning sample):",
        "",
        "| Feature set | val MAE | trees |",
        "|---|---|---|",
        *[f"| {k} | {v['val_mae']:.4f} | {v['best_trees']} |" for k, v in meta["tuning"].items()],
        "",
        "By station volume (test-window quartiles):",
        "",
        "| Tier | mean arrivals | GBM MAE | 4-week avg MAE |",
        "|---|---|---|---|",
        *[f"| {t} | {v['mean_arrivals']:.2f} | {v['gbm_mae']:.3f} | {v['how4w_mae']:.3f} |"
          for t, v in r["by_tier"].items()],
        "",
        f"Refit: {meta['refit_note']} ({meta['refit_rows']:,} rows). Model: `{MODEL_PATH.relative_to(PROJECT_ROOT).as_posix()}`.",
    ]
    (REPORT_DIR / "ARRIVALS.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


def main() -> None:
    t_all = time.time()
    con = duckdb.connect(str(V2026_DB_PATH))
    try:
        counts = build_tables(con)
        fit = load_frame(con, f"f.hour_ts < TIMESTAMP '{TEST_START}'")
        test = load_frame(con, f"f.hour_ts >= TIMESTAMP '{TEST_START}' AND f.hour_ts <= TIMESTAMP '{TEST_END} 23:00:00'")
    finally:
        con.close()
    is_val = (fit["hour_ts"] >= pd.Timestamp(VAL_START)).to_numpy()
    print("tuning on val…")
    tuning = tune(fit[~is_val], fit[is_val])
    gc.collect()
    chosen = min(tuning, key=lambda k: tuning[k]["val_mae"])
    feats, trees = FEATURE_SETS[chosen], tuning[chosen]["best_trees"]
    print(f"chosen {chosen} ({trees} trees); refitting on train+val…")
    model, n_fit, note = fit_largest(fit, feats, trees)
    split_rows = {"train": int((~is_val).sum()), "val": int(is_val.sum()), "test": int(len(test))}
    del fit
    gc.collect()
    pred = np.clip(np.asarray(model.predict(test[feats]), dtype="float64"), 0, None)
    MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, MODEL_PATH)
    test[["start_station_id", "hour_ts", TARGET, "station_how_4w", "lag_168h"]].assign(
        gbm_arrivals=pred.astype("float32")).to_parquet(PREDS_PATH, index=False)
    meta = {
        "counts": counts,
        "rows": split_rows,
        "split": {"train_end_exclusive": VAL_START, "val": [VAL_START, VAL_END], "test": [TEST_START, TEST_END]},
        "params": {"learning_rate": LR, "max_leaf_nodes": LEAVES, "loss": "poisson"},
        "tuning": {k: {kk: vv for kk, vv in v.items() if kk != "curve"} for k, v in tuning.items()},
        "chosen": chosen, "features": feats, "trees": trees,
        "refit_rows": n_fit, "refit_note": note,
        "test": evaluate(test, pred),
        "seconds": round(time.time() - t_all),
    }
    write_report(meta)
    pd.DataFrame([{"set": k, **r} for k, v in tuning.items() for r in v["curve"]]).to_csv(
        REPORT_DIR / "val_curves.csv", index=False)


if __name__ == "__main__":
    main()
