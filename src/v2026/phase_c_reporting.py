"""Shared Phase C reporting helpers (MAE/mean, comparison rows)."""

from __future__ import annotations

from typing import Any


def mae_over_mean(mae: float, mean_y: float) -> float:
    """Scale-free error: MAE / mean actual (WAPE when weights are uniform)."""
    if mean_y == 0 or mean_y != mean_y:  # zero or NaN
        return float("nan")
    return float(mae) / float(mean_y)


def with_mae_over_mean(metrics: dict[str, Any]) -> dict[str, Any]:
    out = dict(metrics)
    out["mae_over_mean"] = mae_over_mean(float(out["mae"]), float(out["mean_y"]))
    return out


def poc_vs_v2026_row(
    *,
    model: str,
    poc_mae: float,
    poc_rmse: float | None,
    poc_poisson_deviance: float | None,
    poc_mean_y: float,
    v_mae: float,
    v_rmse: float | None,
    v_poisson_deviance: float | None,
    v_mean_y: float,
    note: str | None = None,
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "model": model,
        "poc_sep2024_mean_y": poc_mean_y,
        "poc_sep2024_mae": poc_mae,
        "poc_sep2024_mae_over_mean": mae_over_mean(poc_mae, poc_mean_y),
        "poc_sep2024_rmse": poc_rmse,
        "poc_sep2024_poisson_deviance": poc_poisson_deviance,
        "v2026_augsep2026_mean_y": v_mean_y,
        "v2026_augsep2026_mae": v_mae,
        "v2026_augsep2026_mae_over_mean": mae_over_mean(v_mae, v_mean_y),
        "v2026_augsep2026_rmse": v_rmse,
        "v2026_augsep2026_poisson_deviance": v_poisson_deviance,
        "mae_delta": v_mae - poc_mae,
        "mae_over_mean_delta": mae_over_mean(v_mae, v_mean_y)
        - mae_over_mean(poc_mae, poc_mean_y),
        "mae_worse": v_mae > poc_mae,
        "mae_over_mean_worse": mae_over_mean(v_mae, v_mean_y)
        > mae_over_mean(poc_mae, poc_mean_y),
    }
    if note is not None:
        row["note"] = note
    return row
