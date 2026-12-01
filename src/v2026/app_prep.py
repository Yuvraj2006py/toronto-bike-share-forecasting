"""Phase D step 1: map/API data from the v2026 model (replay of the Aug–Sep 2026 test window).

Reads the backtest predictions for the clean window (`fold_2026_augsep`, identical to the
Phase C test) and joins the feature values the model saw, so the station panel can show
"what the model looked at". Adds the GBM's Poisson median next to its mean.

Writes (gitignored) under data/processed/v2026/app/:
    app_hourly_preds.parquet   one row per scored station-hour
    stations_geo.parquet       station locations (copied from data/processed/, or GBFS)
    app_meta.json              window, row counts, MAE spot-check vs the backtest report

Run from project root:
    python -m src.v2026.app_prep
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import requests
from scipy.stats import poisson

from src.app_data import parse_gbfs_stations
from src.db import DATA_PROCESSED, PROJECT_ROOT

V2026 = DATA_PROCESSED / "v2026"
FOLD = "2026_augsep"
FOLD_PREDS = V2026 / "backtest_preds" / f"fold_{FOLD}.parquet"
FEATURES = V2026 / "features_v2026.parquet"
OUT_DIR = V2026 / "app"
BACKTEST_REPORT = PROJECT_ROOT / "reports" / "v2026" / "phase_c" / "backtest" / f"fold_{FOLD}.json"

WINDOW_LABEL = "Aug–Sep 2026"
MAE_TOLERANCE = 1e-3

CONTEXT_COLS = ["hour_of_day", "day_of_week", "is_weekend", "is_holiday",
                "temp_c", "precip_mm", "wind_speed_kmh"]
LAG_COLS = ["lag_1h", "lag_24h", "lag_168h", "roll_mean_24h"]

APP_COLUMNS = ["station_id", "hour_ts", "actual", "gbm_pred", "gbm_median", "station_how_4w",
               "weekly_naive", *CONTEXT_COLS, *LAG_COLS]


def poisson_median(mu: np.ndarray) -> np.ndarray:
    """Median of Poisson(mu): the single most-likely-to-be-closest whole number of rides."""
    return poisson.ppf(0.5, np.clip(mu, 1e-9, None)).astype("float32")


def build_table() -> pd.DataFrame:
    con = duckdb.connect()
    try:
        df = con.execute(
            f"""
            SELECT p.start_station_id AS station_id, p.hour_ts, p.y AS actual,
                   p.gbm_full_poisson AS gbm_pred, p.station_how_4w, p.weekly_naive,
                   {", ".join(f"f.{c}" for c in CONTEXT_COLS + LAG_COLS)}
            FROM read_parquet('{FOLD_PREDS.as_posix()}') p
            JOIN read_parquet('{FEATURES.as_posix()}') f
              ON f.start_station_id = p.start_station_id AND f.hour_ts = p.hour_ts
            ORDER BY p.hour_ts, p.start_station_id
            """
        ).fetchdf()
    finally:
        con.close()
    df["gbm_median"] = poisson_median(df["gbm_pred"].to_numpy())
    for c in ["actual", "gbm_pred", "station_how_4w", "weekly_naive"]:
        df[c] = df[c].astype("float32")
    return df[APP_COLUMNS]


def mae_check(df: pd.DataFrame) -> dict:
    """App numbers must match the backtest write-up, else the map and the README disagree."""
    report = json.loads(BACKTEST_REPORT.read_text(encoding="utf-8"))
    expected = {m["model"]: m["mae"] for m in report["overall"]}
    y = df["actual"].to_numpy()
    out = {}
    for col, model in [("gbm_pred", "gbm_full_poisson"), ("station_how_4w", "station_how_4w")]:
        mae = float(np.mean(np.abs(y - df[col].to_numpy())))
        out[model] = {"app_mae": round(mae, 4)}
        if model in expected:
            out[model]["backtest_mae"] = round(float(expected[model]), 4)
            if abs(mae - expected[model]) > MAE_TOLERANCE:
                raise AssertionError(f"{model}: app MAE {mae:.4f} != backtest {expected[model]:.4f}")
    out["gbm_median"] = {"app_mae": round(float(np.mean(np.abs(y - df["gbm_median"].to_numpy()))), 4)}
    return out


GBFS_STATION_INFO = "https://tor.publicbikesystem.net/ube/gbfs/v1/en/station_information"


def ensure_stations() -> Path:
    """Station locations for the replay map: GBFS station_information, valid Toronto points only.
    Fetched once and kept in data/processed/stations_geo.parquet."""
    path = DATA_PROCESSED / "stations_geo.parquet"
    if not path.exists():
        print("fetching GBFS station locations ...")
        resp = requests.get(GBFS_STATION_INFO, timeout=30)
        resp.raise_for_status()
        stations = parse_gbfs_stations(resp.json())
        DATA_PROCESSED.mkdir(parents=True, exist_ok=True)
        stations.to_parquet(path, index=False)
        print(f"  {len(stations):,} stations with valid Toronto coordinates")
    return path


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    print(f"building app table from {FOLD_PREDS.name} ...")
    df = build_table()
    checks = mae_check(df)

    stations_src = ensure_stations()
    shutil.copy2(stations_src, OUT_DIR / "stations_geo.parquet")
    geo_ids = set(pd.read_parquet(stations_src)["station_id"])
    scored = set(df["station_id"].unique())

    df.to_parquet(OUT_DIR / "app_hourly_preds.parquet", index=False)
    meta = {
        "generated_at": pd.Timestamp.now(tz="America/Toronto").isoformat(),
        "model_version": "v2026",
        "window_label": WINDOW_LABEL,
        "weather_note": "Weather is the forecast issued the day before that hour (what the model saw).",
        "source": {"preds": FOLD_PREDS.name, "models": ["gbm_full_poisson", "station_how_4w"]},
        "rows": int(len(df)),
        "hours": int(df["hour_ts"].nunique()),
        "hour_min": str(df["hour_ts"].min()),
        "hour_max": str(df["hour_ts"].max()),
        "stations_scored": len(scored),
        "stations_mapped": len(scored & geo_ids),
        "stations_missing_geo": len(scored - geo_ids),
        "mae_check": checks,
    }
    (OUT_DIR / "app_meta.json").write_text(json.dumps(meta, indent=2, default=str), encoding="utf-8")
    print(f"  {meta['rows']:,} station-hours, {meta['hours']} hours, "
          f"stations mapped {meta['stations_mapped']}/{meta['stations_scored']}")
    for k, v in checks.items():
        print(f"  {k}: {v}")
    print(f"wrote {OUT_DIR}")


if __name__ == "__main__":
    main()
