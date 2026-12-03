"""In-memory store behind the Phase 6 API.

Loads the prep outputs once, indexes rows by hour, and builds the payloads the map
and station panel need. Every payload for an hour takes its weather and calendar
from that hour's rows, so the context strip can never drift from the predictions.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from src.app_data import build_hour_context

PREDS_FILE = "app_hourly_preds.parquet"  # v2026 (src/v2026/app_prep.py)
STATIONS_FILE = "stations_geo.parquet"
META_FILE = "app_meta.json"
FLOWS_FILE = "app_flows.parquet"  # src/v2026/flows.py; optional

# Shown in the station panel when present. v2026 has the median and the 4-week baseline;
# the POC has the Poisson GLM instead.
PREDICTION_COLUMNS = ["actual", "gbm_pred", "gbm_median", "station_how_4w", "weekly_naive",
                      "poisson_pred"]
LAG_COLUMNS = ["lag_1h", "lag_24h", "lag_168h", "roll_mean_24h"]
SERIES_HOURS = 24

ATTRIBUTION = [
    {"label": "Ridership: City of Toronto, Open Government Licence – Toronto",
     "url": "https://open.toronto.ca/open-data-licence/"},
    {"label": "Weather: Open-Meteo", "url": "https://open-meteo.com/"},
    {"label": "Stations: Bike Share Toronto GBFS",
     "url": "https://tor.publicbikesystem.net/ube/gbfs/v1/"},
    {"label": "Basemap: OpenFreeMap, © OpenStreetMap contributors",
     "url": "https://openfreemap.org/"},
]


class DataUnavailable(RuntimeError):
    """Prep outputs are missing; the API answers 503 instead of a blank map."""


class HourNotFound(LookupError):
    pass


class StationNotFound(LookupError):
    pass


def _round(value: Any, digits: int = 2) -> float | None:
    if value is None:
        return None
    f = float(value)
    return None if np.isnan(f) else round(f, digits)


def _read_narrow(path: Path) -> pd.DataFrame:
    """The replay table (1.5M rows) with narrow types, cast inside Arrow and converted with the Arrow
    buffers freed as it goes, so loading peaks near one copy: it has to fit beside the poller on a
    1 GB VM. Every value goes out rounded to 2 decimals or less, so float32 changes nothing a client sees."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    table = pq.read_table(path)
    fields = []
    for f in table.schema:
        if f.name == "station_id":
            fields.append(pa.field(f.name, pa.int32()))
        elif pa.types.is_integer(f.type) or pa.types.is_floating(f.type):
            fields.append(pa.field(f.name, pa.float32()))
        else:
            fields.append(f)
    table = table.cast(pa.schema(fields))
    df = table.to_pandas(self_destruct=True, split_blocks=True)
    del table
    df["hour_ts"] = pd.to_datetime(df["hour_ts"])
    return df


@dataclass
class AppStore:
    preds: pd.DataFrame
    stations: pd.DataFrame
    meta: dict[str, Any]
    flows: pd.DataFrame | None = None  # area-to-area ride flows per hour, for the map's arcs

    @classmethod
    def load(cls, data_dir: Path) -> AppStore:
        preds_path = data_dir / PREDS_FILE
        stations_path = data_dir / STATIONS_FILE
        missing = [p.name for p in (preds_path, stations_path) if not p.exists()]
        if missing:
            raise DataUnavailable(
                f"missing {', '.join(missing)} in {data_dir}; run `python -m src.v2026.app_prep` first"
            )
        preds = _read_narrow(preds_path)
        stations = pd.read_parquet(stations_path).set_index("station_id")
        meta_path = data_dir / META_FILE
        meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
        flows_path = data_dir / FLOWS_FILE
        flows = pd.read_parquet(flows_path) if flows_path.exists() else None
        return cls(preds=preds, stations=stations, meta=meta, flows=flows)

    def __post_init__(self) -> None:
        # app_prep writes the rows in this order already; sorting anyway would copy 1.5M rows
        order = self.preds["hour_ts"].to_numpy().astype("int64") * 100_000 + self.preds["station_id"].to_numpy()
        if not (order[1:] >= order[:-1]).all():
            self.preds.sort_values(["hour_ts", "station_id"], inplace=True, ignore_index=True)
        del order
        self.hours = pd.DatetimeIndex(self.preds["hour_ts"].unique()).sort_values()
        self._hour_slices: dict[pd.Timestamp, slice] = {}
        hour_values = self.preds["hour_ts"].to_numpy()
        starts = np.searchsorted(hour_values, self.hours.to_numpy(), side="left")
        ends = np.searchsorted(hour_values, self.hours.to_numpy(), side="right")
        for ts, s, e in zip(self.hours, starts, ends):
            self._hour_slices[pd.Timestamp(ts)] = slice(int(s), int(e))
        on_map = self.preds["station_id"].isin(self.stations.index)
        # Fixed colour scale across every hour so scrubbing time shows real change.
        self.pred_scale_max = float(np.quantile(self.preds.loc[on_map, "gbm_pred"], 0.99))
        self.prediction_columns = [c for c in PREDICTION_COLUMNS if c in self.preds.columns]
        self.baseline = "station_how_4w" if "station_how_4w" in self.preds.columns else "weekly_naive"
        self.accuracy = self._station_accuracy()
        # Citywide totals per hour over stations on the map: the time strip's day curve
        # (three columns only, not a copy of the whole frame).
        mapped = self.preds.loc[on_map, ["hour_ts", "gbm_pred", "actual"]]
        self.hour_totals = mapped.groupby("hour_ts").agg(
            predicted_total=("gbm_pred", "sum"), actual_total=("actual", "sum")
        ).astype("float64")

    @property
    def window_label(self) -> str:
        return str(self.meta.get("window_label", "Sep 2024"))

    def _station_accuracy(self) -> pd.DataFrame:
        """Per-station track record over the whole window: how far off the model usually is."""
        p = self.preds
        frame = pd.DataFrame({
            "station_id": p["station_id"],
            "actual": p["actual"],
            "gbm_pred": p["gbm_pred"],
            "gbm_err": (p["gbm_pred"] - p["actual"]).abs(),
            "base_err": (p[self.baseline] - p["actual"]).abs(),
        })
        g = frame.groupby("station_id")
        return pd.DataFrame({
            "hours": g.size(),
            "gbm_mae": g["gbm_err"].mean(),
            "baseline_mae": g["base_err"].mean(),
            "actual_total": g["actual"].sum(),
            "predicted_total": g["gbm_pred"].sum(),
        })

    def hour_rows(self, hour: pd.Timestamp) -> pd.DataFrame:
        key = pd.Timestamp(hour)
        if key not in self._hour_slices:
            raise HourNotFound(
                f"hour {key.isoformat()} is outside the demo window "
                f"({self.hours.min().isoformat()} – {self.hours.max().isoformat()})"
            )
        return self.preds.iloc[self._hour_slices[key]]

    def context(self, hour: pd.Timestamp) -> dict[str, Any]:
        rows = self.hour_rows(hour)
        return build_hour_context(rows.iloc[0])

    def map_payload(self, hour: pd.Timestamp) -> dict[str, Any]:
        rows = self.hour_rows(hour)
        mapped = rows[rows["station_id"].isin(self.stations.index)]
        geo = self.stations.loc[mapped["station_id"]]
        features = [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [round(lon, 6), round(lat, 6)]},
                "properties": {
                    "station_id": int(sid),
                    "name": name,
                    "gbm_pred": _round(gbm),
                    "gbm_median": _round(med, 0),
                    "actual": _round(actual, 0),
                },
            }
            for sid, name, lat, lon, gbm, med, actual in zip(
                mapped["station_id"], geo["name"], geo["lat"], geo["lon"],
                mapped["gbm_pred"],
                mapped["gbm_median"] if "gbm_median" in mapped else [None] * len(mapped),
                mapped["actual"],
            )
        ]
        return {
            "context": build_hour_context(rows.iloc[0]),
            "stats": {
                "stations_on_map": len(features),
                "stations_missing_geo": int(self.meta.get("stations_missing_geo", 0)),
                "predicted_total": _round(mapped["gbm_pred"].sum(), 1),
                "actual_total": _round(mapped["actual"].sum(), 0),
            },
            "features": {"type": "FeatureCollection", "features": features},
        }

    def station_payload(self, station_id: int, hour: pd.Timestamp) -> dict[str, Any]:
        if station_id not in self.stations.index:
            raise StationNotFound(f"station {station_id} has no known location")
        rows = self.hour_rows(hour)
        match = rows[rows["station_id"] == station_id]
        if match.empty:
            raise StationNotFound(f"station {station_id} has no scored row at {hour.isoformat()}")
        row = match.iloc[0]
        geo = self.stations.loc[station_id]

        hist = self.preds[self.preds["station_id"] == station_id]
        start = pd.Timestamp(hour) - pd.Timedelta(hours=SERIES_HOURS - 1)
        window = hist[(hist["hour_ts"] >= start) & (hist["hour_ts"] <= hour)]
        series = [
            {"hour_ts": ts.isoformat(), "actual": _round(a, 0), "gbm_pred": _round(g),
             "weekly_naive": _round(w, 0), "baseline": _round(b)}
            for ts, a, g, w, b in zip(window["hour_ts"], window["actual"], window["gbm_pred"],
                                      window["weekly_naive"], window[self.baseline])
        ]
        acc = self.accuracy.loc[station_id] if station_id in self.accuracy.index else None
        return {
            "station": {
                "station_id": int(station_id),
                "name": str(geo["name"]),
                "lat": float(geo["lat"]),
                "lon": float(geo["lon"]),
                "capacity": None if pd.isna(geo.get("capacity")) else int(geo["capacity"]),
            },
            "context": build_hour_context(row),
            "predictions": {c: _round(row[c]) for c in self.prediction_columns},
            "accuracy": None if acc is None else {
                "hours": int(acc["hours"]),
                "gbm_mae": _round(acc["gbm_mae"]),
                "baseline_mae": _round(acc["baseline_mae"]),
                "baseline": self.baseline,
                "actual_total": _round(acc["actual_total"], 0),
                "predicted_total": _round(acc["predicted_total"], 0),
            },
            "lags": {c: _round(row[c]) for c in LAG_COLUMNS},
            "series": series,
        }

    def day_payload(self, hour: pd.Timestamp) -> dict[str, Any]:
        """The 24 hours of the day that holds `hour`: citywide expected and actual rides."""
        key = pd.Timestamp(hour)
        if key not in self._hour_slices:
            self.hour_rows(key)  # raises HourNotFound with the window in the message
        day = key.normalize()
        totals = self.hour_totals.loc[(self.hour_totals.index >= day) & (self.hour_totals.index < day + pd.Timedelta(days=1))]
        return {
            "day": day.date().isoformat(),
            "hours": [
                {"hour_ts": ts.isoformat(), "predicted_total": _round(p, 1), "actual_total": _round(a, 0)}
                for ts, p, a in zip(totals.index, totals["predicted_total"], totals["actual_total"])
            ],
        }

    def flows_payload(self, hour: pd.Timestamp) -> dict[str, Any]:
        """The hour's drawn connections (busiest first) and how many of its rides they carry."""
        key = pd.Timestamp(hour)
        rows = self.flows[self.flows["hour_ts"] == key] if self.flows is not None else None
        if rows is None or rows.empty:
            return {"hour_ts": key.isoformat(), "flows": [], "shown_trips": 0, "hour_trips": 0}
        rows = rows.sort_values("trips", ascending=False)
        return {
            "hour_ts": key.isoformat(),
            "flows": [
                {"from": [_round(r.from_lon, 5), _round(r.from_lat, 5)], "to": [_round(r.to_lon, 5), _round(r.to_lat, 5)],
                 "trips": int(r.trips)}
                for r in rows.itertuples(index=False)
            ],
            "shown_trips": int(rows["trips"].sum()),
            "hour_trips": int(rows["hour_trips"].iloc[0]),
        }

    def meta_payload(self) -> dict[str, Any]:
        return {
            "hour_min": self.hours.min().isoformat(),
            "hour_max": self.hours.max().isoformat(),
            "hours": len(self.hours),
            "stations_on_map": int(self.preds["station_id"].isin(self.stations.index)
                                   .groupby(self.preds["station_id"]).first().sum()),
            "stations_missing_geo": int(self.meta.get("stations_missing_geo", 0)),
            "pred_scale_max": round(self.pred_scale_max, 2),
            "mae_check": self.meta.get("mae_check", {}),
            "model_version": str(self.meta.get("model_version", "poc_2024")),
            "window_label": self.window_label,
            "weather_note": str(self.meta.get(
                "weather_note", "Weather is what was observed in that hour, not a forecast.")),
            "baseline": self.baseline,
            "attribution": ATTRIBUTION,
        }
