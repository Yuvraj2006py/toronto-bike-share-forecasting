"""Operator view: which stations need bikes or space in the next hour, and how far to trust it.

Same bounded birth-death chain as the rider odds (`availability.py`), read the other way round: one
matrix exponential per station gives the chance of running empty (or full) at every 5-minute mark
for every possible starting stock, so the stock that would hold out is a lookup, not a search.
Terms (riders turned away, bring, clear, track record) are defined in GLOSSARY.md.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.linalg import expm

from src.live.availability import GRID_STEP_MIN, GRID_STEPS, MAX_K, generator

TARGET = 0.9  # bring / clear aim for this chance of a bike (dock) at every mark of the hour
EVEN_ODDS = 0.5


def station_need(bikes: int, docks: int, dep_rate: float, arr_rate: float,
                 target: float = TARGET) -> dict:
    """What one station needs in the next hour, from its stock now and its hourly rates.

    p_bike / p_dock: chance of a bike / a free dock at 5, 10, ... 60 minutes (what riders see);
    turned_away_pickup / _dropoff: expected riders finding no bike / no free dock (rate x average
    chance of being empty / full over the hour); empty_by_min / full_by_min: the first 5-minute mark
    where that is more likely than not; bring / clear: bikes to add / take away now for a `target`
    chance at every mark, capped by what the docks allow (fill / clear_all when even that falls short).
    """
    K = int(min(max(int(bikes) + int(docks), 0), MAX_K))
    b = int(min(max(int(bikes), 0), K))
    none = {"p_bike": [0.0] * GRID_STEPS, "p_dock": [0.0] * GRID_STEPS, "turned_away_pickup": 0.0, "turned_away_dropoff": 0.0, "empty_by_min": None,
            "full_by_min": None, "bring": 0, "clear": 0, "fill": False, "clear_all": False}
    if K == 0:
        return none
    d, a = max(float(dep_rate), 0.0), max(float(arr_rate), 0.0)
    step = expm(generator(K, d, a) * GRID_STEP_MIN / 60.0)
    M = np.eye(K + 1)
    empty, full = [], []  # [mark][start stock] -> chance of 0 bikes / 0 free docks at that mark
    for _ in range(GRID_STEPS):
        M = M @ step
        empty.append(M[:, 0])
        full.append(M[:, K])
    E, F = np.clip(np.array(empty), 0, 1), np.clip(np.array(full), 0, 1)

    holds_bike = (1 - E).min(axis=0) >= target   # per start stock
    holds_dock = (1 - F).min(axis=0) >= target
    up = np.flatnonzero(holds_bike[b:])          # the chance of a bike only grows with stock
    down = np.flatnonzero(holds_dock[: b + 1])   # the chance of a dock only grows as stock falls

    def first_mark(p: np.ndarray) -> int | None:
        hit = np.flatnonzero(p >= EVEN_ODDS)
        return int((hit[0] + 1) * GRID_STEP_MIN) if len(hit) else None

    return {
        "p_bike": (1 - E[:, b]).tolist(),  # the rider odds at 5, 10, ... 60 minutes
        "p_dock": (1 - F[:, b]).tolist(),
        "turned_away_pickup": float(d * E[:, b].mean()),
        "turned_away_dropoff": float(a * F[:, b].mean()),
        "empty_by_min": first_mark(E[:, b]),
        "full_by_min": first_mark(F[:, b]),
        "bring": int(up[0]) if len(up) else K - b,
        "fill": not len(up),
        "clear": int(b - down[-1]) if len(down) else b,
        "clear_all": not len(down),
    }


# ---------- track record (the launch bar) ----------

FULL_DAY_HOURS = 20       # a day counts once this many of its hours were scored
TOTALS_TOLERANCE_PCT = 10.0
ODDS_HORIZON = "30"       # minutes ahead, the walk most riders make
ODDS_MIN_CASES = 100      # calibration bins with fewer cases are not judged
ODDS_TOLERANCE_PTS = 10.0


def _mae(a, b) -> float | None:
    return float((a - b).abs().mean()) if len(a) else None


def track_record(history, flow, odds: dict | None) -> dict:
    """Score past live forecasts against the estimated flow, per day, and judge the launch bar.

    history: station_id, hour_ts, gbm_pred, lag_168h (the saved forecasts); flow: station_id,
    hour_ts, departures (estimated); odds: the availability check's JSON, or None before one ran.
    Only full days (FULL_DAY_HOURS scored) are judged; a part day is shown but waits.
    """
    j = history.merge(flow[["station_id", "hour_ts", "departures"]], on=["station_id", "hour_ts"])
    j = j[j["departures"].notna() & j["gbm_pred"].notna()].copy()
    j["hour_ts"] = pd.to_datetime(j["hour_ts"])  # an empty frame (no history yet) has no datetime dtype
    days = []
    for day, g in j.groupby(j["hour_ts"].dt.normalize()):
        est, pred = float(g["departures"].sum()), float(g["gbm_pred"].sum())
        base = g[g["lag_168h"].notna()]
        days.append({
            "day": day.date().isoformat(), "hours": int(g["hour_ts"].nunique()),
            "predicted": round(pred, 1), "estimated": round(est, 1),
            "bias_pct": round((pred - est) / est * 100, 1) if est else None,
            "mae": _mae(g["gbm_pred"], g["departures"]),
            "baseline_rows": len(base),
            "baseline_mae": _mae(base["lag_168h"], base["departures"]),
            "mae_on_baseline_rows": _mae(base["gbm_pred"], base["departures"]),
        })
    full = [d for d in days if d["hours"] >= FULL_DAY_HOURS]

    judged = [d for d in full if d["baseline_rows"]]
    rows = sum(d["baseline_rows"] for d in judged)
    model = sum(d["mae_on_baseline_rows"] * d["baseline_rows"] for d in judged) / rows if rows else None
    base = sum(d["baseline_mae"] * d["baseline_rows"] for d in judged) / rows if rows else None
    worst = max(full, key=lambda d: abs(d["bias_pct"] or 0), default=None)
    checks = [
        {"id": "beats_last_week", "status": "waiting" if not rows else "pass" if model < base else "fail",
         "model_mae": model, "baseline_mae": base, "rows": rows},
        {"id": "totals_within_10",
         "status": "waiting" if worst is None else
                   "pass" if abs(worst["bias_pct"] or 0) <= TOTALS_TOLERANCE_PCT else "fail",
         "worst_day": worst and worst["day"], "worst_bias_pct": worst and worst["bias_pct"]},
        _odds_check(odds),
    ]
    return {"days": days, "full_days": len(full), "checks": checks}


def _odds_check(odds: dict | None) -> dict:
    out = {"id": "odds_come_true", "status": "waiting", "worst_gap_pts": None, "hours": None,
           "horizon_min": int(ODDS_HORIZON)}
    bins = ((odds or {}).get("by_horizon", {}).get(ODDS_HORIZON, {}) or {}).get("calibration_bike_forecast", [])
    bins = [b for b in bins if b["n"] >= ODDS_MIN_CASES]
    if not bins:
        return out
    gap = max(abs(b["stated"] - b["happened"]) for b in bins) * 100
    return {**out, "status": "pass" if gap <= ODDS_TOLERANCE_PTS else "fail",
            "worst_gap_pts": round(gap, 1), "hours": odds.get("hours"),
            "bins": [{k: b[k] for k in ("stated", "happened", "n")} for b in bins]}
