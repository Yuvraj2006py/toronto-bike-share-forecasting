"""Phase C stop-1: baselines + Poisson on v2026 (no GBM yet).

Split: train → 2026-05-31; val Jun–Jul 2026; test Aug–Sep 2026.
Tune on val only; refit train+val; score test once.
Shared mask: score_ok AND station_how_4w present (fair comparison).

Run:
    python -m src.v2026.phase_c_baselines_poisson
"""

from __future__ import annotations

import json
import time

import duckdb
import joblib
import numpy as np
import pandas as pd

from src.db import PROJECT_ROOT
from src.fair_eval import (
    STATION_HOW_4W_COL,
    assign_volume_tiers,
    station_how_4w_predict,
    weekly_naive_predict,
)
from src.modeling import (
    POISSON_FEATURES,
    TARGET,
    build_poisson,
    regression_metrics,
)
from src.v2026.paths import (
    TEST_END,
    TEST_START,
    TRAIN_END,
    V2026_DB_PATH,
)

REPORT_DIR = PROJECT_ROOT / "reports" / "v2026" / "phase_c"
MODELS_DIR = PROJECT_ROOT / "models" / "v2026"

POC_SEP_2024 = {
    # From reports/phase4/findings.md — VERIFIED against that file
    "weekly_naive": {"mae": 1.080, "rmse": 2.238, "poisson_deviance": 6.477},
    "poisson_interact": {"mae": 1.102, "rmse": 1.988, "poisson_deviance": 1.646},
    "poisson_station": {"mae": 0.948, "rmse": 1.836, "poisson_deviance": 1.277},
    "station_how_mean_poc_note": 0.951,
}


def assign_split_v2026(hour_ts: pd.Series) -> pd.Series:
    ts = pd.to_datetime(hour_ts)
    return pd.Series(
        np.where(
            ts <= pd.Timestamp(f"{TRAIN_END} 23:59:59"),
            "train",
            np.where(ts < pd.Timestamp(TEST_START), "val", "test"),
        ),
        index=hour_ts.index,
    )


def ensure_station_how_4w(con: duckdb.DuckDBPyConnection) -> None:
    print("Computing station_how_4w in DuckDB…")
    con.execute("DROP TABLE IF EXISTS station_how_4w")
    con.execute(
        """
        CREATE TABLE station_how_4w AS
        WITH base AS (
            SELECT
                start_station_id,
                hour_ts,
                CASE WHEN in_service THEN departures ELSE NULL END AS d_hist
            FROM features_v2026
        ),
        lags AS (
            SELECT
                b.start_station_id,
                b.hour_ts,
                l168.d_hist AS w1,
                l336.d_hist AS w2,
                l504.d_hist AS w3,
                l672.d_hist AS w4
            FROM base b
            LEFT JOIN base l168
              ON l168.start_station_id = b.start_station_id
             AND l168.hour_ts = b.hour_ts - INTERVAL 168 HOUR
            LEFT JOIN base l336
              ON l336.start_station_id = b.start_station_id
             AND l336.hour_ts = b.hour_ts - INTERVAL 336 HOUR
            LEFT JOIN base l504
              ON l504.start_station_id = b.start_station_id
             AND l504.hour_ts = b.hour_ts - INTERVAL 504 HOUR
            LEFT JOIN base l672
              ON l672.start_station_id = b.start_station_id
             AND l672.hour_ts = b.hour_ts - INTERVAL 672 HOUR
        )
        SELECT
            start_station_id,
            hour_ts,
            CASE
                WHEN (
                    (w1 IS NOT NULL)::INT + (w2 IS NOT NULL)::INT
                    + (w3 IS NOT NULL)::INT + (w4 IS NOT NULL)::INT
                ) >= 2
                THEN (
                    COALESCE(w1, 0) + COALESCE(w2, 0)
                    + COALESCE(w3, 0) + COALESCE(w4, 0)
                )::DOUBLE / (
                    (w1 IS NOT NULL)::INT + (w2 IS NOT NULL)::INT
                    + (w3 IS NOT NULL)::INT + (w4 IS NOT NULL)::INT
                )
                ELSE NULL
            END AS station_how_4w
        FROM lags
        """
    )


def load_modeling_frame() -> tuple[pd.DataFrame, dict]:
    con = duckdb.connect(str(V2026_DB_PATH))
    try:
        ensure_station_how_4w(con)
        summary = con.execute(
            """
            SELECT
                (SELECT COUNT(*) FROM features_v2026) AS n_input,
                (SELECT SUM(score_ok)::BIGINT FROM features_v2026) AS n_score_ok,
                (
                    SELECT COUNT(*)
                    FROM features_v2026 f
                    JOIN station_how_4w h
                      ON h.start_station_id = f.start_station_id
                     AND h.hour_ts = f.hour_ts
                    WHERE f.score_ok AND h.station_how_4w IS NOT NULL
                ) AS n_score_ok_and_how4w,
                (
                    SELECT COUNT(*)
                    FROM features_v2026 f
                    LEFT JOIN station_how_4w h
                      ON h.start_station_id = f.start_station_id
                     AND h.hour_ts = f.hour_ts
                    WHERE f.score_ok AND h.station_how_4w IS NULL
                ) AS n_dropped_missing_how4w_among_score_ok
            """
        ).fetchdf().iloc[0].to_dict()
        summary = {k: int(v) for k, v in summary.items()}
        summary["mask"] = "score_ok AND station_how_4w IS NOT NULL"
        summary["claim"] = "VERIFIED"

        print("Loading shared-mask rows into pandas…")
        df = con.execute(
            """
            SELECT
                f.start_station_id,
                f.hour_ts,
                f.departures,
                f.in_service,
                f.score_ok,
                f.hour_of_day,
                f.day_of_week,
                f.is_weekend,
                f.is_holiday,
                f.lag_168h,
                f.temp_c,
                f.precip_mm,
                h.station_how_4w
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
    for c in ("departures", "lag_168h", "temp_c", "precip_mm", STATION_HOW_4W_COL):
        df[c] = df[c].astype("float32")
    df["split"] = assign_split_v2026(df["hour_ts"])
    print(f"Loaded {len(df):,} shared-mask rows")
    return df, summary


def station_seen_flags(train: pd.DataFrame, scored: pd.DataFrame) -> pd.Series:
    seen = set(train["start_station_id"].unique())
    return scored["start_station_id"].map(
        lambda s: "seen_in_train" if s in seen else "new_after_train"
    )


def metrics_table(
    y: np.ndarray,
    preds: dict[str, np.ndarray],
    *,
    stations: np.ndarray,
    tiers: pd.Series,
    seen_flag: pd.Series,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    overall_rows = []
    for name, pred in preds.items():
        m = regression_metrics(y, pred)
        m["model"] = name
        overall_rows.append(m)
    overall = pd.DataFrame(overall_rows)

    tier_rows = []
    for name, pred in preds.items():
        frame = pd.DataFrame(
            {
                "start_station_id": stations,
                "y": y,
                "pred": pred,
                "volume_tier": tiers.reindex(stations).to_numpy(),
            }
        )
        for tier, g in frame.groupby("volume_tier"):
            m = regression_metrics(g["y"].to_numpy(), g["pred"].to_numpy())
            m.update({"model": name, "volume_tier": tier})
            tier_rows.append(m)
    by_tier = pd.DataFrame(tier_rows)

    seen_rows = []
    for name, pred in preds.items():
        frame = pd.DataFrame({"y": y, "pred": pred, "seen_group": seen_flag.to_numpy()})
        for grp, g in frame.groupby("seen_group"):
            m = regression_metrics(g["y"].to_numpy(), g["pred"].to_numpy())
            m.update({"model": name, "seen_group": grp})
            seen_rows.append(m)
    by_seen = pd.DataFrame(seen_rows)
    return overall, by_tier, by_seen


def main() -> None:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    MODELS_DIR.mkdir(parents=True, exist_ok=True)

    masked, mask_summary = load_modeling_frame()
    (REPORT_DIR / "shared_mask_summary.json").write_text(
        json.dumps(mask_summary, indent=2), encoding="utf-8"
    )
    print("Mask:", mask_summary)

    train = masked[masked["split"] == "train"]
    val = masked[masked["split"] == "val"]
    test = masked[masked["split"] == "test"]
    fit = masked[masked["split"].isin(["train", "val"])]
    print(
        f"rows train={len(train):,} val={len(val):,} test={len(test):,} "
        f"fit(train+val)={len(fit):,}"
    )

    tiers = assign_volume_tiers(train)
    tiers.to_csv(REPORT_DIR / "volume_tiers_train.csv", header=True)

    print("Tuning Poisson alpha on val…")
    alphas = [1e-5, 1e-4, 1e-3]
    tune_rows = []
    best_alpha = {"interact": 1e-4, "station": 1e-4}
    for variant in ("interact", "station"):
        feats = (
            POISSON_FEATURES
            if variant == "interact"
            else [*POISSON_FEATURES, "start_station_id"]
        )
        best_mae = float("inf")
        for alpha in alphas:
            t0 = time.time()
            model = build_poisson(variant, alpha=alpha)
            tr = train
            if len(tr) > 2_000_000:
                tr = tr.sample(n=2_000_000, random_state=0)
            model.fit(tr[feats], tr[TARGET])
            pred = np.asarray(model.predict(val[feats]), dtype="float64")
            m = regression_metrics(val[TARGET].to_numpy(), pred)
            m.update(
                {
                    "variant": variant,
                    "alpha": alpha,
                    "fit_seconds": time.time() - t0,
                    "train_rows_used": len(tr),
                }
            )
            tune_rows.append(m)
            print(f"  {variant} alpha={alpha}: val MAE {m['mae']:.4f}")
            if m["mae"] < best_mae:
                best_mae = m["mae"]
                best_alpha[variant] = alpha
    pd.DataFrame(tune_rows).to_csv(REPORT_DIR / "poisson_val_tuning.csv", index=False)
    (REPORT_DIR / "poisson_best_alpha.json").write_text(
        json.dumps(best_alpha, indent=2), encoding="utf-8"
    )

    print("Refitting on train+val; scoring test…")
    preds: dict[str, np.ndarray] = {
        "weekly_naive": weekly_naive_predict(test),
        "station_how_4w": station_how_4w_predict(test),
    }
    unseen_notes = {
        "weekly_naive": "Uses lag_168h only — works for unseen stations if they have 168h history on the shared mask.",
        "station_how_4w": "Needs ≥2 of 4 prior same-HOW weeks; no station ID parameters.",
        "poisson_interact": "No station one-hot; unseen stations use shared calendar/weather/lag coefficients only.",
        "poisson_station": "OneHotEncoder(handle_unknown='ignore') — unseen station IDs get zero station dummies.",
    }

    for variant, name in [("interact", "poisson_interact"), ("station", "poisson_station")]:
        feats = (
            POISSON_FEATURES
            if variant == "interact"
            else [*POISSON_FEATURES, "start_station_id"]
        )
        t0 = time.time()
        model = build_poisson(variant, alpha=best_alpha[variant])
        # Cap fit size for memory; still score full test.
        fit_rows = fit
        if len(fit_rows) > 4_000_000:
            fit_rows = fit_rows.sample(n=4_000_000, random_state=1)
            print(f"  {name}: fitting on subsample {len(fit_rows):,} of {len(fit):,}")
        model.fit(fit_rows[feats], fit_rows[TARGET])
        pred = np.asarray(model.predict(test[feats]), dtype="float64")
        preds[name] = pred
        joblib.dump(model, MODELS_DIR / f"{name}.joblib")
        print(f"  {name}: fit {time.time() - t0:.0f}s")

    y = test[TARGET].to_numpy(dtype="float64")
    stations = test["start_station_id"].to_numpy()
    seen = station_seen_flags(train, test)
    overall, by_tier, by_seen = metrics_table(
        y, preds, stations=stations, tiers=tiers, seen_flag=seen
    )
    overall.to_csv(REPORT_DIR / "test_metrics_overall.csv", index=False)
    by_tier.to_csv(REPORT_DIR / "test_metrics_by_tier.csv", index=False)
    by_seen.to_csv(REPORT_DIR / "test_metrics_by_seen.csv", index=False)

    cmp_rows = []
    for model, poc in POC_SEP_2024.items():
        if model == "station_how_mean_poc_note":
            continue
        row = {
            "model": model,
            "poc_sep2024_mae": poc["mae"],
            "poc_sep2024_rmse": poc["rmse"],
            "poc_sep2024_poisson_deviance": poc["poisson_deviance"],
        }
        hit = overall.loc[overall["model"] == model]
        if len(hit):
            row.update(
                {
                    "v2026_augsep2026_mae": float(hit["mae"].iloc[0]),
                    "v2026_augsep2026_rmse": float(hit["rmse"].iloc[0]),
                    "v2026_augsep2026_poisson_deviance": float(
                        hit["poisson_deviance"].iloc[0]
                    ),
                    "mae_delta": float(hit["mae"].iloc[0]) - poc["mae"],
                    "mae_worse": bool(float(hit["mae"].iloc[0]) > poc["mae"]),
                }
            )
        cmp_rows.append(row)
    how = overall.loc[overall["model"] == "station_how_4w"]
    if len(how):
        cmp_rows.append(
            {
                "model": "station_how_4w_vs_poc_how_mean",
                "poc_sep2024_mae": POC_SEP_2024["station_how_mean_poc_note"],
                "v2026_augsep2026_mae": float(how["mae"].iloc[0]),
                "mae_delta": float(how["mae"].iloc[0])
                - POC_SEP_2024["station_how_mean_poc_note"],
                "mae_worse": bool(
                    float(how["mae"].iloc[0]) > POC_SEP_2024["station_how_mean_poc_note"]
                ),
                "note": "POC reported station_how_mean not how_4w — ASSUMED comparable",
            }
        )
    cmp = pd.DataFrame(cmp_rows)
    cmp.to_csv(REPORT_DIR / "poc_vs_v2026_comparison.csv", index=False)

    n_new = int((seen == "new_after_train").sum())
    n_seen = int((seen == "seen_in_train").sum())
    meta = {
        "split": {
            "train_end": TRAIN_END,
            "val": "2026-06-01 → 2026-07-31",
            "test": f"{TEST_START} → {TEST_END}",
        },
        "mask": mask_summary,
        "best_alpha": best_alpha,
        "test_rows": int(len(test)),
        "test_seen_in_train_rows": n_seen,
        "test_new_after_train_rows": n_new,
        "unseen_station_handling": unseen_notes,
        "outage_threshold_hours": 336,
        "stop": "baselines + Poisson only; GBM not run",
        "claims": {
            "poc_metrics_source": "VERIFIED from reports/phase4/findings.md",
            "v2026_metrics": "VERIFIED from this run",
            "how4w_vs_how_mean": "ASSUMED comparable baseline family",
        },
    }
    (REPORT_DIR / "baselines_poisson_metadata.json").write_text(
        json.dumps(meta, indent=2), encoding="utf-8"
    )

    md = [
        "# Phase C stop — baselines + Poisson (before GBM)",
        "",
        "## Setup (VERIFIED)",
        "",
        f"- Split: train through **{TRAIN_END}**; val Jun–Jul 2026; test Aug–Sep 2026",
        "- Tuned Poisson `alpha` on val only; refit on train+val; scored test once",
        "- Shared mask: `score_ok ∧ station_how_4w IS NOT NULL`",
        "- Outage threshold: **336h (14 days)** after winter/quiet audit",
        "",
        f"Mask kept **{mask_summary['n_score_ok_and_how4w']:,}** / {mask_summary['n_input']:,} rows.",
        "",
        "## Test metrics overall (Aug–Sep 2026)",
        "",
        overall[
            ["model", "n", "mae", "rmse", "poisson_deviance", "mean_y", "mean_pred"]
        ].to_markdown(index=False),
        "",
        "## By volume tier (MAE)",
        "",
        by_tier.pivot_table(index="model", columns="volume_tier", values="mae").to_markdown(),
        "",
        "## Seen in train vs new after train",
        "",
        by_seen.to_markdown(index=False),
        "",
        f"Test rows: seen_in_train={n_seen:,}, new_after_train={n_new:,}",
        "",
        "### How models handle unseen stations",
        "",
    ]
    for k, v in unseen_notes.items():
        md.append(f"- **{k}**: {v}")
    md += [
        "",
        "## vs old Sep-2024 POC",
        "",
        cmp.to_markdown(index=False),
        "",
        "`mae_worse=true` means Aug–Sep 2026 MAE is **higher** than POC Sep-2024. "
        "Windows/weather/masks differ — not a pure bake-off.",
        "",
        "## Not in this stop",
        "",
        "- GBM models",
        "- Rolling-origin backtest",
        "",
    ]
    (REPORT_DIR / "REVIEW_baselines_poisson.md").write_text("\n".join(md), encoding="utf-8")
    print("\n".join(md))


if __name__ == "__main__":
    main()
