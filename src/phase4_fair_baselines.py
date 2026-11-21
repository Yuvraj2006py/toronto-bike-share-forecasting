"""Phase 1 / commit group 1: score baselines on the September holdout under the shared mask.

Does not fit GBM/Poisson yet — that lands with the backtest runner. Writes
``reports/phase4_fair/`` preview tables with real numbers.

Run from project root:
    python -m src.phase4_fair_baselines
"""

from __future__ import annotations

import json

import pandas as pd

from src.db import PROJECT_ROOT
from src.fair_eval import (
    STATION_HOW_4W_COL,
    add_station_how_4w,
    aggregate_mase_by_tier,
    apply_shared_mask,
    assert_identical_row_set,
    assign_volume_tiers,
    mase_exclusion_summary,
    per_station_mae,
    per_station_mase,
    persistence_predict,
    score_predictions,
    station_how_4w_predict,
    weekly_naive_predict,
)
from src.modeling import TARGET, TRAIN_END, VAL_END, StationHourOfWeekMean, load_features

REPORT_DIR = PROJECT_ROOT / "reports" / "phase4_fair"


def main() -> None:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    print("loading features_2024…")
    df = load_features()
    df = add_station_how_4w(df)

    # Preview uses the locked Sep holdout; train for HOW-mean / tiers = Jan–Aug only.
    train = df[df["hour_ts"] < VAL_END].reset_index(drop=True)
    test_all = df[df["hour_ts"] >= VAL_END].reset_index(drop=True)
    n_test_all = len(test_all)

    test, mask_summary = apply_shared_mask(test_all)
    mask_summary["slice"] = "September holdout (hour_ts >= 2024-09-01)"
    mask_summary["n_before_mask"] = n_test_all
    mask_summary["train_end_exclusive"] = str(VAL_END.date())
    mask_summary["legacy_train_end_for_reference"] = str(TRAIN_END.date())

    y = test[TARGET].to_numpy()
    stations = test["start_station_id"].to_numpy()

    how_mean = StationHourOfWeekMean().fit(train)
    preds = {
        "persistence": persistence_predict(test),
        "weekly_naive": weekly_naive_predict(test),
        "station_how_4w": station_how_4w_predict(test),
        "station_how_mean": how_mean.predict(test),
    }
    assert_identical_row_set({name: test for name in preds})

    rows = []
    for name, pred in preds.items():
        m = score_predictions(y, pred)
        rows.append({"model": name, "family": "baseline", "horizon": _horizon(name), **m})
    results = pd.DataFrame(rows).sort_values("mae").reset_index(drop=True)

    tiers = assign_volume_tiers(train)
    base_4w_mae = per_station_mae(y, preds["station_how_4w"], stations)
    base_persist_mae = per_station_mae(y, preds["persistence"], stations)

    mase_tables = []
    for name, pred in preds.items():
        model_mae = per_station_mae(y, pred, stations)
        mase_4w = per_station_mase(model_mae, base_4w_mae)
        mase_persist = per_station_mase(model_mae, base_persist_mae)
        for scale_name, mase, base_mae in (
            ("station_how_4w", mase_4w, base_4w_mae),
            ("persistence", mase_persist, base_persist_mae),
        ):
            excl = mase_exclusion_summary(base_mae)
            tier_table = aggregate_mase_by_tier(mase, tiers)
            tier_table.insert(0, "model", name)
            tier_table.insert(1, "mase_scale", scale_name)
            tier_table["n_excluded_stations"] = excl["n_excluded_baseline_mae_le_eps"]
            mase_tables.append(tier_table)

    mase_by_tier = pd.concat(mase_tables, ignore_index=True)

    results.to_csv(REPORT_DIR / "baseline_sep_shared_mask.csv", index=False)
    mase_by_tier.to_csv(REPORT_DIR / "baseline_sep_mase_by_tier.csv", index=False)
    with open(REPORT_DIR / "baseline_sep_mask_summary.json", "w", encoding="utf-8") as f:
        json.dump(mask_summary, f, indent=2)

    print("\nShared mask (September candidates):")
    print(json.dumps(mask_summary, indent=2))
    print("\nBaseline MAE on shared mask (lower is better):")
    print(results[["model", "horizon", "n", "mae", "rmse", "poisson_deviance"]].round(4).to_string(index=False))
    print("\nMASE by volume tier (primary scale = station_how_4w):")
    primary = mase_by_tier[mase_by_tier["mase_scale"] == "station_how_4w"]
    print(primary.round(4).to_string(index=False))
    print(f"\nwrote {REPORT_DIR}")


def _horizon(name: str) -> str:
    return {
        "persistence": "1 hour",
        "weekly_naive": "1 week",
        "station_how_4w": "~4 weeks",
        "station_how_mean": "train-to-date",
    }[name]


if __name__ == "__main__":
    main()
