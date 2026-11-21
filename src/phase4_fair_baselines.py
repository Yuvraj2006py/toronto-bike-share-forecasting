"""Score baselines + GBM on the September holdout under the shared mask.

Writes ``reports/phase4_fair/`` tables. Poisson deviance uses the shared
``PRED_FLOOR`` from ``src.modeling`` for every method.

Run from project root:
    python -m src.phase4_fair_baselines
"""

from __future__ import annotations

import json

import joblib
import numpy as np
import pandas as pd

from src.db import PROJECT_ROOT
from src.fair_eval import (
    add_station_how_4w,
    aggregate_mase_by_tier,
    assert_identical_row_set,
    assign_volume_tiers,
    mase_exclusion_summary,
    per_station_mae,
    per_station_mase,
    persistence_predict,
    score_predictions,
    shared_scoring_mask,
    station_how_4w_predict,
    weekly_naive_predict,
)
from src.modeling import (
    GBM_FEATURES,
    PRED_FLOOR,
    TARGET,
    TRAIN_END,
    VAL_END,
    StationHourOfWeekMean,
    build_gbm,
    load_features,
)

REPORT_DIR = PROJECT_ROOT / "reports" / "phase4_fair"
GBM_PATH = PROJECT_ROOT / "models" / "gbm_full_poisson.joblib"
GBM_FULL_TREES = 450


def main() -> None:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    print("loading features_2024…")
    df = load_features()
    df = add_station_how_4w(df)

    train = df[df["hour_ts"] < VAL_END].reset_index(drop=True)
    test_all = df[df["hour_ts"] >= VAL_END].reset_index(drop=True)
    n_test_all = len(test_all)

    keep, mask_summary = shared_scoring_mask(test_all)
    test = test_all.loc[keep].reset_index(drop=True)
    mask_summary["slice"] = "September holdout (hour_ts >= 2024-09-01)"
    mask_summary["n_before_mask"] = n_test_all
    mask_summary["train_end_exclusive"] = str(VAL_END.date())
    mask_summary["legacy_train_end_for_reference"] = str(TRAIN_END.date())
    mask_summary["pred_floor_for_poisson_deviance"] = PRED_FLOOR
    mask_summary["pred_floor_note"] = (
        "MAE/RMSE use raw predictions; Poisson deviance clips every method to PRED_FLOOR"
    )

    drop_profile = build_drop_profile(df, test_all, keep)
    with open(REPORT_DIR / "baseline_sep_drop_profile.json", "w", encoding="utf-8") as f:
        json.dump(drop_profile, f, indent=2, default=str)

    y = test[TARGET].to_numpy()
    stations = test["start_station_id"].to_numpy()

    how_mean = StationHourOfWeekMean().fit(train)
    gbm = load_or_fit_gbm(train)
    preds: dict[str, np.ndarray] = {
        "persistence": persistence_predict(test),
        "weekly_naive": weekly_naive_predict(test),
        "station_how_4w": station_how_4w_predict(test),
        "station_how_mean": how_mean.predict(test),
        "gbm_full_poisson": np.asarray(gbm.predict(test[GBM_FEATURES]), dtype="float64"),
    }
    assert_identical_row_set({name: test for name in preds})

    meta = {
        "persistence": ("baseline", "1 hour"),
        "weekly_naive": ("baseline", "1 week"),
        "station_how_4w": ("baseline", "~4 weeks"),
        "station_how_mean": ("baseline", "train-to-date"),
        "gbm_full_poisson": ("gbm", "1 hour"),
    }
    rows = []
    for name, pred in preds.items():
        family, horizon = meta[name]
        rows.append({"model": name, "family": family, "horizon": horizon, **score_predictions(y, pred)})
    results = pd.DataFrame(rows).sort_values("mae").reset_index(drop=True)

    tiers = assign_volume_tiers(train)
    base_4w = preds["station_how_4w"]
    base_persist = preds["persistence"]
    base_4w_mae = per_station_mae(y, base_4w, stations)
    base_persist_mae = per_station_mae(y, base_persist, stations)

    mase_tables = []
    for name, pred in preds.items():
        model_mae = per_station_mae(y, pred, stations)
        for scale_name, mase, base_mae, baseline_pred in (
            ("station_how_4w", per_station_mase(model_mae, base_4w_mae), base_4w_mae, base_4w),
            ("persistence", per_station_mase(model_mae, base_persist_mae), base_persist_mae, base_persist),
        ):
            excl = mase_exclusion_summary(base_mae)
            tier_table = aggregate_mase_by_tier(
                mase,
                tiers,
                y=y,
                model_pred=pred,
                baseline_pred=baseline_pred,
                station_ids=stations,
            )
            tier_table.insert(0, "model", name)
            tier_table.insert(1, "mase_scale", scale_name)
            tier_table["n_excluded_stations"] = excl["n_excluded_baseline_mae_le_eps"]
            mase_tables.append(tier_table)

    mase_by_tier = pd.concat(mase_tables, ignore_index=True)

    results.to_csv(REPORT_DIR / "baseline_sep_shared_mask.csv", index=False)
    mase_by_tier.to_csv(REPORT_DIR / "baseline_sep_mase_by_tier.csv", index=False)
    with open(REPORT_DIR / "baseline_sep_mask_summary.json", "w", encoding="utf-8") as f:
        json.dump(mask_summary, f, indent=2)

    print("\nDrop profile (September):")
    print(json.dumps(drop_profile, indent=2, default=str))
    print("\nShared mask:")
    print(json.dumps(mask_summary, indent=2))
    print(f"\nMetrics on shared mask (PRED_FLOOR={PRED_FLOOR} for deviance only):")
    cols = [
        "model",
        "horizon",
        "n",
        "mae",
        "rmse",
        "poisson_deviance",
        "frac_pred_at_or_below_floor",
        "mean_pred",
    ]
    print(results[cols].round(4).to_string(index=False))
    print("\nMASE (primary=station mean; secondary=pooled) scale=station_how_4w:")
    primary = mase_by_tier[mase_by_tier["mase_scale"] == "station_how_4w"]
    print(primary.round(4).to_string(index=False))
    print(f"\nwrote {REPORT_DIR}")


def load_or_fit_gbm(train: pd.DataFrame):
    if GBM_PATH.exists():
        print(f"loading {GBM_PATH.name}")
        return joblib.load(GBM_PATH)
    print(f"fitting gbm_full_poisson ({GBM_FULL_TREES} trees) on Jan–Aug…")
    model = build_gbm(loss="poisson", max_iter=GBM_FULL_TREES)
    model.fit(train[GBM_FEATURES], train[TARGET])
    return model


def build_drop_profile(df: pd.DataFrame, test_all: pd.DataFrame, keep: pd.Series) -> dict:
    dropped = test_all.loc[~keep].copy()
    kept = test_all.loc[keep].copy()
    hist = (
        df[df["hour_ts"] < VAL_END]
        .groupby("start_station_id")
        .agg(n_train_hours=("hour_ts", "size"), train_departures=(TARGET, "sum"))
    )
    gaps = (
        df.sort_values(["start_station_id", "hour_ts"])
        .groupby("start_station_id")["hour_ts"]
        .diff()
        .dropna()
    )
    gap_hours = gaps.dt.total_seconds() / 3600.0
    dense = {
        "n_gaps_ne_1h": int((gap_hours != 1.0).sum()),
        "max_gap_hours": float(gap_hours.max()) if len(gap_hours) else None,
        "conclusion": "dense_zero_filled" if int((gap_hours != 1.0).sum()) == 0 else "has_gaps",
    }

    dropped = dropped.join(hist, on="start_station_id")
    kept = kept.join(hist, on="start_station_id")
    dropped["new_station_lt_4w_train"] = dropped["n_train_hours"].fillna(0) < 672
    q33 = float(hist["train_departures"].quantile(1 / 3))
    hod_d = dropped["hour_of_day"]
    hod_k = kept["hour_of_day"]
    return {
        "dense_spine": dense,
        "n_dropped": int(len(dropped)),
        "n_kept": int(len(kept)),
        "dropped_new_station_lt_4w_train": int(dropped["new_station_lt_4w_train"].sum()),
        "dropped_established": int((~dropped["new_station_lt_4w_train"]).sum()),
        "frac_dropped_rows_new_station": float(dropped["new_station_lt_4w_train"].mean()),
        "q33_train_departures": q33,
        "frac_dropped_rows_bottom_third_volume": float(
            (dropped["train_departures"].fillna(0) <= q33).mean()
        ),
        "frac_kept_rows_bottom_third_volume": float(
            (kept["train_departures"].fillna(0) <= q33).mean()
        ),
        "median_train_departures_stations_in_dropped": float(
            dropped.groupby("start_station_id")["train_departures"].first().median()
        ),
        "median_train_departures_stations_in_kept": float(
            kept.groupby("start_station_id")["train_departures"].first().median()
        ),
        "dropped_frac_night_0_5": float(((hod_d >= 0) & (hod_d <= 5)).mean()),
        "kept_frac_night_0_5": float(((hod_k >= 0) & (hod_k <= 5)).mean()),
        "dropped_frac_am_peak_7_9": float(((hod_d >= 7) & (hod_d <= 9)).mean()),
        "kept_frac_am_peak_7_9": float(((hod_k >= 7) & (hod_k <= 9)).mean()),
        "interpretation": (
            "NaN lags on a dense spine mean insufficient history (cold-start / young station), "
            "not zero demand. Zero demand is stored as departures=0 with non-null lags."
        ),
    }


if __name__ == "__main__":
    main()
