"""Ride flows for the 3D city: trips grouped into area-to-area connections per hour."""

from __future__ import annotations

import pandas as pd
import pytest

from src.v2026.flows import zone_flows

M_PER_DEG_LAT = 111_320
U = (-79.3806, 43.6453)  # Union Station


def _north(m: float) -> float:
    return U[1] + m / M_PER_DEG_LAT


STATIONS = pd.DataFrame({
    "station_id": [1, 2, 3, 4],
    "lon": [U[0], U[0], U[0], U[0]],
    "lat": [U[1], _north(100), _north(5000), _north(5100)],  # 1,2 one area; 3,4 another 5 km north
})


def _trips(rows):
    return pd.DataFrame(rows, columns=["hour_ts", "start_station_id", "end_station_id"]).assign(
        hour_ts=lambda d: pd.to_datetime(d["hour_ts"]))


def test_trips_between_areas_become_one_connection_with_its_count():
    h = "2026-08-05 08:00"
    trips = _trips([(h, 1, 3)] * 4 + [(h, 2, 4)] * 3 + [(h, 3, 1)] * 5)
    f = zone_flows(trips, STATIONS, min_trips=1)
    assert sorted(f["trips"].tolist()) == [5, 7]  # south->north 4+3, north->south 5
    north_bound = f[f["to_lat"] > f["from_lat"]].iloc[0]
    assert north_bound["trips"] == 7
    assert north_bound["hour_trips"] == 12


def test_rides_inside_one_area_are_counted_in_the_total_but_not_drawn():
    h = "2026-08-05 08:00"
    trips = _trips([(h, 1, 2)] * 6 + [(h, 1, 3)] * 2)
    f = zone_flows(trips, STATIONS, min_trips=1)
    assert len(f) == 1 and f["trips"].iloc[0] == 2
    assert f["hour_trips"].iloc[0] == 8  # the share shown is honest about the hidden local rides


def test_thin_connections_are_dropped_and_each_hour_keeps_its_top_few():
    rows = []
    for k, h in enumerate(["2026-08-05 08:00", "2026-08-05 09:00"]):
        rows += [(h, 1, 3)] * (6 + k) + [(h, 3, 1)] * 2
    f = zone_flows(_trips(rows), STATIONS, min_trips=5, top=1)
    assert f.groupby("hour_ts").size().tolist() == [1, 1]
    assert f["trips"].tolist() == [6, 7]


def test_an_arc_starts_where_the_riders_start():
    h = "2026-08-05 08:00"
    trips = _trips([(h, 1, 3)] * 9 + [(h, 2, 3)] * 1)
    row = zone_flows(trips, STATIONS, min_trips=1).iloc[0]
    # ride-weighted: 9 of 10 riders left from station 1 at Union
    assert row["from_lat"] == pytest.approx(U[1] + 0.1 * 100 / M_PER_DEG_LAT, abs=1e-6)
