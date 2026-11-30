"""Refresh POC vs v2026 comparison with mean_y and MAE/mean (no model refit)."""

from __future__ import annotations

import json

import pandas as pd

from src.db import PROJECT_ROOT
from src.v2026.phase_c_reporting import mae_over_mean, poc_vs_v2026_row

REPORT_DIR = PROJECT_ROOT / "reports" / "v2026" / "phase_c"

# VERIFIED: reports/phase4/findings.md + test_results.csv
POC_MEAN_Y = 1.4546604309510007
POC = {
    "weekly_naive": {"mae": 1.080, "rmse": 2.238, "poisson_deviance": 6.477},
    "poisson_interact": {"mae": 1.102, "rmse": 1.988, "poisson_deviance": 1.646},
    "poisson_station": {"mae": 0.948, "rmse": 1.836, "poisson_deviance": 1.277},
    "station_how_mean": {"mae": 0.951, "rmse": None, "poisson_deviance": None},
    "gbm_dayahead_poisson": {"mae": 1.003, "rmse": 1.851, "poisson_deviance": 1.384},
    "gbm_full_poisson": {"mae": 0.874, "rmse": 1.668, "poisson_deviance": 1.077},
}


def main() -> None:
    base = pd.read_csv(REPORT_DIR / "test_metrics_overall.csv")
    base["mae_over_mean"] = [
        mae_over_mean(m, y) for m, y in zip(base["mae"], base["mean_y"])
    ]
    base.to_csv(REPORT_DIR / "test_metrics_overall.csv", index=False)

    by_tier = pd.read_csv(REPORT_DIR / "test_metrics_by_tier.csv")
    by_tier["mae_over_mean"] = [
        mae_over_mean(m, y) for m, y in zip(by_tier["mae"], by_tier["mean_y"])
    ]
    by_tier.to_csv(REPORT_DIR / "test_metrics_by_tier.csv", index=False)

    by_seen = pd.read_csv(REPORT_DIR / "test_metrics_by_seen.csv")
    by_seen["mae_over_mean"] = [
        mae_over_mean(m, y) for m, y in zip(by_seen["mae"], by_seen["mean_y"])
    ]
    by_seen.to_csv(REPORT_DIR / "test_metrics_by_seen.csv", index=False)

    v_mean = float(base["mean_y"].iloc[0])
    cmp_rows = []
    for model, poc in POC.items():
        if model == "station_how_mean":
            hit = base.loc[base["model"] == "station_how_4w"]
            if len(hit) == 0:
                continue
            cmp_rows.append(
                poc_vs_v2026_row(
                    model="station_how_4w_vs_poc_how_mean",
                    poc_mae=poc["mae"],
                    poc_rmse=poc["rmse"],
                    poc_poisson_deviance=poc["poisson_deviance"],
                    poc_mean_y=POC_MEAN_Y,
                    v_mae=float(hit["mae"].iloc[0]),
                    v_rmse=float(hit["rmse"].iloc[0]),
                    v_poisson_deviance=float(hit["poisson_deviance"].iloc[0]),
                    v_mean_y=v_mean,
                    note="POC reported station_how_mean not how_4w — ASSUMED comparable",
                )
            )
            continue
        hit = base.loc[base["model"] == model]
        if len(hit) == 0:
            # GBM not scored yet — leave POC side only as placeholder? skip.
            continue
        cmp_rows.append(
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
    cmp = pd.DataFrame(cmp_rows)
    cmp.to_csv(REPORT_DIR / "poc_vs_v2026_comparison.csv", index=False)

    new_only = by_seen.loc[by_seen["seen_group"] == "new_after_train"].copy()
    new_only = new_only.sort_values("mae")
    new_only.to_csv(REPORT_DIR / "test_metrics_new_after_train_only.csv", index=False)

    means = {
        "v2026_test_mean_y_shared_mask": v_mean,
        "v2026_test_n_shared_mask": int(base["n"].iloc[0]),
        "poc_sep2024_mean_y": POC_MEAN_Y,
        "poc_sep2024_n": 617_518,
        "mean_y_ratio_v2026_over_poc": v_mean / POC_MEAN_Y,
        "claims": {
            "v2026_mean": "VERIFIED from test_metrics_overall.csv (shared mask)",
            "poc_mean": "VERIFIED from reports/phase4/test_results.csv / findings.md (1.455)",
        },
    }
    (REPORT_DIR / "mean_departures_test.json").write_text(
        json.dumps(means, indent=2), encoding="utf-8"
    )

    md = [
        "# Mean departures + scale-free comparison (pre-GBM refresh)",
        "",
        f"- **v2026 test mean_y** (shared `score_ok ∧ how_4w` mask): "
        f"**{v_mean:.5f}** (n={means['v2026_test_n_shared_mask']:,})",
        f"- **POC Sep-2024 mean_y**: **{POC_MEAN_Y:.5f}** (n={means['poc_sep2024_n']:,})",
        f"- Ratio v2026/POC: **{means['mean_y_ratio_v2026_over_poc']:.3f}×** "
        "(volume grew; raw MAE alone overstates degradation)",
        "",
        "## POC vs v2026 (with MAE/mean)",
        "",
        cmp.to_markdown(index=False),
        "",
        "## new_after_train only (compare models within subset — not vs overall MAE)",
        "",
        new_only[
            ["model", "n", "mae", "rmse", "poisson_deviance", "mean_y", "mae_over_mean"]
        ].to_markdown(index=False),
        "",
    ]
    (REPORT_DIR / "MEAN_AND_COMPARISON.md").write_text("\n".join(md), encoding="utf-8")
    print("\n".join(md))


if __name__ == "__main__":
    main()
