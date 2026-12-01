"""Availability maths: the bounded birth-death chain behind "chance of a bike / a dock"."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from scipy.stats import poisson

from src.live.availability import bike_distribution, generator, outlook_grid, outlook_table, station_outlook


def test_generator_rows_sum_to_zero_and_respect_bounds():
    Q = generator(5, dep_rate=2.0, arr_rate=3.0)
    assert np.allclose(Q.sum(axis=1), 0)
    assert Q[0, 1] == 3.0 and Q[0].min() == -3.0   # empty: only an arrival can happen
    assert Q[5, 4] == 2.0 and Q[5].min() == -2.0   # full: only a departure can happen


def test_no_arrivals_matches_poisson_departures():
    # with nobody docking, there is still a bike after h hours iff fewer than b riders came
    b, d, h = 4, 6.0, 0.5
    p = bike_distribution(b, 20, d, 0.0, h)
    assert 1 - p[0] == pytest.approx(poisson.cdf(b - 1, d * h), abs=1e-9)


def test_quiet_station_stays_put_and_probabilities_are_valid():
    out = station_outlook(3, 10, 0.0, 0.0)
    for h, s in out.items():
        assert s["p_bike"] == pytest.approx(1.0) and s["expected_bikes"] == pytest.approx(3.0)
    busy = station_outlook(2, 17, 6.0, 3.0)
    assert busy[15]["p_bike"] > busy[30]["p_bike"] > busy[60]["p_bike"]  # draining station
    for s in busy.values():
        assert 0 <= s["p_bike"] <= 1 and 0 <= s["p_dock"] <= 1
        assert s["bikes_p10"] <= s["expected_bikes"] <= s["bikes_p90"]


def test_the_worked_example_from_planning():
    # 13 docks, 11 bikes (2 free), 9 expected to leave and 5 to arrive this hour
    s = station_outlook(11, 2, 9.0, 5.0)[60]
    assert s["expected_bikes"] == pytest.approx(6.8, abs=0.1)
    assert s["p_bike"] > 0.95 and s["p_dock"] > 0.95


def test_outlook_table_skips_closed_stations_and_missing_rates():
    status = pd.DataFrame({"bikes": [5, 0, 3], "docks": [5, 10, 3], "renting": [True, True, False]},
                          index=[1, 2, 3])
    rates = pd.DataFrame({"dep_rate": [1.0, np.nan, 1.0], "arr_rate": [1.0, 1.0, 1.0]}, index=[1, 2, 3])
    t = outlook_table(status, rates)
    assert list(t.index) == [1]
    assert {"p_bike_15", "p_dock_60", "expected_bikes_30"} <= set(t.columns)


def test_grid_matches_the_horizon_outlook():
    pb, pd_ = outlook_grid(11, 2, 9.0, 5.0)
    o = station_outlook(11, 2, 9.0, 5.0)
    assert len(pb) == 12
    assert pb[2] == pytest.approx(o[15]["p_bike"]) and pb[11] == pytest.approx(o[60]["p_bike"])
    assert pd_[5] == pytest.approx(o[30]["p_dock"])
