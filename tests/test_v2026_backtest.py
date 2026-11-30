"""Unit tests for the v2026 rolling-origin backtest helpers (no DB, no model fits)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from src.v2026.phase_c_backtest import (
    FOLDS,
    daily_block_bootstrap,
    persistence_with_fallback,
    split_fold,
    summarize,
    tuning_bias,
    validate_folds,
)


def test_folds_valid_and_cover_all_seasons() -> None:
    validate_folds(FOLDS)
    assert {f["season"] for f in FOLDS} == {"winter", "spring", "summer", "autumn"}
    assert FOLDS[-1]["test_start"] == "2026-08-01"  # Phase C headline window


def test_tuning_bias_labels() -> None:
    assert tuning_bias("2026-08-01", "2026-10-01") == "clean"
    assert tuning_bias("2026-06-01", "2026-08-01") == "tuning_window"
    assert tuning_bias("2026-07-01", "2026-09-01") == "tuning_window"  # partial overlap
    assert tuning_bias("2025-01-01", "2025-03-01") == "params_from_later_data"
    assert [tuning_bias(f["test_start"], f["test_end"]) for f in FOLDS].count("clean") == 1


def test_validate_folds_rejects_unsorted() -> None:
    bad = [FOLDS[1], FOLDS[0]]
    with pytest.raises(ValueError):
        validate_folds(bad)


def _frame() -> pd.DataFrame:
    hours = pd.date_range("2025-01-01", periods=24 * 10, freq="h")
    return pd.DataFrame({"start_station_id": 1, "hour_ts": hours, "departures": 1.0})


def test_split_fold_expanding_no_overlap() -> None:
    df = _frame()
    t0, t1 = pd.Timestamp("2025-01-05"), pd.Timestamp("2025-01-07")
    train, test = split_fold(df, t0, t1)
    assert train["hour_ts"].max() < t0
    assert test["hour_ts"].min() == t0 and test["hour_ts"].max() < t1
    assert len(train) == 4 * 24 and len(test) == 2 * 24


def test_split_fold_empty_raises() -> None:
    with pytest.raises(ValueError):
        split_fold(_frame(), pd.Timestamp("2024-01-01"), pd.Timestamp("2024-02-01"))


def test_persistence_fallback() -> None:
    test = pd.DataFrame({"lag_1h": [2.0, np.nan, 0.0], "lag_168h": [9.0, 5.0, 9.0]})
    pred, n = persistence_with_fallback(test)
    assert n == 1
    np.testing.assert_array_equal(pred, [2.0, 5.0, 0.0])


def test_bootstrap_point_matches_mae_diff() -> None:
    rng = np.random.default_rng(1)
    day = np.repeat(np.arange(30), 50)
    a = rng.random(len(day))
    b = a + 0.1
    out = daily_block_bootstrap(day, a, b, n_boot=200)
    assert out["diff"] == pytest.approx(-0.1)
    assert out["ci_lo"] == pytest.approx(-0.1) and out["ci_hi"] == pytest.approx(-0.1)
    assert out["n_days"] == 30 and out["frac_boot_a_better"] == 1.0


def test_bootstrap_ci_brackets_noisy_diff() -> None:
    rng = np.random.default_rng(2)
    day = np.repeat(np.arange(60), 100)
    a = rng.random(len(day))
    b = rng.random(len(day))
    out = daily_block_bootstrap(day, a, b, n_boot=500)
    assert out["ci_lo"] <= out["diff"] <= out["ci_hi"]


def test_summarize_counts_wins() -> None:
    overall = pd.DataFrame(
        [
            {"fold": f, "model": m, "family": "x", "horizon": "h", "mae": mae, "mae_over_mean": mae}
            for f, m, mae in [
                ("a", "station_how_4w", 1.0), ("a", "gbm_full_poisson", 0.9),
                ("b", "station_how_4w", 1.0), ("b", "gbm_full_poisson", 1.1),
            ]
        ]
    )
    paired = pd.DataFrame(
        [
            {"fold": "a", "model": "gbm_full_poisson", "diff": -0.1, "ci_lo": -0.15, "ci_hi": -0.05},
            {"fold": "b", "model": "gbm_full_poisson", "diff": 0.1, "ci_lo": -0.01, "ci_hi": 0.2},
        ]
    )
    s = summarize(overall, paired).set_index("model")
    assert s.loc["gbm_full_poisson", "n_folds_beats_ref"] == 1
    assert s.loc["gbm_full_poisson", "n_folds_sig_better"] == 1
    assert s.loc["gbm_full_poisson", "n_folds_sig_worse"] == 0
    assert s.loc["gbm_full_poisson", "mean_mae_minus_ref"] == pytest.approx(0.0)
