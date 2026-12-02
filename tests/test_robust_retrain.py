"""Robust retrain: training rows are masked to look like live warm-up and poller outages."""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.live import forecast as fc
from src.v2026.robust_retrain import mask_history, warmup_view


def _frame(n: int = 200_000) -> pd.DataFrame:
    rng = np.random.default_rng(1)
    cols = ["lag_1h", "lag_24h", "lag_168h", "roll_mean_24h", "roll_std_24h",
            "roll_mean_168h", "roll_std_168h"]
    return pd.DataFrame({c: rng.random(n).astype("float32") + 1 for c in cols})


def test_mask_hits_the_planned_shares_and_leaves_the_rest_alone():
    df = _frame()
    before = df.copy()
    mask_history(df, np.random.default_rng(0), short=0.20, day_only=0.10, no_day=0.05)

    no_week = df["lag_168h"].isna()
    one_day = no_week & (df["roll_mean_168h"] == df["roll_mean_24h"])
    assert abs(no_week.mean() - 0.20) < 0.005
    assert abs(one_day.mean() - 0.10) < 0.005
    assert abs(df["lag_24h"].isna().mean() - 0.05) < 0.005
    # one-day rows carry the 24 h window in both rolling columns, std included
    assert (df.loc[one_day, "roll_std_168h"] == df.loc[one_day, "roll_std_24h"]).all()
    # untouched rows are byte-identical; lag_1h is never masked
    keep = ~no_week & df["lag_24h"].notna()
    pd.testing.assert_frame_equal(df[keep], before[keep])
    pd.testing.assert_frame_equal(df[["lag_1h"]], before[["lag_1h"]])


def test_one_day_mask_matches_what_live_computes_after_one_day_of_polling():
    # 24 hours of poller history before the target hour: live leaves lag_168h empty and the
    # 168 h window holds only those 24 hours, so it equals the 24 h window.
    target = pd.Timestamp("2026-11-30 12:00")
    hours = pd.date_range(target - pd.Timedelta(hours=24), periods=24, freq="h")
    hourly = pd.DataFrame({"station_id": "7000", "hour_ts": hours,
                           "departures": np.arange(24, dtype="float64") % 5})
    live = fc.history_features(hourly, target).iloc[0]
    assert np.isnan(live["lag_168h"])
    assert live["roll_mean_168h"] == live["roll_mean_24h"]
    assert live["roll_std_168h"] == live["roll_std_24h"]


def test_warmup_view_is_a_copy_with_the_week_removed():
    df = _frame(10)
    one_day = warmup_view(df, one_day=True)
    week_gap = warmup_view(df, one_day=False)
    assert one_day["lag_168h"].isna().all() and week_gap["lag_168h"].isna().all()
    assert (one_day["roll_mean_168h"] == df["roll_mean_24h"]).all()
    assert (week_gap["roll_mean_168h"] == df["roll_mean_168h"]).all()
    assert df["lag_168h"].notna().all()  # the input is untouched
