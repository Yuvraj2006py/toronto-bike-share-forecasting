"""Unit tests for Phase C reporting helpers."""

from __future__ import annotations

import math

from src.v2026.phase_c_reporting import mae_over_mean, poc_vs_v2026_row, with_mae_over_mean


def test_mae_over_mean_basic() -> None:
    assert mae_over_mean(1.62272, 1.62272) == 1.0
    assert abs(mae_over_mean(1.08, 1.45466) - 1.08 / 1.45466) < 1e-12


def test_mae_over_mean_zero_mean() -> None:
    assert math.isnan(mae_over_mean(1.0, 0.0))


def test_with_mae_over_mean_adds_field() -> None:
    m = with_mae_over_mean({"mae": 1.21, "mean_y": 1.62, "n": 10})
    assert abs(m["mae_over_mean"] - 1.21 / 1.62) < 1e-12


def test_poc_vs_v2026_row_includes_scale_free() -> None:
    row = poc_vs_v2026_row(
        model="weekly_naive",
        poc_mae=1.08,
        poc_rmse=2.238,
        poc_poisson_deviance=6.477,
        poc_mean_y=1.455,
        v_mae=1.211,
        v_rmse=2.873,
        v_poisson_deviance=6.869,
        v_mean_y=1.623,
    )
    assert "poc_sep2024_mae_over_mean" in row
    assert "v2026_augsep2026_mae_over_mean" in row
    assert "mae_over_mean_delta" in row
