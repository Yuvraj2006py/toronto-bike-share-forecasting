"""What a station's neighbours did last hour: the inputs that cut the one-hour forecast's mistakes
by about 4% in the backtest (reports/v2026/phase_e/neighbours/README.md).

For each station, from the hour before the one being forecast:
  nb{R}_lag_1h  rides that left the stations within R metres
  nb{R}_n       how many of those stations were open (had an estimate)
plus the station's own lat / lon. The training build (src/v2026/neighbours.py) and the live job
both use `within` and `one_hour`, so the model sees the same numbers in both places.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

RADII = (500, 1000)
COLUMNS = [c for R in RADII for c in (f"nb{R}_lag_1h", f"nb{R}_n")] + ["lat", "lon"]


def within(lat: np.ndarray, lon: np.ndarray, radius_m: float) -> np.ndarray:
    """0/1 matrix: A[i, j] = 1 when station j is within `radius_m` of station i (never i itself)."""
    la, lo = np.radians(np.asarray(lat, dtype="float64")), np.radians(np.asarray(lon, dtype="float64"))
    a = (np.sin((la[:, None] - la[None, :]) / 2) ** 2
         + np.cos(la[:, None]) * np.cos(la[None, :]) * np.sin((lo[:, None] - lo[None, :]) / 2) ** 2)
    adj = (2 * 6_371_000 * np.arcsin(np.sqrt(a)) <= radius_m).astype("float32")
    np.fill_diagonal(adj, 0)
    return adj


def one_hour(prev: pd.Series, geo: pd.DataFrame) -> pd.DataFrame:
    """Neighbour inputs for every station in `geo` (index station_id, columns lat, lon), from
    `prev`: departures last hour by station_id (NaN or missing = closed or no estimate)."""
    geo = geo.dropna(subset=["lat", "lon"])
    dep = prev.reindex(geo.index).to_numpy(dtype="float64")
    open_ = np.isfinite(dep).astype("float64")
    dep0 = np.nan_to_num(dep)
    out = pd.DataFrame(index=geo.index)
    for R in RADII:
        A = within(geo["lat"].to_numpy(), geo["lon"].to_numpy(), R)
        out[f"nb{R}_lag_1h"] = A @ dep0
        out[f"nb{R}_n"] = A @ open_
    out["lat"] = geo["lat"].to_numpy(dtype="float64")
    out["lon"] = geo["lon"].to_numpy(dtype="float64")
    return out
