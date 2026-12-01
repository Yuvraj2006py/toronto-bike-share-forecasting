"""Availability: the chance a station has a bike (or a free dock) in 15, 30 and 60 minutes.

A station's bike count goes up by one with each arrival and down by one with each departure,
and stays between 0 and K = bikes + free docks now (broken bikes hold docks but can't be rented).
With departures and arrivals as Poisson streams at the forecast hourly rates, the count is a
birth-death chain on 0..K:

    k -> k-1 at rate d (if k > 0: a rider takes a bike; at 0 the rider finds nothing)
    k -> k+1 at rate a (if k < K: a rider docks; at K they have to go elsewhere)

so the distribution after h hours is exactly p0 · expm(Q h). From it:

    p_bike  = P(count >= 1)        p_dock = P(count <= K - 1)
    expected bikes, and a 10th-90th percentile range

What it leaves out: rebalancing trucks (they rescue empty stations, so it is pessimistic where
trucks visit), and changes in rate within the hour. `availability_check.py` measures how well
the odds come true on the poller's history.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.linalg import expm

HORIZONS_MIN = (15, 30, 60)
MAX_K = 120  # stations above this many docks are clipped (none in Toronto today)


def generator(K: int, dep_rate: float, arr_rate: float) -> np.ndarray:
    """Rate matrix of the bounded birth-death chain on 0..K (rows sum to 0), rates per hour."""
    n = K + 1
    Q = np.zeros((n, n))
    idx = np.arange(n)
    if K > 0:
        Q[idx[1:], idx[1:] - 1] = dep_rate   # a departure
        Q[idx[:-1], idx[:-1] + 1] = arr_rate  # an arrival
    Q[idx, idx] = -Q.sum(axis=1)
    return Q


def bike_distribution(bikes: int, K: int, dep_rate: float, arr_rate: float, hours: float) -> np.ndarray:
    """P(count = k) for k = 0..K after `hours`, starting from `bikes`."""
    K = int(min(max(K, 0), MAX_K))
    b = int(min(max(bikes, 0), K))
    p0 = np.zeros(K + 1)
    p0[b] = 1.0
    if hours <= 0 or K == 0:
        return p0
    P = expm(generator(K, max(dep_rate, 0.0), max(arr_rate, 0.0)) * hours)
    p = np.clip(p0 @ P, 0.0, None)
    return p / p.sum()


def summarize(p: np.ndarray) -> dict[str, float]:
    K = len(p) - 1
    cdf = np.cumsum(p)
    k = np.arange(K + 1)
    return {
        "p_bike": float(1.0 - p[0]),
        "p_dock": float(1.0 - p[K]),
        "expected_bikes": float((k * p).sum()),
        "bikes_p10": int(np.searchsorted(cdf, 0.10)),
        "bikes_p90": int(np.searchsorted(cdf, 0.90)),
    }


def station_outlook(bikes: int, docks: int, dep_rate: float, arr_rate: float,
                    horizons: tuple[int, ...] = HORIZONS_MIN) -> dict[int, dict[str, float]]:
    """Availability for one station at each horizon (minutes)."""
    K = int(min(max(int(bikes) + int(docks), 0), MAX_K))
    b = int(min(max(int(bikes), 0), K))
    p0 = np.zeros(K + 1)
    p0[b] = 1.0
    if K == 0:
        return {h: summarize(p0) for h in horizons}
    # one matrix exponential for the shortest step; longer horizons that are multiples reuse it
    step = min(horizons)
    P_step = expm(generator(K, max(dep_rate, 0.0), max(arr_rate, 0.0)) * step / 60.0)
    out, cache = {}, {step: P_step}
    for h in sorted(horizons):
        if h % step == 0:
            n = h // step
            P = cache.get(h)
            if P is None:
                P = np.linalg.matrix_power(P_step, n)
                cache[h] = P
        else:
            P = expm(generator(K, max(dep_rate, 0.0), max(arr_rate, 0.0)) * h / 60.0)
        p = np.clip(p0 @ P, 0.0, None)
        out[h] = summarize(p / p.sum())
    return out


GRID_STEP_MIN = 5
GRID_STEPS = 12  # 5, 10, ..., 60 minutes


def outlook_grid(bikes: int, docks: int, dep_rate: float, arr_rate: float,
                 step_min: int = GRID_STEP_MIN, steps: int = GRID_STEPS) -> tuple[list[float], list[float]]:
    """Chance of a bike and of a free dock at step, 2*step, ... minutes (one expm, then products).

    The rider app reads these at its own walking time (interpolating between grid points).
    """
    K = int(min(max(int(bikes) + int(docks), 0), MAX_K))
    b = int(min(max(int(bikes), 0), K))
    if K == 0:
        return [0.0] * steps, [0.0] * steps
    P = expm(generator(K, max(dep_rate, 0.0), max(arr_rate, 0.0)) * step_min / 60.0)
    p = np.zeros(K + 1)
    p[b] = 1.0
    pb, pd_ = [], []
    for _ in range(steps):
        p = np.clip(p @ P, 0.0, None)
        p /= p.sum()
        pb.append(float(1.0 - p[0]))
        pd_.append(float(1.0 - p[K]))
    return pb, pd_


def outlook_table(status: pd.DataFrame, rates: pd.DataFrame,
                  horizons: tuple[int, ...] = HORIZONS_MIN) -> pd.DataFrame:
    """Availability for every renting station.

    status: index station_id, columns bikes, docks, renting (the newest poll)
    rates:  index station_id, columns dep_rate, arr_rate (expected per hour)
    Returns one row per station with p_bike_<h>, p_dock_<h>, expected_bikes_<h>, bikes_p10_<h>, bikes_p90_<h>.
    """
    j = status.join(rates, how="inner")
    j = j[j["renting"].astype(bool)]
    rows = []
    for sid, r in j.iterrows():
        if pd.isna(r["dep_rate"]) or pd.isna(r["arr_rate"]) or pd.isna(r["bikes"]) or pd.isna(r["docks"]):
            continue
        out = {"station_id": sid}
        for h, s in station_outlook(int(r["bikes"]), int(r["docks"]), float(r["dep_rate"]),
                                    float(r["arr_rate"]), horizons).items():
            out.update({f"{k}_{h}": v for k, v in s.items()})
        rows.append(out)
    return pd.DataFrame(rows).set_index("station_id") if rows else pd.DataFrame()
