"""Unit tests for fair-evaluation baselines, mask, and MASE helpers."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from src.fair_eval import (
    MASE_BASELINE_EPS,
    MASK_REQUIRED_COLS,
    STATION_HOW_4W_COL,
    add_station_how_4w,
    aggregate_mase_by_tier,
    assert_identical_row_set,
    assign_volume_tiers,
    mase_exclusion_summary,
    per_station_mae,
    per_station_mase,
    persistence_predict,
    pooled_mase,
    shared_scoring_mask,
    station_how_4w_predict,
    weekly_naive_predict,
)
from src.modeling import PRED_FLOOR, TARGET, regression_metrics
from src.phase4_fair_backtest import fold_has_aug_tuning_bias, split_fold


def _hourly_station(
    station_id: int,
    start: str,
    n_hours: int,
    departures: list[float] | None = None,
) -> pd.DataFrame:
    hours = pd.date_range(start, periods=n_hours, freq="h")
    y = departures if departures is not None else [float(i % 5) for i in range(n_hours)]
    assert len(y) == n_hours
    return pd.DataFrame(
        {
            "start_station_id": station_id,
            "hour_ts": hours,
            TARGET: y,
        }
    )


def _past_roll(series: pd.Series, window: int, how: str) -> pd.Series:
    shifted = series.shift(1)
    rolled = shifted.rolling(window, min_periods=window)
    return rolled.mean() if how == "mean" else rolled.std()


def _with_mask_cols(df: pd.DataFrame) -> pd.DataFrame:
    """Fill synthetic lag/roll/weather columns so the shared mask can run."""
    out = add_station_how_4w(df)
    g = out.groupby("start_station_id", sort=False)[TARGET]
    out["lag_1h"] = g.shift(1)
    out["lag_24h"] = g.shift(24)
    out["lag_168h"] = g.shift(168)
    out["roll_mean_24h"] = g.transform(lambda s: _past_roll(s, 24, "mean"))
    out["roll_std_24h"] = g.transform(lambda s: _past_roll(s, 24, "std"))
    out["roll_mean_168h"] = g.transform(lambda s: _past_roll(s, 168, "mean"))
    out["roll_std_168h"] = g.transform(lambda s: _past_roll(s, 168, "std"))
    out["temp_c"] = 15.0
    out["precip_mm"] = 0.0
    out["wind_speed_kmh"] = 10.0
    return out


def test_station_how_4w_is_causal_and_needs_min_two_weeks():
    # 5 weeks of Monday 08:00 spaced hourly spine: build 5*168 hours with a spike
    # only at the current week so earlier weeks are known constants.
    n = 168 * 5
    y = [1.0] * n
    # Week index 0..4; put distinct values at hour 8 each week (offset 8 within week).
    for week in range(5):
        y[week * 168 + 8] = 10.0 + week  # 10,11,12,13,14
    raw = _hourly_station(1, "2024-01-01", n, y)
    out = add_station_how_4w(raw)

    # At the start of week 4 (index 168*4 + 8): previous 4 Mondays 08:00 are 10,11,12,13
    idx = 168 * 4 + 8
    assert out.loc[idx, STATION_HOW_4W_COL] == pytest.approx(np.mean([10, 11, 12, 13]))
    # Must not include the current week's 14.
    assert 14.0 not in [10, 11, 12, 13]

    # After only one prior week, min-2 rule → NaN at week-1 same hour.
    idx_one_prior = 168 * 1 + 8
    assert np.isnan(out.loc[idx_one_prior, STATION_HOW_4W_COL])

    # After two prior weeks → mean of those two.
    idx_two_prior = 168 * 2 + 8
    assert out.loc[idx_two_prior, STATION_HOW_4W_COL] == pytest.approx(np.mean([10, 11]))


def test_shared_mask_requires_station_how_4w_and_lags():
    raw = _hourly_station(7, "2024-01-01", 168 * 5)
    full = _with_mask_cols(raw)
    keep, summary = shared_scoring_mask(full)
    assert summary["n_kept"] + summary["n_dropped"] == summary["n_input"]
    assert summary["n_kept"] > 0
    assert keep.loc[full[STATION_HOW_4W_COL].isna()].sum() == 0
    for col in MASK_REQUIRED_COLS:
        assert f"missing_{col}" in summary["drop_counts"]

    # Break rows that currently pass the mask so the keep count must fall.
    broken = full.copy()
    pass_idx = keep[keep].index[:10]
    broken.loc[pass_idx, "lag_1h"] = np.nan
    keep2, summary2 = shared_scoring_mask(broken)
    assert summary2["drop_counts"]["missing_lag_1h"] >= 10
    assert keep2.sum() == keep.sum() - 10


def test_baselines_read_expected_columns():
    raw = _hourly_station(3, "2024-01-01", 168 * 3, [float(i) for i in range(168 * 3)])
    df = _with_mask_cols(raw)
    scored, _ = shared_scoring_mask(df)
    rows = df.loc[scored]
    assert persistence_predict(rows)[0] == pytest.approx(rows.iloc[0]["lag_1h"])
    assert weekly_naive_predict(rows)[0] == pytest.approx(rows.iloc[0]["lag_168h"])
    assert station_how_4w_predict(rows)[0] == pytest.approx(rows.iloc[0][STATION_HOW_4W_COL])


def test_assert_identical_row_set_detects_mismatch():
    a = pd.DataFrame(
        {"start_station_id": [1, 2], "hour_ts": pd.to_datetime(["2024-05-01", "2024-05-01"])}
    )
    b = a.copy()
    assert_identical_row_set({"a": a, "b": b})
    c = a.iloc[:1].copy()
    with pytest.raises(AssertionError, match="row set"):
        assert_identical_row_set({"a": a, "c": c})


def test_per_station_mase_excludes_near_zero_baseline():
    model = pd.Series({1: 2.0, 2: 1.0, 3: 0.5})
    baseline = pd.Series({1: 4.0, 2: 0.0, 3: MASE_BASELINE_EPS / 10})
    mase = per_station_mase(model, baseline)
    assert mase.loc[1] == pytest.approx(0.5)
    assert np.isnan(mase.loc[2])
    assert np.isnan(mase.loc[3])
    summary = mase_exclusion_summary(baseline)
    assert summary["n_excluded_baseline_mae_le_eps"] == 2
    assert set(summary["excluded_station_ids"]) == {2, 3}


def test_volume_tiers_use_train_totals_only():
    train = pd.DataFrame(
        {
            "start_station_id": [1, 1, 2, 2, 3, 3],
            TARGET: [1, 1, 10, 10, 100, 100],
            "hour_ts": pd.date_range("2024-01-01", periods=6, freq="h"),
        }
    )
    # Test month must not affect tiers — pass a different frame only as unused here.
    tiers = assign_volume_tiers(train)
    assert set(tiers.unique()) <= {"quiet", "mid", "busy"}
    assert tiers.loc[1] == "quiet"
    assert tiers.loc[3] == "busy"


def test_aggregate_mase_by_tier():
    mase = pd.Series({1: 0.5, 2: 1.0, 3: 1.5, 4: np.nan})
    tiers = pd.Series({1: "quiet", 2: "mid", 3: "busy", 4: "quiet"})
    y = np.array([1.0, 1.0, 1.0])
    model = np.array([0.5, 0.5, 0.5])  # abs err sum = 1.5
    baseline = np.array([0.0, 0.0, 0.0])  # abs err sum = 3.0
    stations = np.array([1, 2, 3])
    table = aggregate_mase_by_tier(
        mase, tiers, y=y, model_pred=model, baseline_pred=baseline, station_ids=stations
    )
    all_row = table.loc[table["volume_tier"] == "all"].iloc[0]
    assert all_row["n_stations"] == 3
    assert all_row["mase_mean"] == pytest.approx(1.0)
    assert all_row["mase_pooled"] == pytest.approx(0.5)


def test_per_station_mae_matches_manual():
    y = np.array([0.0, 2.0, 4.0, 0.0])
    pred = np.array([1.0, 2.0, 2.0, 0.0])
    stations = np.array([1, 1, 2, 2])
    mae = per_station_mae(y, pred, stations)
    assert mae.loc[1] == pytest.approx(0.5)  # (|0-1|+|2-2|)/2
    assert mae.loc[2] == pytest.approx(1.0)  # (|4-2|+|0-0|)/2


def test_pooled_mase_is_total_error_ratio():
    y = np.array([0.0, 2.0, 4.0])
    model = np.array([1.0, 2.0, 2.0])  # abs err sum = 1+0+2 = 3
    baseline = np.array([0.0, 0.0, 0.0])  # abs err sum = 0+2+4 = 6
    assert pooled_mase(y, model, baseline) == pytest.approx(0.5)


def test_regression_metrics_uses_shared_pred_floor():
    y = np.array([0.0, 1.0])
    pred = np.array([0.0, 0.0])
    m = regression_metrics(y, pred)
    assert m["pred_floor"] == PRED_FLOOR
    assert m["n_pred_at_or_below_floor"] == 2
    assert m["frac_pred_at_or_below_floor"] == pytest.approx(1.0)
    assert np.isfinite(m["poisson_deviance"])


def test_split_fold_keeps_ranges_and_no_test_rows_in_train():
    hours = pd.date_range("2024-03-01", "2024-06-15", freq="h")
    df = pd.DataFrame(
        {
            "start_station_id": np.repeat([1, 2], len(hours)),
            "hour_ts": np.tile(hours, 2),
            TARGET: np.arange(len(hours) * 2),
        }
    )
    train, test = split_fold(df, pd.Timestamp("2024-05-01"), pd.Timestamp("2024-06-01"))
    assert train["hour_ts"].max() < pd.Timestamp("2024-05-01")
    assert test["hour_ts"].min() >= pd.Timestamp("2024-05-01")
    assert test["hour_ts"].max() < pd.Timestamp("2024-06-01")
    overlap = train.merge(
        test[["start_station_id", "hour_ts"]],
        on=["start_station_id", "hour_ts"],
        how="inner",
    )
    assert overlap.empty
    with pytest.raises(ValueError, match="empty fold"):
        split_fold(df, pd.Timestamp("2025-01-01"), pd.Timestamp("2025-02-01"))


def test_aug_tuning_bias_flags():
    assert fold_has_aug_tuning_bias("may")
    assert fold_has_aug_tuning_bias("aug")
    assert not fold_has_aug_tuning_bias("sep")
