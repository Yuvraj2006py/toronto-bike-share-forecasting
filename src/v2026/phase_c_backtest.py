"""Phase C: rolling-origin backtest for v2026 (winter / spring / summer / autumn folds).

Design (mirrors src/phase4_fair_backtest.py, adapted to the 2024-01 → 2026-09 span):

- Expanding train window from 2024-01-01; each fold tests one two-month window.
- Shared mask on BOTH fit and test rows: score_ok AND station_how_4w IS NOT NULL
  (identical to phase_c_gbm / phase_c_baselines_poisson).
- Hyperparameters are LOCKED from Phase C (tuned on Jun–Jul 2026 val); never re-tuned
  per fold. Every fold before Aug–Sep 2026 therefore uses settings chosen with later
  data (mild optimistic bias); the Jun–Jul 2026 fold is the tuning window itself.
  Only the Aug–Sep 2026 fold is clean — it should reproduce the Phase C headline.
- Poisson station GLM: alpha from Phase C, fit on a 4M-row subsample (random_state=1)
  when the fold train is larger (full fit OOMs on this machine — see
  poisson_subsample_method.json).
- Per-fold results are written as JSON as soon as a fold finishes, so the run can be
  resumed (`--force` re-runs finished folds).
- DuckDB opened read_only=True. station_how_4w table must already exist.

Run:
    python -m src.v2026.phase_c_backtest                 # all folds, resumable
    python -m src.v2026.phase_c_backtest --folds 2026_augsep
    python -m src.v2026.phase_c_backtest --summarize-only
    # smoke test (tiny, separate output dir):
    python -m src.v2026.phase_c_backtest --smoke --out <dir>
"""

from __future__ import annotations

import argparse
import gc
import json
import time
import traceback
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from src.db import PROJECT_ROOT
from src.fair_eval import STATION_HOW_4W_COL, assign_volume_tiers
from src.modeling import (
    DAY_AHEAD_FEATURES,
    GBM_FEATURES,
    POISSON_FEATURES,
    PRED_FLOOR,
    TARGET,
    build_gbm,
    build_poisson,
    regression_metrics,
)
from src.v2026.paths import V2026_DB_PATH, V2026_PROCESSED

REPORT_DIR = PROJECT_ROOT / "reports" / "v2026" / "phase_c" / "backtest"
PRED_DIR = V2026_PROCESSED / "backtest_preds"

# Locked from reports/v2026/phase_c/gbm_best_params.json + poisson_best_alpha.json.
LOCKED_PARAMS: dict[str, dict[str, Any]] = {
    "gbm_full_poisson": {"learning_rate": 0.05, "max_leaf_nodes": 63, "trees": 500},
    "gbm_dayahead_poisson": {"learning_rate": 0.05, "max_leaf_nodes": 31, "trees": 475},
    "poisson_station": {"alpha": 1e-5, "fit_cap": 4_000_000, "random_state": 1},
}
TUNING_WINDOW = ("2026-06-01", "2026-08-01")  # Phase C val

# Expanding train from SPAN_START; test is [test_start, test_end).
FOLDS: list[dict[str, str]] = [
    {"fold": "2025_janfeb", "season": "winter", "test_start": "2025-01-01", "test_end": "2025-03-01"},
    {"fold": "2025_aprmay", "season": "spring", "test_start": "2025-04-01", "test_end": "2025-06-01"},
    {"fold": "2025_augsep", "season": "summer", "test_start": "2025-08-01", "test_end": "2025-10-01"},
    {"fold": "2025_novdec", "season": "autumn", "test_start": "2025-11-01", "test_end": "2026-01-01"},
    {"fold": "2026_janfeb", "season": "winter", "test_start": "2026-01-01", "test_end": "2026-03-01"},
    {"fold": "2026_marapr", "season": "spring", "test_start": "2026-03-01", "test_end": "2026-05-01"},
    {"fold": "2026_junjul", "season": "summer", "test_start": "2026-06-01", "test_end": "2026-08-01"},
    {"fold": "2026_augsep", "season": "summer", "test_start": "2026-08-01", "test_end": "2026-10-01"},
]

MODEL_META = {
    "persistence": ("baseline", "1 hour"),
    "weekly_naive": ("baseline", "1 week"),
    "station_how_4w": ("baseline", "~4 weeks"),
    "poisson_station": ("poisson", "1 week"),
    "gbm_dayahead_poisson": ("gbm", "1 day"),
    "gbm_full_poisson": ("gbm", "1 hour"),
}
REFERENCE = "station_how_4w"
HEADLINE = "gbm_full_poisson"

LOAD_COLS = sorted(
    {"start_station_id", "hour_ts", TARGET, *GBM_FEATURES, *POISSON_FEATURES} - {"station_how_4w"}
)
INT_COLS = {"start_station_id", "hour_of_day", "day_of_week", "month"}


# --------------------------------------------------------------------------- folds


def tuning_bias(test_start: str, test_end: str) -> str:
    """How Phase C's Jun–Jul 2026 tuning could flatter this fold."""
    t0, t1 = pd.Timestamp(test_start), pd.Timestamp(test_end)
    v0, v1 = (pd.Timestamp(x) for x in TUNING_WINDOW)
    if t0 < v1 and v0 < t1:
        return "tuning_window"
    if t1 <= v0:
        return "params_from_later_data"
    return "clean"


def validate_folds(folds: list[dict[str, str]]) -> None:
    names = [f["fold"] for f in folds]
    if len(set(names)) != len(names):
        raise ValueError("duplicate fold names")
    for f in folds:
        if pd.Timestamp(f["test_start"]) >= pd.Timestamp(f["test_end"]):
            raise ValueError(f"empty test window in {f['fold']}")
    starts = [pd.Timestamp(f["test_start"]) for f in folds]
    if starts != sorted(starts):
        raise ValueError("folds must be chronological")


def split_fold(
    df: pd.DataFrame, test_start: pd.Timestamp, test_end: pd.Timestamp
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Expanding train = everything before test_start; test = [test_start, test_end)."""
    ts = df["hour_ts"]
    train = df.loc[ts < test_start]
    test = df.loc[(ts >= test_start) & (ts < test_end)]
    if train.empty or test.empty:
        raise ValueError(f"empty fold: train={len(train)} test={len(test)} at {test_start}")
    if train["hour_ts"].max() >= test["hour_ts"].min():
        raise AssertionError("train reaches into test window")
    return train, test.reset_index(drop=True)


# ----------------------------------------------------------------------- baselines


def persistence_with_fallback(test: pd.DataFrame) -> tuple[np.ndarray, int]:
    """lag_1h, falling back to lag_168h where lag_1h is NULL (previous hour was an outage).

    score_ok guarantees lag_168h, so every masked row gets a prediction.
    """
    lag1 = test["lag_1h"].to_numpy(dtype="float64")
    missing = np.isnan(lag1)
    pred = np.where(missing, test["lag_168h"].to_numpy(dtype="float64"), lag1)
    return pred, int(missing.sum())


# ------------------------------------------------------------------------- scoring


def daily_block_bootstrap(
    day: np.ndarray,
    abs_err_a: np.ndarray,
    abs_err_b: np.ndarray,
    *,
    n_boot: int = 2000,
    seed: int = 0,
) -> dict[str, float]:
    """CI for MAE(a) − MAE(b), resampling whole calendar days (keeps within-day correlation)."""
    days, inv = np.unique(day, return_inverse=True)
    n_days = len(days)
    sum_a = np.bincount(inv, weights=abs_err_a, minlength=n_days)
    sum_b = np.bincount(inv, weights=abs_err_b, minlength=n_days)
    cnt = np.bincount(inv, minlength=n_days).astype("float64")
    point = float(sum_a.sum() / cnt.sum() - sum_b.sum() / cnt.sum())
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, n_days, size=(n_boot, n_days))
    w = np.zeros((n_boot, n_days))
    np.add.at(w, (np.arange(n_boot)[:, None], idx), 1.0)
    tot = w @ cnt
    diffs = (w @ sum_a - w @ sum_b) / tot
    return {
        "diff": point,
        "ci_lo": float(np.quantile(diffs, 0.025)),
        "ci_hi": float(np.quantile(diffs, 0.975)),
        "n_days": int(n_days),
        "frac_boot_a_better": float((diffs < 0).mean()),
    }


def score(y: np.ndarray, pred: np.ndarray) -> dict[str, float]:
    m = regression_metrics(y, pred, pred_floor=PRED_FLOOR)
    m["mae_over_mean"] = m["mae"] / m["mean_y"] if m["mean_y"] else float("nan")
    return m


# ------------------------------------------------------------------------ fitting


def fit_predict_fold(
    train: pd.DataFrame,
    test: pd.DataFrame,
    *,
    params: dict[str, dict[str, Any]],
    log=print,
) -> tuple[dict[str, np.ndarray], dict[str, Any]]:
    info: dict[str, Any] = {"fit_rows": int(len(train))}
    preds: dict[str, np.ndarray] = {}

    pers, n_fb = persistence_with_fallback(test)
    preds["persistence"] = pers
    info["persistence_lag168_fallback_rows"] = n_fb
    preds["weekly_naive"] = test["lag_168h"].to_numpy(dtype="float64")
    preds["station_how_4w"] = test[STATION_HOW_4W_COL].to_numpy(dtype="float64")

    p = params["poisson_station"]
    cols = [*POISSON_FEATURES, "start_station_id"]
    tr = train if len(train) <= p["fit_cap"] else train.sample(
        n=p["fit_cap"], random_state=p["random_state"]
    )
    info["poisson_station_fit_rows"] = int(len(tr))
    t0 = time.time()
    glm = build_poisson("station", alpha=p["alpha"])
    glm.fit(tr[cols], tr[TARGET])
    preds["poisson_station"] = np.asarray(glm.predict(test[cols]), dtype="float64")
    info["poisson_station_seconds"] = round(time.time() - t0, 1)
    log(f"    poisson_station fit {len(tr):,} rows in {info['poisson_station_seconds']:.0f}s")
    del glm, tr
    gc.collect()

    for name, feats in (("gbm_dayahead_poisson", DAY_AHEAD_FEATURES), ("gbm_full_poisson", GBM_FEATURES)):
        g = params[name]
        t0 = time.time()
        model = build_gbm(
            loss="poisson",
            max_iter=g["trees"],
            learning_rate=g["learning_rate"],
            max_leaf_nodes=g["max_leaf_nodes"],
        )
        model.fit(train[feats], train[TARGET])
        preds[name] = np.asarray(model.predict(test[feats]), dtype="float64")
        info[f"{name}_seconds"] = round(time.time() - t0, 1)
        log(f"    {name} fit {len(train):,} rows in {info[f'{name}_seconds']:.0f}s")
        del model
        gc.collect()

    for name, pred in preds.items():
        if len(pred) != len(test) or np.isnan(pred).any():
            raise AssertionError(f"{name}: bad predictions (len/NaN)")
    return preds, info


def evaluate_fold(
    spec: dict[str, str],
    train: pd.DataFrame,
    test: pd.DataFrame,
    preds: dict[str, np.ndarray],
) -> dict[str, Any]:
    y = test[TARGET].to_numpy(dtype="float64")
    stations = test["start_station_id"].to_numpy()
    tiers = assign_volume_tiers(train)
    tier = pd.Series(stations).map(tiers).fillna("new_after_train").to_numpy()
    day = test["hour_ts"].dt.floor("D").to_numpy()
    bias = tuning_bias(spec["test_start"], spec["test_end"])
    base = {k: spec[k] for k in ("fold", "season", "test_start", "test_end")}
    base["tuning_bias"] = bias

    overall, by_tier = [], []
    for name, pred in preds.items():
        family, horizon = MODEL_META[name]
        overall.append({**base, "model": name, "family": family, "horizon": horizon, **score(y, pred)})
        for t in np.unique(tier):
            sel = tier == t
            by_tier.append({**base, "model": name, "volume_tier": t, **score(y[sel], pred[sel])})

    paired = []
    ref_err = np.abs(y - preds[REFERENCE])
    for name, pred in preds.items():
        if name == REFERENCE:
            continue
        bs = daily_block_bootstrap(day, np.abs(y - pred), ref_err)
        paired.append({**base, "model": name, "vs": REFERENCE, **bs})

    return {"overall": overall, "by_tier": by_tier, "paired": paired}


# ------------------------------------------------------------------------- loading


def load_frame(smoke: bool = False) -> pd.DataFrame:
    import duckdb

    sel = ", ".join(f"f.{c}" for c in LOAD_COLS) + ", h.station_how_4w"
    where = "f.score_ok AND h.station_how_4w IS NOT NULL"
    if smoke:
        # 60 stations, keeps full history so lags/expanding windows stay realistic.
        where += " AND f.start_station_id IN (SELECT DISTINCT start_station_id FROM features_v2026 ORDER BY 1 LIMIT 60)"
    con = duckdb.connect(str(V2026_DB_PATH), read_only=True)
    try:
        con.execute("SET enable_progress_bar = false")
        df = con.execute(
            f"""
            SELECT {sel}
            FROM features_v2026 f
            JOIN station_how_4w h
              ON h.start_station_id = f.start_station_id AND h.hour_ts = f.hour_ts
            WHERE {where}
            ORDER BY f.hour_ts, f.start_station_id
            """
        ).fetchdf()
    finally:
        con.close()
    df["hour_ts"] = pd.to_datetime(df["hour_ts"])
    for c in df.columns:
        if c == "hour_ts":
            continue
        df[c] = df[c].astype("int64" if c in INT_COLS else "float32")
    return df


# --------------------------------------------------------------------- summarizing


def summarize(overall: pd.DataFrame, paired: pd.DataFrame) -> pd.DataFrame:
    rows = []
    ref = overall.loc[overall["model"] == REFERENCE].set_index("fold")["mae"]
    for model, part in overall.groupby("model"):
        mae = part.set_index("fold")["mae"]
        rel = part.set_index("fold")["mae_over_mean"]
        row = {
            "model": model,
            "family": part["family"].iloc[0],
            "horizon": part["horizon"].iloc[0],
            "n_folds": int(len(mae)),
            "mae_mean": float(mae.mean()),
            "mae_std": float(mae.std(ddof=0)),
            "mae_over_mean_mean": float(rel.mean()),
            "mean_mae_minus_ref": float((mae - ref.reindex(mae.index)).mean()),
        }
        if model == REFERENCE:
            row["n_folds_beats_ref"] = np.nan
            row["n_folds_sig_better"] = np.nan
            row["n_folds_sig_worse"] = np.nan
        else:
            pm = paired[paired["model"] == model]
            row["n_folds_beats_ref"] = int((pm["diff"] < 0).sum())
            row["n_folds_sig_better"] = int((pm["ci_hi"] < 0).sum())
            row["n_folds_sig_worse"] = int((pm["ci_lo"] > 0).sum())
        rows.append(row)
    return pd.DataFrame(rows).sort_values("mae_mean").reset_index(drop=True)


def write_report(out: Path, overall: pd.DataFrame, by_tier: pd.DataFrame,
                 paired: pd.DataFrame, summary: pd.DataFrame, fold_info: pd.DataFrame) -> None:
    order = [f["fold"] for f in FOLDS if f["fold"] in set(overall["fold"])]
    piv = overall.pivot_table(index="fold", columns="model", values="mae")
    meta = overall.drop_duplicates("fold").set_index("fold")[["season", "tuning_bias", "n", "mean_y"]]
    piv = meta.join(piv).reindex(order)
    g = paired[paired["model"] == HEADLINE].set_index("fold")[
        ["diff", "ci_lo", "ci_hi", "n_days", "frac_boot_a_better"]
    ].reindex(order)
    gt = by_tier[by_tier["model"].isin([HEADLINE, REFERENCE])].pivot_table(
        index=["fold", "volume_tier"], columns="model", values="mae"
    )
    gt["gbm_minus_how4w"] = gt[HEADLINE] - gt[REFERENCE]
    tier_wins = (
        gt.reset_index().groupby("volume_tier")["gbm_minus_how4w"]
        .agg(folds="count", gbm_wins=lambda s: int((s < 0).sum()), mean_diff="mean")
    )
    md = [
        "# Phase C — v2026 rolling-origin backtest",
        "",
        "Expanding train from 2024-01; two-month test windows; shared mask "
        "`score_ok ∧ station_how_4w` on fit and test rows. Hyperparameters locked from Phase C "
        "(tuned on Jun–Jul 2026). `tuning_bias`: **clean** = Aug–Sep 2026 only; "
        "**tuning_window** = scored on the tuning months; **params_from_later_data** = earlier "
        "folds use settings chosen with later data (mild optimistic bias).",
        "",
        "## MAE by fold",
        "",
        piv.round(4).to_markdown(),
        "",
        f"## {HEADLINE} − {REFERENCE} (MAE), 95% CI from daily-block bootstrap",
        "",
        "Negative = GBM better. `frac_boot_a_better` = share of bootstrap draws where GBM wins.",
        "",
        g.round(4).to_markdown(),
        "",
        "## Summary across folds",
        "",
        summary.round(4).to_markdown(index=False),
        "",
        f"## {HEADLINE} vs {REFERENCE} by volume tier (tiers from each fold's train)",
        "",
        tier_wins.round(4).to_markdown(),
        "",
        "## Fold fit details",
        "",
        fold_info.to_markdown(index=False),
        "",
    ]
    (out / "REVIEW_backtest.md").write_text("\n".join(md), encoding="utf-8")


def collect(out: Path) -> None:
    files = sorted(out.glob("fold_*.json"))
    if not files:
        print("no finished folds to summarize")
        return
    parts = [json.loads(p.read_text(encoding="utf-8")) for p in files]
    overall = pd.DataFrame([r for p in parts for r in p["overall"]])
    by_tier = pd.DataFrame([r for p in parts for r in p["by_tier"]])
    paired = pd.DataFrame([r for p in parts for r in p["paired"]])
    fold_info = pd.DataFrame([{"fold": p["fold"], **p["info"]} for p in parts])
    summary = summarize(overall, paired)
    overall.to_csv(out / "backtest_fold_metrics.csv", index=False)
    by_tier.to_csv(out / "backtest_fold_by_tier.csv", index=False)
    paired.to_csv(out / "backtest_paired_vs_how4w.csv", index=False)
    fold_info.to_csv(out / "backtest_fold_info.csv", index=False)
    summary.to_csv(out / "backtest_summary.csv", index=False)
    (out / "backtest_notes.json").write_text(
        json.dumps(
            {
                "locked_params": LOCKED_PARAMS,
                "tuning_window": TUNING_WINDOW,
                "folds": FOLDS,
                "mask": "score_ok AND station_how_4w IS NOT NULL (fit and test)",
                "pred_floor_for_poisson_deviance": PRED_FLOOR,
                "persistence": "lag_1h, lag_168h fallback where lag_1h NULL",
                "bootstrap": "2000 draws, resample calendar days, seed 0",
                "folds_finished": [p["fold"] for p in parts],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    write_report(out, overall, by_tier, paired, summary, fold_info)
    print(summary.round(4).to_string(index=False))


# ---------------------------------------------------------------------------- main


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--folds", nargs="*", help="subset of fold names")
    ap.add_argument("--force", action="store_true", help="re-run finished folds")
    ap.add_argument("--summarize-only", action="store_true")
    ap.add_argument("--smoke", action="store_true", help="60 stations, 20 trees, 200k GLM rows")
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args(argv)

    validate_folds(FOLDS)
    out = args.out or REPORT_DIR
    out.mkdir(parents=True, exist_ok=True)
    if args.summarize_only:
        collect(out)
        return

    params = json.loads(json.dumps(LOCKED_PARAMS))
    if args.smoke:
        for k in ("gbm_full_poisson", "gbm_dayahead_poisson"):
            params[k]["trees"] = 20
        params["poisson_station"]["fit_cap"] = 200_000

    wanted = set(args.folds) if args.folds else None
    specs = [f for f in FOLDS if wanted is None or f["fold"] in wanted]
    if wanted and len(specs) != len(wanted):
        raise SystemExit(f"unknown folds: {sorted(wanted - {f['fold'] for f in FOLDS})}")
    todo = [f for f in specs if args.force or not (out / f"fold_{f['fold']}.json").exists()]
    if not todo:
        print("all requested folds already finished")
        collect(out)
        return

    t_load = time.time()
    df = load_frame(smoke=args.smoke)
    print(f"loaded {len(df):,} rows in {time.time() - t_load:.0f}s; "
          f"mem ~{df.memory_usage(deep=True).sum() / 1e9:.2f} GB", flush=True)

    pred_dir = (out / "preds") if args.smoke else PRED_DIR
    pred_dir.mkdir(parents=True, exist_ok=True)
    for spec in todo:
        t0 = time.time()
        ts0, ts1 = pd.Timestamp(spec["test_start"]), pd.Timestamp(spec["test_end"])
        print(f"\n=== {spec['fold']} ({spec['season']}, {tuning_bias(spec['test_start'], spec['test_end'])}): "
              f"train < {ts0.date()} | test [{ts0.date()}, {ts1.date()}) ===", flush=True)
        train, test = split_fold(df, ts0, ts1)
        print(f"    train {len(train):,} rows | test {len(test):,} rows", flush=True)
        try:
            preds, info = fit_predict_fold(train, test, params=params,
                                           log=lambda s: print(s, flush=True))
            result = evaluate_fold(spec, train, test, preds)
        except Exception:
            (out / f"fold_{spec['fold']}_error.txt").write_text(traceback.format_exc(), encoding="utf-8")
            raise
        info["test_rows"] = int(len(test))
        info["seconds_total"] = round(time.time() - t0, 1)
        result["fold"] = spec["fold"]
        result["info"] = info
        (out / f"fold_{spec['fold']}.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        pd.DataFrame(
            {"start_station_id": test["start_station_id"], "hour_ts": test["hour_ts"],
             "y": test[TARGET], **{k: v.astype("float32") for k, v in preds.items()}}
        ).to_parquet(pred_dir / f"fold_{spec['fold']}.parquet", index=False)
        for r in result["overall"]:
            if r["model"] in (HEADLINE, REFERENCE):
                print(f"    {r['model']:>18}: MAE {r['mae']:.4f}  MAE/mean {r['mae_over_mean']:.3f}", flush=True)
        g = next(p for p in result["paired"] if p["model"] == HEADLINE)
        print(f"    GBM - how4w:{g['diff']:+.4f} [{g['ci_lo']:+.4f}, {g['ci_hi']:+.4f}] "
              f"({info['seconds_total']:.0f}s)", flush=True)
        del train, test, preds
        gc.collect()

    collect(out)


if __name__ == "__main__":
    main()
