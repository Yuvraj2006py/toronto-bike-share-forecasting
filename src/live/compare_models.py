"""Re-score saved live forecasts with another pair of models, on the features the job actually used.

Each file under forecast/history/ holds that hour's departures features; arrivals features are
rebuilt from derived/hourly_flow.parquet the same way the job builds them. Scores both model pairs
against the estimated departures and arrivals, overall and split by whether lag_168h existed.

    python -m src.live.compare_models --old-suffix _jul2026     # July models vs the deployed ones
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from src.live import departures as dep
from src.live import forecast as fc

CONTEXT = ["hour_of_day", "day_of_week", "month", "is_weekend", "is_holiday",
           "temp_c", "precip_mm", "wind_speed_kmh"]


def _predict(model, X: pd.DataFrame) -> np.ndarray:
    return np.clip(model.predict(X[list(model.feature_names_in_)].astype("float64")), 0, None)


def rescore(live_dir: Path, models: dict[str, tuple[Path, Path]]) -> pd.DataFrame:
    hourly = pd.read_parquet(fc.derived_path(live_dir))
    loaded = {k: (joblib.load(d), joblib.load(a)) for k, (d, a) in models.items()}
    rows = []
    for p in sorted((fc.forecast_dir(live_dir) / "history").glob("date=*/hour=*.parquet")):
        f = pd.read_parquet(p).set_index("station_id")
        target = pd.Timestamp(f["hour_ts"].iloc[0])
        a = fc.history_features(hourly, target, "arrivals").reindex(f.index)
        for c in CONTEXT:
            a[c] = f[c]
        a["dep_lag_1h"] = f["lag_1h"]
        out = pd.DataFrame({"station_id": f.index, "hour_ts": target,
                            "has_lag_168h": f["lag_168h"].notna().to_numpy()})
        for k, (dm, am) in loaded.items():
            out[f"dep_{k}"] = _predict(dm, f)
            out[f"arr_{k}"] = _predict(am, a)
        rows.append(out)
    preds = pd.concat(rows, ignore_index=True)
    j = preds.merge(hourly[["station_id", "hour_ts", "departures", "arrivals"]],
                    on=["station_id", "hour_ts"])
    return j[j["departures"].notna() & j["arrivals"].notna()]


def summarize(j: pd.DataFrame, names: list[str]) -> dict:
    def block(g: pd.DataFrame) -> dict:
        out = {"rows": len(g), "hours": int(g["hour_ts"].nunique())}
        if g.empty:
            return out
        for side, actual in (("dep", "departures"), ("arr", "arrivals")):
            out[f"{actual}_estimated"] = float(g[actual].sum())
            for k in names:
                pred = g[f"{side}_{k}"]
                out[f"{actual}_{k}_mae"] = float((pred - g[actual]).abs().mean())
                out[f"{actual}_{k}_bias_pct"] = float((pred.sum() - g[actual].sum()) / g[actual].sum() * 100)
        return out

    return {"all": block(j), "with_lag_168h": block(j[j["has_lag_168h"]]),
            "without_lag_168h": block(j[~j["has_lag_168h"]]),
            "by_day": {str(d.date()): block(g) for d, g in j.groupby(j["hour_ts"].dt.normalize())}}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--live-dir", type=Path, default=dep.LIVE_DIR)
    ap.add_argument("--old-suffix", default="_jul2026", help="model files compared against ...")
    ap.add_argument("--new-suffix", default="", help="... these (default: the deployed files)")
    ap.add_argument("--out", type=Path)
    a = ap.parse_args()
    mdir = fc.MODEL_PATH.parent

    def pair(suffix: str) -> tuple[Path, Path]:
        return (mdir / f"{fc.MODEL_PATH.stem}{suffix}.joblib",
                mdir / f"{fc.ARRIVALS_MODEL_PATH.stem}{suffix}.joblib")

    models = {"old": pair(a.old_suffix), "new": pair(a.new_suffix)}
    res = summarize(rescore(a.live_dir, models), list(models))
    text = json.dumps(res, indent=2)
    if a.out:
        a.out.write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
