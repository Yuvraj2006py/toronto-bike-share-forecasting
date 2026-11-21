"""One-off profile: dense spine check + September shared-mask drop bias."""

from __future__ import annotations

import json

import pandas as pd

from src.fair_eval import STATION_HOW_4W_COL, add_station_how_4w, shared_scoring_mask
from src.modeling import TARGET, VAL_END, load_features


def main() -> None:
    df = load_features()
    df = add_station_how_4w(df).sort_values(["start_station_id", "hour_ts"])
    df["dt"] = df.groupby("start_station_id")["hour_ts"].diff()
    gaps = df["dt"].dropna()
    gap_hours = gaps.dt.total_seconds() / 3600.0

    print("=== DENSE SPINE ===")
    print("n_rows", len(df), "n_stations", df["start_station_id"].nunique())
    print("gap_hours value_counts head:")
    print(gap_hours.value_counts().head(10))
    print("n_gaps_ne_1h", int((gap_hours != 1.0).sum()))
    print("max_gap_h", float(gap_hours.max()) if len(gap_hours) else None)

    test = df[df["hour_ts"] >= VAL_END].copy()
    keep, summary = shared_scoring_mask(test)
    dropped = test.loc[~keep].copy()
    kept = test.loc[keep].copy()

    hist = (
        df[df["hour_ts"] < VAL_END]
        .groupby("start_station_id")
        .agg(
            first_hour=("hour_ts", "min"),
            n_train_hours=("hour_ts", "size"),
            train_departures=(TARGET, "sum"),
        )
    )
    dropped = dropped.join(hist, on="start_station_id")
    kept = kept.join(hist, on="start_station_id")
    dropped["new_station"] = dropped["n_train_hours"].fillna(0) < 672

    print("=== DROP PROFILE ===")
    print("n_dropped", len(dropped), "n_kept", len(kept))
    n_new = int(dropped["new_station"].sum())
    print(
        "dropped new_station (<4w train hist)",
        n_new,
        f"({100.0 * n_new / max(len(dropped), 1):.1f}%)",
    )
    print("dropped established", int((~dropped["new_station"]).sum()))
    print(
        "kept rows from stations with <4w train hist",
        int((kept["n_train_hours"].fillna(0) < 672).sum()),
    )

    q33 = hist["train_departures"].quantile(1 / 3)
    print("q33 train_departures", float(q33))
    print(
        "frac dropped rows from bottom-third stations",
        float((dropped["train_departures"].fillna(0) <= q33).mean()),
    )
    print(
        "frac kept rows from bottom-third stations",
        float((kept["train_departures"].fillna(0) <= q33).mean()),
    )
    print(
        "median train_departures (stations in dropped)",
        float(dropped.groupby("start_station_id")["train_departures"].first().median()),
    )
    print(
        "median train_departures (stations in kept)",
        float(kept.groupby("start_station_id")["train_departures"].first().median()),
    )

    for label, part in ("dropped", dropped), ("kept", kept):
        hod = part["hour_of_day"]
        print(
            label,
            "hod_mean",
            float(hod.mean()),
            "frac_night_0_5",
            float(((hod >= 0) & (hod <= 5)).mean()),
            "frac_am_7_9",
            float(((hod >= 7) & (hod <= 9)).mean()),
        )

    only_4w = (
        dropped[STATION_HOW_4W_COL].isna()
        & dropped["lag_168h"].notna()
        & dropped["lag_1h"].notna()
    )
    print("dropped with lag_1+lag_168 present but 4w missing", int(only_4w.sum()))
    print("dropped with lag_168 missing", int(dropped["lag_168h"].isna().sum()))
    print("mask summary drop_counts:")
    print(json.dumps(summary["drop_counts"], indent=2))


if __name__ == "__main__":
    main()
