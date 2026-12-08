"""Live track: departures estimated from snapshots, the forecast job, and the /api/live endpoints."""

from __future__ import annotations

from datetime import datetime, timezone

import joblib
import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sklearn.ensemble import HistGradientBoostingRegressor

from src.api import create_app
from src.live import departures as dep
from src.live import forecast as fc
from src.live.store import station_name
from src.modeling import GBM_FEATURES


@pytest.fixture(autouse=True)
def clock_at_the_test_data(monkeypatch):
    """The job reads only the last 8 days, so the fixtures' dates would age out of a real clock."""
    real = fc.update_hourly
    monkeypatch.setattr(fc, "update_hourly",
                        lambda live_dir, now_utc: real(live_dir, pd.Timestamp("2026-11-30T20:00Z")))


def _snaps(station: str, bikes: list[int], docks: list[int], start="2026-11-30T13:00:00Z",
           renting: bool = True) -> pd.DataFrame:
    ts = pd.date_range(start, periods=len(bikes), freq="min")
    return pd.DataFrame({"ts": ts, "station_id": station, "bikes": np.array(bikes, dtype="float32"),
                         "docks": np.array(docks, dtype="float32"), "renting": renting})


def test_departure_needs_a_freed_dock_and_trucks_are_capped():
    # minute 1: a rider leaves (bike -1, dock +1); minute 2: a bike breaks (bike -1, dock unchanged);
    # minute 3: a truck takes 8 bikes (counted as MINUTE_CAP); minute 4: a bike arrives (not a departure)
    s = _snaps("7000", [10, 9, 8, 0, 1], [5, 6, 6, 14, 13])
    m = dep.minute_departures(s)
    assert m["departures"].tolist() == [1, 0, dep.MINUTE_CAP, 0]


def test_a_steady_truck_run_is_not_counted_but_riders_are():
    # 10 straight minutes of losing 1-2 bikes (a truck loading), then two separate rider departures
    bikes = [40, 39, 37, 36, 34, 33, 31, 30, 28, 27, 25, 25, 24, 24, 24, 23]
    docks = [47 - b for b in bikes]
    m = dep.minute_departures(_snaps("7365", bikes, docks))
    assert m["truck"].sum() == 10
    assert m["departures"].sum() == 2


def test_arrivals_mirror_departures_and_truck_drop_offs_are_ignored():
    # a rider docks (bike +1, dock -1); a repaired bike returns to service (bike +1, docks same);
    # then a truck unloads 10 minutes straight
    bikes = [5, 6, 7] + [7 + 2 * i for i in range(1, 11)]
    docks = [20, 19, 19] + [19 - 2 * i for i in range(1, 11)]
    m = dep.minute_departures(_snaps("7000", bikes, docks))
    assert m["arrivals"].iloc[:2].tolist() == [1, 0]
    assert m["truck_in"].sum() == 10 and m["arrivals"].sum() == 1
    assert m["departures"].sum() == 0


def test_hourly_estimate_scales_for_missing_minutes_and_drops_thin_hours():
    # 13:00 UTC = 08:00 Toronto. 50 pairs seen, one departure per minute pair on even minutes.
    bikes = [100 - (i + 1) // 2 for i in range(51)]
    docks = [10 + (i + 1) // 2 for i in range(51)]
    h = dep.hourly_flow(_snaps("7000", bikes, docks))
    row = h.iloc[0]
    assert row["hour_ts"] == pd.Timestamp("2026-11-30 08:00")
    assert row["complete"]
    assert row["departures"] == pytest.approx(25 * 60 / 50)
    thin = dep.hourly_flow(_snaps("7001", [5] * 20, [5] * 20))
    assert not thin.iloc[0]["complete"] and np.isnan(thin.iloc[0]["departures"])


def test_station_out_of_service_is_not_history():
    h = dep.hourly_flow(_snaps("7000", [5] * 61, [5] * 61, renting=False))
    assert not h.iloc[0]["in_service"] and np.isnan(h.iloc[0]["departures"])


def test_history_features_line_up_with_the_trip_pipeline():
    target = pd.Timestamp("2026-12-08 09:00")
    hours = pd.date_range(target - pd.Timedelta(hours=168), target - pd.Timedelta(hours=1), freq="h")
    hourly = pd.DataFrame({"station_id": 7000, "hour_ts": hours, "departures": np.arange(168, dtype=float)})
    f = fc.history_features(hourly, target).loc[7000]
    assert f["lag_1h"] == 167 and f["lag_24h"] == 144 and f["lag_168h"] == 0
    assert f["roll_mean_24h"] == pytest.approx(np.arange(144, 168).mean())
    assert f["roll_std_168h"] == pytest.approx(np.arange(168).std(ddof=1))


def test_calendar_uses_sunday_zero_like_duckdb():
    sun = fc.calendar_features(pd.Timestamp("2026-11-29 10:00"))
    assert sun["day_of_week"] == 0 and sun["is_weekend"] == 1
    xmas = fc.calendar_features(pd.Timestamp("2026-12-25 10:00"))
    assert xmas["is_holiday"] == 1


@pytest.fixture()
def live_dir(tmp_path):
    """A tiny poller folder: two stations, one day of minute files, a station_information snapshot."""
    info_dir = tmp_path / "station_information" / "date=2026-11-30"
    info_dir.mkdir(parents=True)
    pd.DataFrame({
        "station_id": ["7000", "7001"],
        "name": ["[{'text': 'Fort York  Blvd / Capreol Ct', 'language': 'en'}]", "Bay St / Queen St"],
        "lat": [43.6397, 43.6520], "lon": [-79.3961, -79.3800], "capacity": [47, 19],
    }).to_parquet(info_dir / "station_information_20261130T060000Z.parquet")
    status_dir = tmp_path / "station_status" / "date=2026-11-30"
    status_dir.mkdir(parents=True)
    rng = np.random.default_rng(0)
    bikes = {"7000": 30, "7001": 3}
    for ts in pd.date_range("2026-11-30T16:58:00Z", "2026-11-30T19:59:00Z", freq="min"):
        rows = []
        for sid, cap in (("7000", 47), ("7001", 19)):
            bikes[sid] = int(np.clip(bikes[sid] + rng.integers(-1, 2), 0, cap))
            rows.append({"poll_ts_utc": ts.strftime("%Y-%m-%dT%H:%M:%S.000000Z"), "station_id": sid,
                         "num_vehicles_available": bikes[sid], "num_docks_available": cap - bikes[sid],
                         "is_renting": True, "is_installed": True})
        pd.DataFrame(rows).to_parquet(status_dir / f"poll_{ts:%Y%m%dT%H%M%SZ}.parquet")
    return tmp_path


@pytest.fixture()
def tiny_model(tmp_path):
    rng = np.random.default_rng(1)
    X = pd.DataFrame(rng.random((400, len(GBM_FEATURES))), columns=GBM_FEATURES)
    y = rng.poisson(1.0, 400)
    model = HistGradientBoostingRegressor(loss="poisson", max_iter=10).fit(X, y)
    path = tmp_path / "model.joblib"
    joblib.dump(model, path)
    return path


@pytest.fixture()
def tiny_arrivals_model(tmp_path):
    feats = GBM_FEATURES + ["dep_lag_1h", "city_dep_lag_1h"]
    rng = np.random.default_rng(2)
    X = pd.DataFrame(rng.random((400, len(feats))), columns=feats)
    model = HistGradientBoostingRegressor(loss="poisson", max_iter=10).fit(X, rng.poisson(1.0, 400))
    path = tmp_path / "arrivals.joblib"
    joblib.dump(model, path)
    return path


def test_forecast_job_writes_latest_and_history(live_dir, tiny_model, tiny_arrivals_model):
    target = pd.Timestamp("2026-11-30 14:00")
    wx = {"temp_c": 1.0, "precip_mm": 0.0, "wind_speed_kmh": 10.0}
    s = fc.run(live_dir, target, tiny_model, weather=wx, arrivals_model_path=tiny_arrivals_model)
    latest = pd.read_parquet(live_dir / "forecast" / "latest.parquet")
    assert {"arr_pred", "arr_median"} <= set(latest.columns) and latest["arr_pred"].notna().all()
    assert s["predicted_arrivals_total"] == pytest.approx(latest["arr_pred"].sum())
    assert s["stations"] == 2 and s["hour_ts"] == "2026-11-30T14:00:00"
    assert (live_dir / "forecast" / "latest.parquet").exists()
    assert (live_dir / "forecast" / "history" / "date=2026-11-30" / "hour=14.parquet").exists()
    assert s["history"]["full"] is False  # one day of history: no lag_168h yet
    fc.run(live_dir, target + pd.Timedelta(hours=1), tiny_model, weather=wx, arrivals_model_path=tiny_arrivals_model)
    s2 = fc.run(live_dir, target + pd.Timedelta(hours=2), tiny_model, weather=wx,
                arrivals_model_path=tiny_arrivals_model)
    assert s2["recent_score"]["hours"] >= 1  # 14:00 and 15:00 are now scored against estimates
    assert s2["recent_score"]["arrivals"]["hours"] >= 1


def test_live_endpoints(live_dir, tiny_model, tiny_arrivals_model):
    fc.run(live_dir, pd.Timestamp("2026-11-30 14:00"), tiny_model,
           weather={"temp_c": 1.0, "precip_mm": 0.0, "wind_speed_kmh": 10.0},
           arrivals_model_path=tiny_arrivals_model)
    clock = lambda: datetime(2026, 11, 30, 19, 30, tzinfo=timezone.utc)  # 14:30 Toronto  # noqa: E731
    app = create_app(data_dir=live_dir / "no_replay", clock=clock, live_dir=live_dir)
    with TestClient(app) as client:
        body = client.get("/api/live").json()
        assert body["stats"]["stations_on_map"] == 2
        props = {f["properties"]["station_id"]: f["properties"] for f in body["features"]["features"]}
        assert props[7000]["name"] == "Fort York Blvd / Capreol Ct"
        assert props[7000]["bikes"] + props[7000]["docks"] == 47
        assert body["live"]["forecast_is_current"] is True
        assert body["live"]["stale"] is False
        day = client.get("/api/live/day").json()
        assert len(day["hours"]) == 24
        st = client.get("/api/live/station/7001").json()
        assert st["now"]["bikes"] + st["now"]["docks"] == 19
        assert st["series"][-1]["hour_ts"] == "2026-11-30T14:00:00"
        assert "arr_pred" in props[7000]
        assert client.get("/api/live/station/9999").status_code == 404
        out = client.get("/api/live/outlook").json()
        assert out["step_min"] == 5 and out["steps"] == 12
        st0 = {s["id"]: s for s in out["stations"]}[7000]
        assert len(st0["p_bike"]) == 12 and all(0 <= v <= 1 for v in st0["p_dock"])
        assert st0["ebikes"] == 0 and st0["bikes"] + st0["docks"] == 47


def test_ops_ranks_stations_and_reports_the_track_record(live_dir, tiny_model, tiny_arrivals_model,
                                                         monkeypatch):
    from src.live import store

    wx = {"temp_c": 1.0, "precip_mm": 0.0, "wind_speed_kmh": 10.0}
    for h in (13, 14):
        fc.run(live_dir, pd.Timestamp(f"2026-11-30 {h}:00"), tiny_model, weather=wx,
               arrivals_model_path=tiny_arrivals_model)
    monkeypatch.setattr(store, "OPS_MIN_TURNED_AWAY", 0.0)  # list every station, busiest first
    clock = lambda: datetime(2026, 11, 30, 19, 30, tzinfo=timezone.utc)  # noqa: E731
    app = create_app(data_dir=live_dir / "no_replay", clock=clock, live_dir=live_dir)
    with TestClient(app) as client:
        body = client.get("/api/live/ops").json()
    assert {p["id"] for p in body["map"]} == {7000, 7001}
    rows = body["needs_bikes"]["stations"]
    assert body["needs_bikes"]["count"] == 2 and len(rows) == 2
    assert rows[0]["turned_away_pickup"] >= rows[1]["turned_away_pickup"]
    assert rows[0]["capacity"] in (47, 19) and rows[0]["move"] >= 0
    rec = body["record"]
    assert rec["days"][0]["day"] == "2026-11-30" and rec["days"][0]["hours"] >= 1
    assert {c["id"]: c["status"] for c in rec["checks"]} == {
        "beats_last_week": "waiting", "totals_within_10": "waiting", "odds_come_true": "waiting"}
    assert body["live"]["stale"] is False
    assert body["have_forecast"] is True


def test_ops_without_a_forecast_never_says_all_clear(live_dir):
    clock = lambda: datetime(2026, 11, 30, 19, 30, tzinfo=timezone.utc)  # noqa: E731
    app = create_app(data_dir=live_dir / "no_replay", clock=clock, live_dir=live_dir)
    with TestClient(app) as client:
        body = client.get("/api/live/ops").json()
    assert body["have_forecast"] is False
    assert body["needs_bikes"]["count"] == 0  # empty because nothing was forecast, not because all is well


def test_live_without_poller_data_is_503(tmp_path):
    app = create_app(data_dir=tmp_path / "x", live_dir=tmp_path / "empty")
    with TestClient(app) as client:
        assert client.get("/api/live").status_code == 503


def test_station_name_parses_gbfs_v3_list():
    assert station_name("[{'text': \"Strachan Ave / Princes' Blvd\", 'language': 'en'}]") == \
        "Strachan Ave / Princes' Blvd"
    assert station_name("Bay St / Queen St") == "Bay St / Queen St"


def test_outlook_is_rebuilt_in_the_background_after_a_new_poll(live_dir, tiny_model, tiny_arrivals_model):
    from src.live.store import LiveStore

    fc.run(live_dir, pd.Timestamp("2026-11-30 14:00"), tiny_model,
           weather={"temp_c": 1.0, "precip_mm": 0.0, "wind_speed_kmh": 10.0},
           arrivals_model_path=tiny_arrivals_model)
    store = LiveStore(live_dir, now=lambda: datetime(2026, 11, 30, 19, 30, tzinfo=timezone.utc))
    first = store.outlook_payload()
    bikes = {s["id"]: s["bikes"] for s in first["stations"]}

    # a new poll lands: 7000 now holds 0 bikes
    day = live_dir / "station_status" / "date=2026-11-30"
    pd.DataFrame([
        {"poll_ts_utc": "2026-11-30T20:00:05.000000Z", "station_id": "7000", "num_vehicles_available": 0,
         "num_docks_available": 47, "is_renting": True, "is_installed": True},
        {"poll_ts_utc": "2026-11-30T20:00:05.000000Z", "station_id": "7001", "num_vehicles_available": 3,
         "num_docks_available": 16, "is_renting": True, "is_installed": True},
    ]).to_parquet(day / "poll_20261130T200005Z.parquet")

    stale = store.outlook_payload()  # served at once from the previous build
    assert {s["id"]: s["bikes"] for s in stale["stations"]} == bikes
    assert store._outlook_thread is not None
    store._outlook_thread.join(timeout=30)
    fresh = store.outlook_payload()
    assert {s["id"]: s["bikes"] for s in fresh["stations"]}[7000] == 0
    assert fresh["as_of_utc"].startswith("2026-11-30T20:00:05")


def test_outlook_follows_a_new_forecast_not_only_a_new_poll(live_dir, tiny_model, tiny_arrivals_model):
    """The cache-key bug from the audit: a new forecast must reach the next answer."""
    from src.live.store import LiveStore

    wx = {"temp_c": 1.0, "precip_mm": 0.0, "wind_speed_kmh": 10.0}
    fc.run(live_dir, pd.Timestamp("2026-11-30 14:00"), tiny_model, weather=wx, arrivals_model_path=tiny_arrivals_model)
    store = LiveStore(live_dir, now=lambda: datetime(2026, 11, 30, 19, 30, tzinfo=timezone.utc))
    assert store.outlook_payload()["forecast_hour"] == "2026-11-30T14:00:00"

    fc.run(live_dir, pd.Timestamp("2026-11-30 15:00"), tiny_model, weather=wx, arrivals_model_path=tiny_arrivals_model)
    store.outlook_payload()  # notices the change and rebuilds in the background
    store._outlook_thread.join(timeout=30)
    assert store.outlook_payload()["forecast_hour"] == "2026-11-30T15:00:00"


def test_forecast_history_cache_keeps_only_nearby_days(live_dir, tiny_model):
    from src.live.store import LiveStore

    wx = {"temp_c": 1.0, "precip_mm": 0.0, "wind_speed_kmh": 10.0}
    for day in ("2026-11-26", "2026-11-28", "2026-11-30"):
        fc.run(live_dir, pd.Timestamp(f"{day} 14:00"), tiny_model, weather=wx, arrivals_model_path=None)
    store = LiveStore(live_dir)
    for day in ("2026-11-26", "2026-11-28", "2026-11-30"):
        assert store.forecast_history(pd.Timestamp(day)) is not None
    assert sorted(k for k in store._cache if k.startswith("hist")) == ["hist20261130"]


def test_repeated_hour_when_clocks_fall_back_is_left_out():
    # 2027-11-07: 05:00-06:59 UTC is 01:00 EDT then 01:00 EST, one local label for two hours
    s = _snaps("7000", [10] * 120, [10] * 120, start="2027-11-07T05:00:00Z")
    h = dep.hourly_flow(s)
    one_am = h[h["hour_ts"] == pd.Timestamp("2027-11-07 01:00")].iloc[0]
    assert not one_am["complete"] and np.isnan(one_am["departures"]) and np.isnan(one_am["arrivals"])


def test_the_job_forecasts_the_hour_in_progress_until_50_past_then_the_next_one():
    # 9:12 Toronto (14:12 UTC in December): the 9 AM hour; from 9:50 the 10 AM hour
    assert fc.target_hour(pd.Timestamp("2026-12-03 14:12", tz="UTC")) == pd.Timestamp("2026-12-03 09:00")
    assert fc.target_hour(pd.Timestamp("2026-12-03 14:49", tz="UTC")) == pd.Timestamp("2026-12-03 09:00")
    assert fc.target_hour(pd.Timestamp("2026-12-03 14:50", tz="UTC")) == pd.Timestamp("2026-12-03 10:00")


def test_the_live_block_says_which_hour_is_shown_and_how_long_is_left():
    from src.live.store import forecast_window

    now = pd.Timestamp("2026-12-03 14:12", tz="UTC")  # 9:12 Toronto
    w = forecast_window("2026-12-03T09:00:00", now)
    assert w == {"start": "2026-12-03T09:00:00", "end": "2026-12-03T10:00:00", "minutes_left": 48,
                 "starts_in_min": 0, "current": True}
    nxt = forecast_window("2026-12-03T10:00:00", pd.Timestamp("2026-12-03 14:52", tz="UTC"))
    assert nxt["starts_in_min"] == 8 and nxt["minutes_left"] == 60 and nxt["current"] is True
    old = forecast_window("2026-12-03T07:00:00", now)
    assert old["current"] is False


def test_a_live_station_carries_arrivals_and_its_chances_at_the_end_of_the_hour(live_dir, tiny_model, tiny_arrivals_model):
    fc.run(live_dir, pd.Timestamp("2026-11-30 14:00"), tiny_model,
           weather={"temp_c": 1.0, "precip_mm": 0.0, "wind_speed_kmh": 10.0},
           arrivals_model_path=tiny_arrivals_model)
    clock = lambda: datetime(2026, 11, 30, 19, 30, tzinfo=timezone.utc)  # noqa: E731
    app = create_app(data_dir=live_dir / "no_replay", clock=clock, live_dir=live_dir)
    with TestClient(app) as client:
        st = client.get("/api/live/station/7001").json()
    assert st["predictions"]["arr_pred"] is not None
    hour = st["outlook"]
    assert 0 <= hour["p_bike_end"] <= 1 and 0 <= hour["p_dock_end"] <= 1
    assert hour["minutes"] == 30  # 2:30 PM, and the forecast hour ends at 3 PM


def test_neighbour_inputs_count_open_stations_nearby_not_itself():
    from src.live import neighbours as nb
    # A and B ~330 m apart, C ~780 m from A; D closed last hour, next to A
    geo = pd.DataFrame({"lat": [43.6500, 43.6530, 43.6570, 43.6501], "lon": [-79.3800, -79.3800, -79.3800, -79.3801]},
                       index=pd.Index([1, 2, 3, 4], name="station_id"))
    prev = pd.Series({1: 5.0, 2: 3.0, 3: 7.0, 4: np.nan})
    out = nb.one_hour(prev, geo)
    assert list(out.columns) == nb.COLUMNS
    assert out.loc[1, "nb500_lag_1h"] == 3.0 and out.loc[1, "nb500_n"] == 1  # B only: D is closed
    assert out.loc[1, "nb1000_lag_1h"] == 10.0 and out.loc[1, "nb1000_n"] == 2  # B and C
    assert out.loc[4, "nb500_lag_1h"] == 8.0  # a closed station still sees its open neighbours
    assert out.loc[3, "lat"] == pytest.approx(43.6570)


def test_forecast_job_runs_the_neighbour_model(live_dir, tiny_arrivals_model, tmp_path):
    from src.live import neighbours as nb
    feats = GBM_FEATURES + ["arr_lag_1h", *nb.COLUMNS]
    rng = np.random.default_rng(3)
    X = pd.DataFrame(rng.random((400, len(feats))), columns=feats)
    path = tmp_path / "nb_model.joblib"
    joblib.dump(HistGradientBoostingRegressor(loss="poisson", max_iter=10).fit(X, rng.poisson(1.0, 400)), path)
    target = pd.Timestamp("2026-11-30 14:00")
    s = fc.run(live_dir, target, path, weather={"temp_c": 1.0, "precip_mm": 0.0, "wind_speed_kmh": 10.0},
               arrivals_model_path=tiny_arrivals_model)
    latest = pd.read_parquet(live_dir / "forecast" / "latest.parquet")
    assert s["stations"] == 2 and latest["gbm_pred"].notna().all()
    assert "arr_lag_1h" in latest.columns and not any(c.endswith(("_x", "_y")) for c in latest.columns)
    hourly = pd.read_parquet(fc.derived_path(live_dir))
    got = fc.neighbour_features(hourly, target, pd.Index([7000, 7001]), live_dir)
    assert (got["nb1000_n"] == 0).all()  # the two test stations are ~1.9 km apart
    assert got["arr_lag_1h"].notna().all() and got["lat"].notna().all()
