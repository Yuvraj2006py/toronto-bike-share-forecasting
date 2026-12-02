"""Operator dashboard: which stations need bikes or space in the next hour, and the track record."""

from __future__ import annotations

import pandas as pd
import pytest

from src.live.ops import station_need, track_record


def _record(day: str, hours: int, pred: float, actual: float, lag: float | None):
    ts = pd.date_range(day, periods=hours, freq="h")
    hist = pd.DataFrame({"station_id": 1, "hour_ts": ts, "gbm_pred": pred,
                         "lag_168h": float("nan") if lag is None else lag})
    flow = pd.DataFrame({"station_id": 1, "hour_ts": ts, "departures": actual})
    return hist, flow


def test_track_record_scores_each_day_and_the_launch_bar():
    # day 1: no history a week back (warm-up); day 2: last week's value is worse than the model
    h1, f1 = _record("2026-12-01", 24, pred=2.0, actual=2.5, lag=None)
    h2, f2 = _record("2026-12-02", 24, pred=2.0, actual=2.0, lag=3.0)
    rec = track_record(pd.concat([h1, h2]), pd.concat([f1, f2]), odds=None)

    d1, d2 = rec["days"]
    assert (d1["day"], d1["hours"], d1["predicted"], d1["estimated"]) == ("2026-12-01", 24, 48.0, 60.0)
    assert d1["bias_pct"] == pytest.approx(-20.0)
    assert d1["mae"] == pytest.approx(0.5) and d1["baseline_mae"] is None
    assert d2["bias_pct"] == 0.0 and d2["baseline_mae"] == pytest.approx(1.0)

    checks = {c["id"]: c for c in rec["checks"]}
    assert checks["beats_last_week"]["status"] == "pass"     # 0.0 vs 1.0 on the rows that have it
    assert checks["totals_within_10"]["status"] == "fail"    # day 1 was 20% low
    assert checks["odds_come_true"]["status"] == "waiting"   # no availability check yet
    assert rec["full_days"] == 2


def test_a_part_day_is_shown_but_not_judged():
    h, f = _record("2026-12-03", 6, pred=1.0, actual=3.0, lag=None)
    rec = track_record(h, f, odds=None)
    assert rec["days"][0]["hours"] == 6
    assert rec["full_days"] == 0
    checks = {c["id"]: c for c in rec["checks"]}
    assert checks["totals_within_10"]["status"] == "waiting"
    assert checks["beats_last_week"]["status"] == "waiting"


def test_odds_check_reads_the_calibration_bins_with_enough_cases():
    odds = {"hours": 29, "by_horizon": {"30": {"calibration_bike_forecast": [
        {"bin": "[0.6, 0.8)", "n": 800, "stated": 0.72, "happened": 0.69},
        {"bin": "[0.9, 0.95)", "n": 790, "stated": 0.93, "happened": 0.90},
        {"bin": "[0.4, 0.6)", "n": 20, "stated": 0.5, "happened": 0.9},  # too few cases to judge
    ]}}}
    h, f = _record("2026-12-01", 24, pred=2.0, actual=2.0, lag=None)
    check = {c["id"]: c for c in track_record(h, f, odds=odds)["checks"]}["odds_come_true"]
    assert check["status"] == "pass"
    assert check["worst_gap_pts"] == pytest.approx(3.0)


def test_no_bikes_and_steady_demand_turns_every_rider_away():
    # empty now, 6 riders an hour want a bike, nobody docks: all 6 are turned away
    need = station_need(bikes=0, docks=15, dep_rate=6.0, arr_rate=0.0)
    assert need["turned_away_pickup"] == pytest.approx(6.0, rel=0.02)
    assert need["turned_away_dropoff"] == 0.0
    assert need["empty_by_min"] == 5


def test_bring_is_the_poisson_stock_for_a_90_percent_hour():
    # 6 departures an hour, no arrivals: keeping a bike all hour with 90% needs b with
    # P(Poisson(6) <= b - 1) >= 0.9; P(<= 8) = 0.847, P(<= 9) = 0.916, so b = 10
    need = station_need(bikes=0, docks=15, dep_rate=6.0, arr_rate=0.0)
    assert need["bring"] == 10
    assert need["fill"] is False


def test_clear_mirrors_bring_for_a_full_station():
    need = station_need(bikes=15, docks=0, dep_rate=0.0, arr_rate=6.0)
    assert need["clear"] == 10
    assert need["bring"] == 0
    assert need["turned_away_dropoff"] == pytest.approx(6.0, rel=0.02)


def test_empty_by_is_the_first_five_minute_mark_past_even_odds():
    # 3 bikes, 6 departures an hour: P(3+ departures) is 0.456 at 25 min and 0.577 at 30 min
    need = station_need(bikes=3, docks=12, dep_rate=6.0, arr_rate=0.0)
    assert need["empty_by_min"] == 30


def test_a_station_too_busy_to_hold_out_is_filled():
    need = station_need(bikes=2, docks=8, dep_rate=30.0, arr_rate=0.0)
    assert need["bring"] == 8
    assert need["fill"] is True


def test_a_quiet_station_needs_nothing():
    need = station_need(bikes=6, docks=6, dep_rate=0.5, arr_rate=0.5)
    assert need == {**need, "bring": 0, "clear": 0, "empty_by_min": None, "full_by_min": None}
    assert need["turned_away_pickup"] < 0.01

