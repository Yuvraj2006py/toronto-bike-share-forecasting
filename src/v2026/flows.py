"""Ride flows for the 3D city's replay: where the rides of each hour went.

Single station pairs are too sparse to draw (Tuesday 8 AM, Aug 5 2026: 3,539 trips over 3,235
pairs, almost all once), so trips are grouped into areas of about 1.2 km on Toronto's street grid
(the same -17 degree grid as the map's skyline blocks). Between areas the flows are real: that
hour's busiest connection carried 240 rides and the top 50 carried about half of them.

Each connection keeps a ride-weighted start and end point (where its riders actually docked), its
ride count, and the hour's total rides, so the map can say honestly what share it shows. Rides
that start and end in one area count in that total but are not drawn.

Writes data/processed/v2026/app/app_flows.parquet (gitignored).

    python -m src.v2026.flows
"""

from __future__ import annotations

import math
import time

import duckdb
import numpy as np
import pandas as pd

from src.v2026.paths import TEST_END, TEST_START, V2026_DB_PATH, V2026_PROCESSED

OUT = V2026_PROCESSED / "app" / "app_flows.parquet"
STATIONS = V2026_PROCESSED / "app" / "stations_geo.parquet"

GRID_BEARING = -17  # degrees from true north, as web/src/lib/blocks.ts
AREA_M = 1200
TOP = 60
MIN_TRIPS = 5

_M_PER_DEG_LAT = 111_320
_KX = _M_PER_DEG_LAT * math.cos(math.radians(43.7))
_B = math.radians(GRID_BEARING)


def _areas(stations: pd.DataFrame, cell_m: float) -> pd.DataFrame:
    x = stations["lon"].to_numpy() * _KX
    y = stations["lat"].to_numpy() * _M_PER_DEG_LAT
    s = x * math.cos(_B) - y * math.sin(_B)  # across the grid
    t = x * math.sin(_B) + y * math.cos(_B)  # along it
    return pd.DataFrame({
        "station_id": stations["station_id"].to_numpy(),
        "area": [f"{i},{j}" for i, j in zip(np.floor(s / cell_m).astype(int), np.floor(t / cell_m).astype(int))],
        "lon": stations["lon"].to_numpy(), "lat": stations["lat"].to_numpy(),
    })


def zone_flows(trips: pd.DataFrame, stations: pd.DataFrame, cell_m: float = AREA_M,
               top: int = TOP, min_trips: int = MIN_TRIPS) -> pd.DataFrame:
    """trips: hour_ts, start_station_id, end_station_id. stations: station_id, lon, lat.

    One row per drawn connection: hour_ts, from_lon, from_lat, to_lon, to_lat, trips, hour_trips.
    """
    a = _areas(stations, cell_m)
    t = (trips.merge(a.add_prefix("s_"), left_on="start_station_id", right_on="s_station_id")
              .merge(a.add_prefix("e_"), left_on="end_station_id", right_on="e_station_id"))
    hour_trips = t.groupby("hour_ts").size().rename("hour_trips")
    between = t[t["s_area"] != t["e_area"]]
    g = (between.groupby(["hour_ts", "s_area", "e_area"])
                .agg(trips=("s_lon", "size"), from_lon=("s_lon", "mean"), from_lat=("s_lat", "mean"),
                     to_lon=("e_lon", "mean"), to_lat=("e_lat", "mean"))
                .reset_index())
    g = g[g["trips"] >= min_trips]
    g = (g.sort_values(["hour_ts", "trips"], ascending=[True, False])
          .groupby("hour_ts", group_keys=False).head(top))
    out = g.join(hour_trips, on="hour_ts")[["hour_ts", "from_lon", "from_lat", "to_lon", "to_lat", "trips", "hour_trips"]]
    return out.astype({"trips": "int32", "hour_trips": "int32"}).reset_index(drop=True)


def main() -> None:
    t0 = time.time()
    con = duckdb.connect(str(V2026_DB_PATH), read_only=True)
    try:
        trips = con.execute(f"""
            SELECT date_trunc('hour', start_time) AS hour_ts, start_station_id, end_station_id
            FROM trips_clean
            WHERE start_time >= TIMESTAMP '{TEST_START}' AND start_time < TIMESTAMP '{TEST_END}' + INTERVAL 1 DAY
              AND end_station_id IS NOT NULL AND start_station_id <> end_station_id
        """).fetchdf()
    finally:
        con.close()
    stations = pd.read_parquet(STATIONS, columns=["station_id", "lon", "lat"])
    flows = zone_flows(trips, stations)
    for c in ("from_lon", "from_lat", "to_lon", "to_lat"):
        flows[c] = flows[c].astype("float32")
    flows.to_parquet(OUT, index=False)
    per_hour = flows.groupby("hour_ts").agg(shown=("trips", "sum"), total=("hour_trips", "first"))
    share = (per_hour["shown"] / per_hour["total"]).describe()
    print(f"{len(trips):,} trips -> {len(flows):,} connections over {flows['hour_ts'].nunique():,} hours "
          f"in {time.time() - t0:.0f}s; share of rides drawn per hour: median {share['50%']:.0%}, "
          f"min {share['min']:.0%}, max {share['max']:.0%} -> {OUT}")


if __name__ == "__main__":
    main()
