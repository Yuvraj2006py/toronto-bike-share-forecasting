"""Rolling-origin fair backtest (2024 only) under the shared scoring mask.

Folds: train through month k, test month k+1, for test months May–Sep.
Hyperparameters (GBM tree counts) were tuned on August, so May–Aug folds carry
an optimistic bias; September is the clean post-tuning holdout.

Run from project root:
    python -m src.phase4_fair_backtest
"""

from __future__ import annotations

import json
import time
from typing import Any

import numpy as np
import pandas as pd

from src.db import PROJECT_ROOT
from src.fair_eval import (
    add_station_how_4w,
    assert_identical_row_set,
    assign_volume_tiers,
    persistence_predict,
    score_predictions,
    shared_scoring_mask,
    station_how_4w_predict,
    weekly_naive_predict,
)
from src.modeling import (
    DAY_AHEAD_FEATURES,
    GBM_FEATURES,
    POISSON_FEATURES,
    PRED_FLOOR,
    TARGET,
    StationHourOfWeekMean,
    build_gbm,
    build_poisson,
    load_features,
)

REPORT_DIR = PROJECT_ROOT / "reports" / "phase4_fair"

# Locked from Phase 4 August tuning — not re-tuned per fold.
GBM_FULL_TREES = 450
GBM_DAYAHEAD_TREES = 100

# Expanding train; test is [train_end, test_end).
FOLDS: list[dict[str, Any]] = [
    {"fold": "may", "train_end": "2024-05-01", "test_end": "2024-06-01"},
    {"fold": "jun", "train_end": "2024-06-01", "test_end": "2024-07-01"},
    {"fold": "jul", "train_end": "2024-07-01", "test_end": "2024-08-01"},
    {"fold": "aug", "train_end": "2024-08-01", "test_end": "2024-09-01"},
    {"fold": "sep", "train_end": "2024-09-01", "test_end": "2024-10-01"},
]

MODEL_META = {
    "persistence": ("baseline", "1 hour"),
    "weekly_naive": ("baseline", "1 week"),
    "station_how_4w": ("baseline", "~4 weeks"),
    "station_how_mean": ("baseline", "train-to-date"),
    "poisson_station": ("poisson", "1 week"),
    "gbm_dayahead_poisson": ("gbm", "1 day"),
    "gbm_full_poisson": ("gbm", "1 hour"),
}


def fold_has_aug_tuning_bias(fold_name: str) -> bool:
    """True when August tuning could optimistically affect this fold's score."""
    return fold_name in {"may", "jun", "jul", "aug"}


def split_fold(
    df: pd.DataFrame, train_end: pd.Timestamp, test_end: pd.Timestamp
) -> tuple[pd.DataFrame, pd.DataFrame]:
    train = df[df["hour_ts"] < train_end].reset_index(drop=True)
    test = df[(df["hour_ts"] >= train_end) & (df["hour_ts"] < test_end)].reset_index(drop=True)
    if train.empty or test.empty:
        raise ValueError(f"empty fold train/test for {train_end} → {test_end}")
    # No test row may appear in train.
    overlap = train.merge(
        test[["start_station_id", "hour_ts"]],
        on=["start_station_id", "hour_ts"],
        how="inner",
    )
    if len(overlap):
        raise AssertionError(f"train/test overlap: {len(overlap)} rows")
    return train, test


def fit_predict_fold(train: pd.DataFrame, test: pd.DataFrame) -> dict[str, np.ndarray]:
    how_mean = StationHourOfWeekMean().fit(train)
    poisson = build_poisson("station")
    tr_pois = train[train["lag_168h"].notna()]
    poisson.fit(tr_pois[[*POISSON_FEATURES, "start_station_id"]], tr_pois[TARGET])

    gbm_full = build_gbm(loss="poisson", max_iter=GBM_FULL_TREES)
    gbm_full.fit(train[GBM_FEATURES], train[TARGET])
    gbm_day = build_gbm(loss="poisson", max_iter=GBM_DAYAHEAD_TREES)
    gbm_day.fit(train[DAY_AHEAD_FEATURES], train[TARGET])

    return {
        "persistence": persistence_predict(test),
        "weekly_naive": weekly_naive_predict(test),
        "station_how_4w": station_how_4w_predict(test),
        "station_how_mean": how_mean.predict(test),
        "poisson_station": np.asarray(
            poisson.predict(test[[*POISSON_FEATURES, "start_station_id"]]), dtype="float64"
        ),
        "gbm_dayahead_poisson": np.asarray(
            gbm_day.predict(test[DAY_AHEAD_FEATURES]), dtype="float64"
        ),
        "gbm_full_poisson": np.asarray(gbm_full.predict(test[GBM_FEATURES]), dtype="float64"),
    }


def main() -> None:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    print("loading features_2024…")
    df = add_station_how_4w(load_features())

    fold_rows: list[dict[str, Any]] = []
    paired_rows: list[dict[str, Any]] = []
    mask_rows: list[dict[str, Any]] = []

    for spec in FOLDS:
        train_end = pd.Timestamp(spec["train_end"])
        test_end = pd.Timestamp(spec["test_end"])
        fold = spec["fold"]
        print(f"\n=== fold {fold}: train < {train_end.date()} | test [{train_end.date()}, {test_end.date()}) ===")
        train, test_all = split_fold(df, train_end, test_end)
        keep, mask_summary = shared_scoring_mask(test_all)
        test = test_all.loc[keep].reset_index(drop=True)
        mask_rows.append(
            {
                "fold": fold,
                "train_end": str(train_end.date()),
                "test_end": str(test_end.date()),
                "aug_tuning_bias": fold_has_aug_tuning_bias(fold),
                **{k: mask_summary[k] for k in ("n_input", "n_kept", "n_dropped")},
            }
        )
        print(
            f"  mask kept {mask_summary['n_kept']:,} / {mask_summary['n_input']:,} "
            f"(dropped {mask_summary['n_dropped']:,})"
        )

        t0 = time.time()
        preds = fit_predict_fold(train, test)
        print(f"  fit+predict in {time.time() - t0:.0f}s")
        assert_identical_row_set({name: test for name in preds})

        # Tiers from this fold's training months only.
        _ = assign_volume_tiers(train)
        y = test[TARGET].to_numpy()
        metrics_by_model = {name: score_predictions(y, pred) for name, pred in preds.items()}
        how4_mae = float(metrics_by_model["station_how_4w"]["mae"])
        for name, m in metrics_by_model.items():
            family, horizon = MODEL_META[name]
            fold_rows.append(
                {
                    "fold": fold,
                    "train_end": str(train_end.date()),
                    "test_end": str(test_end.date()),
                    "aug_tuning_bias": fold_has_aug_tuning_bias(fold),
                    "model": name,
                    "family": family,
                    "horizon": horizon,
                    **m,
                    "mae_minus_station_how_4w": float(m["mae"] - how4_mae),
                }
            )

        gbm_mae = float(metrics_by_model["gbm_full_poisson"]["mae"])
        paired_rows.append(
            {
                "fold": fold,
                "aug_tuning_bias": fold_has_aug_tuning_bias(fold),
                "gbm_full_poisson_mae": gbm_mae,
                "station_how_4w_mae": how4_mae,
                "gbm_minus_how4w": gbm_mae - how4_mae,
                "gbm_beats_how4w": gbm_mae < how4_mae,
            }
        )

    fold_metrics = pd.DataFrame(fold_rows)
    paired = pd.DataFrame(paired_rows)
    masks = pd.DataFrame(mask_rows)

    summary = summarize_folds(fold_metrics, paired)
    notes = {
        "pred_floor_for_poisson_deviance": PRED_FLOOR,
        "gbm_full_trees": GBM_FULL_TREES,
        "gbm_dayahead_trees": GBM_DAYAHEAD_TREES,
        "hyperparameter_bias": (
            "GBM tree counts were chosen from August validation curves. "
            "Folds may/jun/jul evaluate earlier months with those later-tuned settings "
            "(optimistic bias). Fold aug scores the same month used for tuning "
            "(optimistic bias). Fold sep is the clean post-tuning holdout."
        ),
        "shared_mask": "every model/baseline scored on identical rows per fold",
    }

    fold_metrics.to_csv(REPORT_DIR / "backtest_fold_metrics.csv", index=False)
    paired.to_csv(REPORT_DIR / "backtest_gbm_vs_how4w.csv", index=False)
    masks.to_csv(REPORT_DIR / "backtest_fold_masks.csv", index=False)
    summary.to_csv(REPORT_DIR / "backtest_summary.csv", index=False)
    with open(REPORT_DIR / "backtest_notes.json", "w", encoding="utf-8") as f:
        json.dump(notes, f, indent=2)

    print("\n=== paired GBM − station_how_4w (MAE) ===")
    print(paired.round(4).to_string(index=False))
    print("\n=== summary across folds ===")
    print(summary.round(4).to_string(index=False))
    print(f"\n{notes['hyperparameter_bias']}")
    print(f"wrote {REPORT_DIR}")


def summarize_folds(fold_metrics: pd.DataFrame, paired: pd.DataFrame) -> pd.DataFrame:
    rows = []
    how4_by_fold = fold_metrics.loc[
        fold_metrics["model"] == "station_how_4w", ["fold", "mae"]
    ].set_index("fold")["mae"]
    for model, part in fold_metrics.groupby("model"):
        mae = part.set_index("fold")["mae"]
        aligned_how4 = how4_by_fold.reindex(mae.index)
        if model == "station_how_4w":
            beats = 0
            beats_note = "reference_baseline"
        else:
            beats = int((mae < aligned_how4).sum())
            beats_note = "folds_mae_lt_how4w"
        rows.append(
            {
                "model": model,
                "family": part["family"].iloc[0],
                "horizon": part["horizon"].iloc[0],
                "mae_mean": float(mae.mean()),
                "mae_std": float(mae.std(ddof=0)),
                "mae_min": float(mae.min()),
                "mae_max": float(mae.max()),
                "n_folds": int(len(mae)),
                "n_folds_beats_station_how_4w": beats,
                "beats_note": beats_note,
                "mean_mae_minus_how4w": float((mae - aligned_how4).mean()),
            }
        )
    summary = pd.DataFrame(rows).sort_values("mae_mean").reset_index(drop=True)
    summary.attrs["gbm_paired_wins"] = int(paired["gbm_beats_how4w"].sum())
    return summary


if __name__ == "__main__":
    main()
