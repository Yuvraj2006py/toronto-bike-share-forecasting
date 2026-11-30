"""Phase C: gbm_dayahead_poisson + gbm_full_poisson (stop before backtest).

- Shared mask: score_ok ∧ station_how_4w IS NOT NULL
- Tune tree count / learning_rate / max_leaf_nodes on val only
- No sklearn internal early stopping
- Refit on train+val; score test once
- Reports MAE, RMSE, Poisson deviance, MAE/mean, by volume tier
- new_after_train: compare models within subset only

Run:
    python -m src.v2026.phase_c_gbm
"""

from __future__ import annotations

import gc
import json
import time
import traceback
from typing import Any

import joblib
import numpy as np
import pandas as pd

from src.db import PROJECT_ROOT
from src.fair_eval import STATION_HOW_4W_COL, assign_volume_tiers
from src.modeling import (
    DAY_AHEAD_FEATURES,
    GBM_FEATURES,
    TARGET,
    build_gbm,
    regression_metrics,
)
from src.v2026.phase_c_baselines_poisson import (
    assign_split_v2026,
    ensure_station_how_4w,
    station_seen_flags,
)
from src.v2026.phase_c_reporting import mae_over_mean, poc_vs_v2026_row, with_mae_over_mean
from src.v2026.paths import (
    TEST_END,
    TEST_START,
    TRAIN_END,
    V2026_DB_PATH,
)

REPORT_DIR = PROJECT_ROOT / "reports" / "v2026" / "phase_c"
MODELS_DIR = PROJECT_ROOT / "models" / "v2026"

POC_MEAN_Y = 1.4546604309510007
POC_GBM = {
    "gbm_dayahead_poisson": {"mae": 1.003, "rmse": 1.851, "poisson_deviance": 1.384},
    "gbm_full_poisson": {"mae": 0.874, "rmse": 1.668, "poisson_deviance": 1.077},
}

# Tuning grid (val only). Tree count chosen via staged_predict up to MAX_TREES.
LEARNING_RATES = [0.05, 0.1]
MAX_LEAF_NODES = [31, 63]
MAX_TREES = 500
TUNE_TRAIN_CAP = 3_000_000  # memory-safe val tuning; final refit prefers full fit
STAGE_EVERY = 25


def load_gbm_frame() -> tuple[pd.DataFrame, dict]:
    import duckdb

    con = duckdb.connect(str(V2026_DB_PATH))
    try:
        ensure_station_how_4w(con)
        summary = con.execute(
            """
            SELECT
                (SELECT COUNT(*) FROM features_v2026) AS n_input,
                (
                    SELECT COUNT(*)
                    FROM features_v2026 f
                    JOIN station_how_4w h
                      ON h.start_station_id = f.start_station_id
                     AND h.hour_ts = f.hour_ts
                    WHERE f.score_ok AND h.station_how_4w IS NOT NULL
                ) AS n_score_ok_and_how4w
            """
        ).fetchdf().iloc[0].to_dict()
        summary = {k: int(v) for k, v in summary.items()}
        summary["mask"] = "score_ok AND station_how_4w IS NOT NULL"

        cols = [
            "f.start_station_id",
            "f.hour_ts",
            "f.departures",
            "f.hour_of_day",
            "f.day_of_week",
            "f.month",
            "f.is_weekend",
            "f.is_holiday",
            "f.lag_1h",
            "f.lag_24h",
            "f.lag_168h",
            "f.roll_mean_24h",
            "f.roll_std_24h",
            "f.roll_mean_168h",
            "f.roll_std_168h",
            "f.temp_c",
            "f.precip_mm",
            "f.wind_speed_kmh",
            "h.station_how_4w",
        ]
        print("Loading GBM shared-mask frame…")
        df = con.execute(
            f"""
            SELECT {", ".join(cols)}
            FROM features_v2026 f
            JOIN station_how_4w h
              ON h.start_station_id = f.start_station_id
             AND h.hour_ts = f.hour_ts
            WHERE f.score_ok AND h.station_how_4w IS NOT NULL
            """
        ).fetchdf()
    finally:
        con.close()

    df["hour_ts"] = pd.to_datetime(df["hour_ts"])
    float_cols = [
        c
        for c in GBM_FEATURES + [TARGET, STATION_HOW_4W_COL]
        if c in df.columns and c not in ("hour_of_day", "day_of_week", "month")
    ]
    for c in float_cols:
        df[c] = df[c].astype("float32")
    df["split"] = assign_split_v2026(df["hour_ts"])
    print(f"Loaded {len(df):,} rows; mem ~{df.memory_usage(deep=True).sum() / 1e9:.2f} GB")
    return df, summary


def pick_trees_from_staged(
    model, X_val: pd.DataFrame, y_val: np.ndarray
) -> tuple[int, list[dict]]:
    curve = []
    best_iter = STAGE_EVERY
    best_mae = float("inf")
    for i, staged in enumerate(model.staged_predict(X_val), start=1):
        if i % STAGE_EVERY != 0 and i != model.n_iter_:
            continue
        m = regression_metrics(y_val, np.asarray(staged, dtype="float64"))
        curve.append({"iteration": i, "mae": m["mae"], "poisson_deviance": m["poisson_deviance"]})
        if m["mae"] < best_mae:
            best_mae = m["mae"]
            best_iter = i
    return int(best_iter), curve


def tune_gbm(
    name: str,
    features: list[str],
    train: pd.DataFrame,
    val: pd.DataFrame,
) -> dict[str, Any]:
    y_val = val[TARGET].to_numpy(dtype="float64")
    tune_train = train
    if len(tune_train) > TUNE_TRAIN_CAP:
        tune_train = train.sample(n=TUNE_TRAIN_CAP, random_state=42)
        print(f"  {name}: tuning on {len(tune_train):,} of {len(train):,} train rows")

    trials = []
    best: dict[str, Any] | None = None
    for lr in LEARNING_RATES:
        for leaves in MAX_LEAF_NODES:
            t0 = time.time()
            model = build_gbm(
                loss="poisson",
                max_iter=MAX_TREES,
                learning_rate=lr,
                max_leaf_nodes=leaves,
            )
            model.fit(tune_train[features], tune_train[TARGET])
            n_trees, curve = pick_trees_from_staged(model, val[features], y_val)
            # Re-score at selected tree count via staged
            pred_at_best = None
            for i, staged in enumerate(model.staged_predict(val[features]), start=1):
                if i == n_trees:
                    pred_at_best = np.asarray(staged, dtype="float64")
                    break
            assert pred_at_best is not None
            m = with_mae_over_mean(regression_metrics(y_val, pred_at_best))
            trial = {
                "model": name,
                "learning_rate": lr,
                "max_leaf_nodes": leaves,
                "best_trees": n_trees,
                "tune_train_rows": int(len(tune_train)),
                "fit_seconds": time.time() - t0,
                **{k: m[k] for k in ("mae", "rmse", "poisson_deviance", "mae_over_mean")},
                "curve": curve,
            }
            trials.append(trial)
            print(
                f"  {name} lr={lr} leaves={leaves}: best_trees={n_trees} "
                f"val MAE={m['mae']:.4f} ({trial['fit_seconds']:.0f}s)"
            )
            if best is None or trial["mae"] < best["mae"]:
                best = trial
            del model, pred_at_best
            gc.collect()

    assert best is not None
    return {"best": best, "trials": trials}


def fit_largest(
    name: str,
    features: list[str],
    fit: pd.DataFrame,
    *,
    learning_rate: float,
    max_leaf_nodes: int,
    max_iter: int,
) -> tuple[Any, int, str]:
    """Refit on full train+val; fall back to largest subsample if OOM."""
    attempts = [len(fit)]
    for n in (12_000_000, 8_000_000, 4_000_000):
        if n < len(fit):
            attempts.append(n)

    last_err = None
    for n in attempts:
        rows = fit if n >= len(fit) else fit.sample(n=n, random_state=7)
        note = (
            "full train+val shared-mask"
            if n >= len(fit)
            else f"subsample n={n:,} random_state=7 of {len(fit):,} (OOM fallback)"
        )
        try:
            print(f"  {name}: refit attempt {len(rows):,} rows ({note})…")
            t0 = time.time()
            model = build_gbm(
                loss="poisson",
                max_iter=max_iter,
                learning_rate=learning_rate,
                max_leaf_nodes=max_leaf_nodes,
            )
            model.fit(rows[features], rows[TARGET])
            print(f"  {name}: refit ok in {time.time() - t0:.0f}s")
            return model, int(len(rows)), note
        except Exception as exc:  # noqa: BLE001
            last_err = f"{type(exc).__name__}: {exc}"
            print(f"  {name}: failed ({last_err})")
            del rows
            gc.collect()
    raise RuntimeError(f"{name}: all refit attempts failed; last={last_err}")


def main() -> None:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    MODELS_DIR.mkdir(parents=True, exist_ok=True)

    df, mask_summary = load_gbm_frame()
    train = df[df["split"] == "train"].copy()
    val = df[df["split"] == "val"].copy()
    test = df[df["split"] == "test"].copy()
    fit = df[df["split"].isin(["train", "val"])].copy()
    del df
    gc.collect()
    print(
        f"rows train={len(train):,} val={len(val):,} test={len(test):,} "
        f"fit={len(fit):,}"
    )

    tiers = assign_volume_tiers(train)
    seen = station_seen_flags(train, test)

    specs = [
        ("gbm_dayahead_poisson", DAY_AHEAD_FEATURES, "1 day"),
        ("gbm_full_poisson", GBM_FEATURES, "1 hour"),
    ]

    tune_summary: dict[str, Any] = {}
    all_curves = []
    preds: dict[str, np.ndarray] = {}
    row_counts: dict[str, Any] = {
        "mask": mask_summary,
        "train": int(len(train)),
        "val": int(len(val)),
        "test": int(len(test)),
        "fit_universe_train_val": int(len(fit)),
        "baselines": {
            "weekly_naive": "all test shared-mask rows (no fit)",
            "station_how_4w": "all test shared-mask rows (no parametric fit)",
        },
        "poisson_refit_stop1": {
            "method": "fit.sample(n=4_000_000, random_state=1)",
            "fit_rows": 4_000_000,
            "universe": int(len(fit)),
        },
        "gbm": {},
    }

    for name, features, horizon in specs:
        print(f"\n=== Tuning {name} ({horizon}) ===")
        result = tune_gbm(name, features, train, val)
        best = result["best"]
        tune_summary[name] = {
            "horizon": horizon,
            "features": features,
            "best": {k: v for k, v in best.items() if k != "curve"},
            "n_trials": len(result["trials"]),
        }
        for t in result["trials"]:
            for pt in t["curve"]:
                all_curves.append(
                    {
                        "model": name,
                        "learning_rate": t["learning_rate"],
                        "max_leaf_nodes": t["max_leaf_nodes"],
                        **pt,
                    }
                )

        model, n_fit, fit_note = fit_largest(
            name,
            features,
            fit,
            learning_rate=best["learning_rate"],
            max_leaf_nodes=best["max_leaf_nodes"],
            max_iter=best["best_trees"],
        )
        pred = np.asarray(model.predict(test[features]), dtype="float64")
        preds[name] = pred
        joblib.dump(model, MODELS_DIR / f"{name}.joblib")
        row_counts["gbm"][name] = {
            "tune_train_rows": best["tune_train_rows"],
            "tune_train_cap": TUNE_TRAIN_CAP,
            "refit_rows": n_fit,
            "refit_note": fit_note,
            "learning_rate": best["learning_rate"],
            "max_leaf_nodes": best["max_leaf_nodes"],
            "trees": best["best_trees"],
            "horizon": horizon,
            "features": features,
        }
        del model
        gc.collect()

    # Merge with existing baseline/poisson test preds from CSVs for combined tables?
    # Recompute metrics for GBM only; then append into overall tables.
    y = test[TARGET].to_numpy(dtype="float64")
    stations = test["start_station_id"].to_numpy()

    overall_rows = []
    tier_rows = []
    seen_rows = []
    for name, pred in preds.items():
        m = with_mae_over_mean(regression_metrics(y, pred))
        m["model"] = name
        overall_rows.append(m)

        frame = pd.DataFrame(
            {
                "start_station_id": stations,
                "y": y,
                "pred": pred,
                "volume_tier": tiers.reindex(stations).to_numpy(),
                "seen_group": seen.to_numpy(),
            }
        )
        for tier, g in frame.groupby("volume_tier"):
            tm = with_mae_over_mean(
                regression_metrics(g["y"].to_numpy(), g["pred"].to_numpy())
            )
            tm.update({"model": name, "volume_tier": tier})
            tier_rows.append(tm)
        for grp, g in frame.groupby("seen_group"):
            sm = with_mae_over_mean(
                regression_metrics(g["y"].to_numpy(), g["pred"].to_numpy())
            )
            sm.update({"model": name, "seen_group": grp})
            seen_rows.append(sm)

    gbm_overall = pd.DataFrame(overall_rows)
    gbm_tier = pd.DataFrame(tier_rows)
    gbm_seen = pd.DataFrame(seen_rows)

    # Append into existing CSVs if present
    def merge_csv(path, new_df, key="model"):
        if path.exists():
            old = pd.read_csv(path)
            keep = old[~old[key].isin(new_df[key])]
            out = pd.concat([keep, new_df], ignore_index=True)
        else:
            out = new_df
        out.to_csv(path, index=False)
        return out

    overall = merge_csv(REPORT_DIR / "test_metrics_overall.csv", gbm_overall)
    by_tier = merge_csv(REPORT_DIR / "test_metrics_by_tier.csv", gbm_tier)
    by_seen = merge_csv(REPORT_DIR / "test_metrics_by_seen.csv", gbm_seen)

    new_only = by_seen.loc[by_seen["seen_group"] == "new_after_train"].copy()
    new_only = new_only.sort_values("mae")
    new_only.to_csv(REPORT_DIR / "test_metrics_new_after_train_only.csv", index=False)

    pd.DataFrame(all_curves).to_csv(REPORT_DIR / "gbm_val_tuning_curves.csv", index=False)
    (REPORT_DIR / "gbm_best_params.json").write_text(
        json.dumps(tune_summary, indent=2), encoding="utf-8"
    )
    (REPORT_DIR / "model_row_counts.json").write_text(
        json.dumps(row_counts, indent=2), encoding="utf-8"
    )

    # Update POC comparison including GBM
    v_mean = float(y.mean())
    cmp_path = REPORT_DIR / "poc_vs_v2026_comparison.csv"
    if cmp_path.exists():
        cmp = pd.read_csv(cmp_path)
        cmp = cmp[~cmp["model"].isin(POC_GBM.keys())]
    else:
        cmp = pd.DataFrame()
    extra = []
    for model, poc in POC_GBM.items():
        hit = gbm_overall.loc[gbm_overall["model"] == model]
        if len(hit) == 0:
            continue
        extra.append(
            poc_vs_v2026_row(
                model=model,
                poc_mae=poc["mae"],
                poc_rmse=poc["rmse"],
                poc_poisson_deviance=poc["poisson_deviance"],
                poc_mean_y=POC_MEAN_Y,
                v_mae=float(hit["mae"].iloc[0]),
                v_rmse=float(hit["rmse"].iloc[0]),
                v_poisson_deviance=float(hit["poisson_deviance"].iloc[0]),
                v_mean_y=v_mean,
            )
        )
    cmp = pd.concat([cmp, pd.DataFrame(extra)], ignore_index=True)
    cmp.to_csv(cmp_path, index=False)

    meta = {
        "stop": "GBM test results done; rolling-origin backtest NOT run",
        "split": {
            "train_end": TRAIN_END,
            "val": "2026-06-01 → 2026-07-31",
            "test": f"{TEST_START} → {TEST_END}",
        },
        "tune_grid": {
            "learning_rates": LEARNING_RATES,
            "max_leaf_nodes": MAX_LEAF_NODES,
            "max_trees": MAX_TREES,
            "tune_train_cap": TUNE_TRAIN_CAP,
            "early_stopping": False,
        },
        "best": {k: v["best"] for k, v in tune_summary.items()},
        "row_counts": row_counts,
        "test_mean_y": v_mean,
        "poc_sep2024_mean_y": POC_MEAN_Y,
    }
    (REPORT_DIR / "gbm_metadata.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

    md = [
        "# Phase C stop — GBM test results (before backtest)",
        "",
        "## Setup (VERIFIED)",
        "",
        f"- Split: train through **{TRAIN_END}**; val Jun–Jul 2026; test Aug–Sep 2026",
        "- Tuned on val only (trees via staged_predict; lr; max_leaf_nodes); "
        "**no** sklearn early stopping",
        "- Refit on train+val (or largest feasible subsample if OOM); scored test once",
        "- Shared mask: `score_ok ∧ station_how_4w IS NOT NULL`",
        "",
        f"Test mean_y: **{v_mean:.5f}** (POC Sep-2024: **{POC_MEAN_Y:.5f}**)",
        "",
        "## Best params",
        "",
        "```json",
        json.dumps({k: v["best"] for k, v in tune_summary.items()}, indent=2),
        "```",
        "",
        "## Row counts",
        "",
        "```json",
        json.dumps(row_counts["gbm"], indent=2),
        "```",
        "",
        "## Test metrics (GBM)",
        "",
        gbm_overall[
            ["model", "n", "mae", "rmse", "poisson_deviance", "mean_y", "mae_over_mean", "mean_pred"]
        ].to_markdown(index=False),
        "",
        "## By volume tier (MAE)",
        "",
        gbm_tier.pivot_table(index="model", columns="volume_tier", values="mae").to_markdown(),
        "",
        "## new_after_train only (within-subset ranking — do not compare to overall MAE)",
        "",
        new_only[
            ["model", "n", "mae", "rmse", "poisson_deviance", "mean_y", "mae_over_mean"]
        ].to_markdown(index=False),
        "",
        "## POC vs v2026 (incl. MAE/mean)",
        "",
        cmp.to_markdown(index=False),
        "",
        "## Not in this stop",
        "",
        "- Rolling-origin backtest (winter/spring folds)",
        "",
    ]
    (REPORT_DIR / "REVIEW_gbm.md").write_text("\n".join(md), encoding="utf-8")
    print("\n".join(md))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        (REPORT_DIR / "gbm_run_error.txt").write_text(traceback.format_exc(), encoding="utf-8")
        raise
