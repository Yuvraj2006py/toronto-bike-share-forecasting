"""Fair evaluation helpers: shared scoring mask, 4-week HOW baseline, MASE.

Used by Phase 1 (reports/phase4_fair/). Pure functions + small classes so unit
tests do not need DuckDB.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from src.modeling import (
    GBM_FEATURES,
    PRED_FLOOR,
    TARGET,
    hour_of_week,
    regression_metrics,
)

# Same hour-of-week, one / two / three / four weeks earlier (hourly spine).
WEEK_LAGS_HOURS = (168, 336, 504, 672)
MIN_HOW_4W_WEEKS = 2
STATION_HOW_4W_COL = "station_how_4w"

# Columns that must be non-null so every baseline and model can score the row.
MASK_REQUIRED_COLS = [
    "lag_1h",
    "lag_24h",
    "lag_168h",
    "roll_mean_24h",
    "roll_std_24h",
    "roll_mean_168h",
    "roll_std_168h",
    STATION_HOW_4W_COL,
    "temp_c",
    "precip_mm",
    "wind_speed_kmh",
]

# Station baseline MAE at or below this is treated as undefined for MASE.
MASE_BASELINE_EPS = 1e-6

VOLUME_TIER_LABELS = ("quiet", "mid", "busy")


def add_station_how_4w(df: pd.DataFrame, min_weeks: int = MIN_HOW_4W_WEEKS) -> pd.DataFrame:
    """Add causal 4-week same-hour-of-week mean (needs ``min_weeks`` of the 4 lags).

    Uses row shifts of 168/336/504/672 on the per-station hourly spine so week t−k
    never includes the current hour or any future hour.
    """
    if min_weeks < 1 or min_weeks > len(WEEK_LAGS_HOURS):
        raise ValueError(f"min_weeks must be in 1..{len(WEEK_LAGS_HOURS)}")
    out = df.sort_values(["start_station_id", "hour_ts"]).copy()
    grouped = out.groupby("start_station_id", sort=False)[TARGET]
    week_cols = [grouped.shift(lag).to_numpy(dtype="float64") for lag in WEEK_LAGS_HOURS]
    stacked = np.column_stack(week_cols)
    n_present = np.sum(~np.isnan(stacked), axis=1)
    mean = np.full(len(out), np.nan, dtype="float64")
    ok = n_present >= min_weeks
    if ok.any():
        with np.errstate(all="ignore"):
            mean[ok] = np.nanmean(stacked[ok], axis=1)
    out[STATION_HOW_4W_COL] = mean
    return out


def shared_scoring_mask(df: pd.DataFrame) -> tuple[pd.Series, dict[str, Any]]:
    """Boolean mask + drop report so every method scores the same rows.

    Drop counts per reason can overlap (a row may fail several checks).
    """
    missing = [c for c in MASK_REQUIRED_COLS if c not in df.columns]
    if missing:
        raise KeyError(f"shared_scoring_mask missing columns: {missing}")

    reason_masks = {f"missing_{col}": df[col].isna() for col in MASK_REQUIRED_COLS}
    drop_any = np.zeros(len(df), dtype=bool)
    for failed in reason_masks.values():
        drop_any |= failed.to_numpy()
    keep = pd.Series(~drop_any, index=df.index, name="in_shared_mask")

    summary: dict[str, Any] = {
        "n_input": int(len(df)),
        "n_kept": int(keep.sum()),
        "n_dropped": int((~keep).sum()),
        "drop_counts": {name: int(mask.sum()) for name, mask in reason_masks.items()},
        "required_cols": list(MASK_REQUIRED_COLS),
        "station_how_4w_min_weeks": MIN_HOW_4W_WEEKS,
        "note": "drop_counts overlap — one row can fail multiple checks",
    }
    return keep, summary


def apply_shared_mask(df: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, Any]]:
    keep, summary = shared_scoring_mask(df)
    return df.loc[keep].reset_index(drop=True), summary


def persistence_predict(df: pd.DataFrame) -> np.ndarray:
    return df["lag_1h"].to_numpy(dtype="float64")


def weekly_naive_predict(df: pd.DataFrame) -> np.ndarray:
    return df["lag_168h"].to_numpy(dtype="float64")


def station_how_4w_predict(df: pd.DataFrame) -> np.ndarray:
    if STATION_HOW_4W_COL not in df.columns:
        raise KeyError(f"run add_station_how_4w before predicting; missing {STATION_HOW_4W_COL}")
    return df[STATION_HOW_4W_COL].to_numpy(dtype="float64")


def assert_identical_row_set(frames: dict[str, pd.DataFrame], key_cols: list[str] | None = None) -> None:
    """Raise if scored frames do not share the exact same (station, hour) keys."""
    cols = key_cols or ["start_station_id", "hour_ts"]
    if not frames:
        raise ValueError("no frames to compare")
    keys = None
    for name, frame in frames.items():
        k = frame[cols].copy()
        k["hour_ts"] = pd.to_datetime(k["hour_ts"])
        k = k.sort_values(cols).reset_index(drop=True)
        if keys is None:
            keys = k
            ref = name
            continue
        if len(k) != len(keys) or not k.equals(keys):
            raise AssertionError(
                f"row set for {name!r} differs from {ref!r} "
                f"({len(k)} vs {len(keys)} rows on {cols})"
            )


def per_station_mae(
    y: np.ndarray,
    pred: np.ndarray,
    station_ids: np.ndarray | pd.Series,
) -> pd.Series:
    """MAE for each station (unweighted mean over that station's scored hours)."""
    frame = pd.DataFrame(
        {
            "start_station_id": np.asarray(station_ids),
            "abs_err": np.abs(np.asarray(y, dtype="float64") - np.asarray(pred, dtype="float64")),
        }
    )
    return frame.groupby("start_station_id")["abs_err"].mean().rename("mae")


def per_station_mase(
    model_mae: pd.Series,
    baseline_mae: pd.Series,
    eps: float = MASE_BASELINE_EPS,
) -> pd.Series:
    """Station MASE = model MAE / baseline MAE; undefined when baseline MAE <= eps."""
    aligned_model, aligned_base = model_mae.align(baseline_mae, join="inner")
    out = aligned_model / aligned_base
    out = out.where(aligned_base > eps)
    out.name = "mase"
    return out


def mase_exclusion_summary(
    baseline_mae: pd.Series,
    eps: float = MASE_BASELINE_EPS,
) -> dict[str, Any]:
    n = int(len(baseline_mae))
    excluded = baseline_mae <= eps
    return {
        "n_stations": n,
        "n_excluded_baseline_mae_le_eps": int(excluded.sum()),
        "eps": eps,
        "excluded_station_ids": baseline_mae.index[excluded].astype(int).tolist(),
    }


def assign_volume_tiers(
    train: pd.DataFrame,
    quantiles: tuple[float, float] = (1 / 3, 2 / 3),
) -> pd.Series:
    """Map station_id → quiet/mid/busy using train-period departure totals only."""
    totals = train.groupby("start_station_id")[TARGET].sum().astype("float64")
    if totals.empty:
        return pd.Series(dtype="object")
    q_lo, q_hi = totals.quantile(list(quantiles))
    # Ties at boundaries: quiet <= q_lo, busy > q_hi, else mid.
    tier = pd.Series("mid", index=totals.index, dtype="object")
    tier = tier.mask(totals <= q_lo, "quiet")
    tier = tier.mask(totals > q_hi, "busy")
    tier.name = "volume_tier"
    return tier


def pooled_mase(
    y: np.ndarray,
    model_pred: np.ndarray,
    baseline_pred: np.ndarray,
    eps: float = MASE_BASELINE_EPS,
) -> float:
    """Volume-weighted MASE: total |err_model| / total |err_baseline| on the same rows."""
    y = np.asarray(y, dtype="float64")
    num = float(np.abs(y - np.asarray(model_pred, dtype="float64")).sum())
    den = float(np.abs(y - np.asarray(baseline_pred, dtype="float64")).sum())
    if den <= eps:
        return float("nan")
    return num / den


def aggregate_mase_by_tier(
    station_mase: pd.Series,
    tiers: pd.Series,
    *,
    y: np.ndarray | None = None,
    model_pred: np.ndarray | None = None,
    baseline_pred: np.ndarray | None = None,
    station_ids: np.ndarray | pd.Series | None = None,
) -> pd.DataFrame:
    """Unweighted station-mean MASE (primary) plus optional pooled MASE (secondary)."""
    frame = pd.DataFrame({"mase": station_mase, "volume_tier": tiers}).dropna(subset=["mase"])
    pooled_by_tier: dict[str, float] = {}
    if y is not None and model_pred is not None and baseline_pred is not None and station_ids is not None:
        detail = pd.DataFrame(
            {
                "start_station_id": np.asarray(station_ids),
                "y": np.asarray(y, dtype="float64"),
                "model_pred": np.asarray(model_pred, dtype="float64"),
                "baseline_pred": np.asarray(baseline_pred, dtype="float64"),
            }
        )
        detail = detail.join(tiers.rename("volume_tier"), on="start_station_id")
        pooled_by_tier["all"] = pooled_mase(detail["y"], detail["model_pred"], detail["baseline_pred"])
        for label in VOLUME_TIER_LABELS:
            part = detail.loc[detail["volume_tier"] == label]
            pooled_by_tier[label] = (
                pooled_mase(part["y"], part["model_pred"], part["baseline_pred"])
                if len(part)
                else float("nan")
            )

    rows = []
    overall = frame["mase"]
    rows.append(
        {
            "volume_tier": "all",
            "n_stations": int(overall.shape[0]),
            "mase_mean": float(overall.mean()) if len(overall) else float("nan"),
            "mase_median": float(overall.median()) if len(overall) else float("nan"),
            "mase_pooled": pooled_by_tier.get("all", float("nan")),
        }
    )
    for label in VOLUME_TIER_LABELS:
        part = frame.loc[frame["volume_tier"] == label, "mase"]
        rows.append(
            {
                "volume_tier": label,
                "n_stations": int(part.shape[0]),
                "mase_mean": float(part.mean()) if len(part) else float("nan"),
                "mase_median": float(part.median()) if len(part) else float("nan"),
                "mase_pooled": pooled_by_tier.get(label, float("nan")),
            }
        )
    return pd.DataFrame(rows)


def score_predictions(y: np.ndarray, pred: np.ndarray) -> dict[str, float]:
    """Score with the shared PRED_FLOOR for Poisson deviance (MAE uses raw preds)."""
    metrics = regression_metrics(y, pred, pred_floor=PRED_FLOOR)
    return metrics


def gbm_feature_matrix(df: pd.DataFrame) -> pd.DataFrame:
    return df[GBM_FEATURES]


def fold_hour_of_week_keys(df: pd.DataFrame) -> pd.Series:
    """Expose HOW keys for tests / debugging (Monday=0 … Sunday=167)."""
    return hour_of_week(pd.to_datetime(df["hour_ts"]))
