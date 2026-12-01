"""Estimate hourly departures per station from the GBFS station_status snapshots.

The poller saves every station's bike and dock counts about once a minute. Trips themselves
are only published by the City months later, so the live forecast has to infer departures:

    departures in a minute = max(0, min(bikes lost, docks freed)), capped at MINUTE_CAP
    arrivals in a minute   = max(0, min(bikes gained, docks filled)), capped the same way

* Requiring a freed dock for every lost bike ignores a bike that breaks (it leaves the
  available count but keeps its dock).
* The cap ignores most of a rebalancing truck emptying a station (many bikes in one minute).
* A truck also loads steadily, 1-2 bikes a minute for a quarter of an hour with no bike coming
  back. A run of at least TRUCK_RUN_MIN consecutive minutes, each losing bikes, that removes at
  least TRUCK_RUN_BIKES in total is treated as rebalancing and not counted. Riders at even the
  busiest stations rarely empty a dock every single minute for that long without one returning.
* An arrival and a departure in the same minute cancel out, so this undercounts a little at
  the busiest stations.

An hour counts only when most of its minute pairs were seen (MIN_COVERAGE); its total is
scaled up for the few missing minutes. Hours where the station was not renting are flagged
`in_service = False` and, as in the trip pipeline, left out of the history features.

Times: `hour_ts` is Toronto local time without a zone, the same as the trip pipeline.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

# No project imports here: this module also runs on the poller VM with a small venv.
PROJECT_ROOT = Path(__file__).resolve().parents[2]
LIVE_DIR = PROJECT_ROOT / "data" / "live"
LOCAL_TZ = "America/Toronto"
MINUTE_CAP = 3  # departures counted per station per minute (above this is a truck, not riders)
MAX_PAIR_GAP_MIN = 3  # two snapshots further apart than this are not compared
MIN_COVERAGE = 0.75  # share of an hour's 60 minute pairs that must be seen
TRUCK_RUN_MIN = 6  # consecutive losing minutes ...
TRUCK_RUN_BIKES = 8  # ... removing at least this many bikes = a rebalancing truck

RAW_BATCH = 120  # minute files read at once (compacted.parquet is a single file)
RAW_COLS = ["poll_ts_utc", "station_id", "num_vehicles_available", "num_docks_available",
            "is_renting", "is_installed"]


def _normalize(df: pd.DataFrame, *, clean: bool) -> pd.DataFrame:
    """Common columns; station ids as int32 (text ids are dropped), which keeps a day near 35 MB."""
    if clean:
        ts = pd.to_datetime(df["poll_minute_utc"], utc=True)
        bikes, docks = df["num_bikes"], df["num_docks"]
    else:
        ts = pd.to_datetime(df["poll_ts_utc"], utc=True, format="ISO8601").dt.floor("min")
        bikes, docks = df["num_vehicles_available"], df["num_docks_available"]
    sid = df["station_id"].astype(str).str.strip()
    keep = sid.str.fullmatch(r"\d+").to_numpy()
    out = pd.DataFrame({
        "ts": ts.to_numpy()[keep],
        "station_id": sid[keep].astype("int32").to_numpy(),
        "bikes": bikes.astype("float32").to_numpy()[keep],
        "docks": docks.astype("float32").to_numpy()[keep],
        "renting": (df["is_renting"].fillna(False).astype(bool)
                    & df["is_installed"].fillna(False).astype(bool)).to_numpy()[keep],
    })
    out["ts"] = pd.to_datetime(out["ts"], utc=True)
    return out


def read_snapshots(live_dir: Path = LIVE_DIR, since_utc: pd.Timestamp | None = None) -> pd.DataFrame:
    """All snapshots as one frame (ts, station_id, bikes, docks, renting), one row per station-minute.

    Uses each day's clean table when the nightly job has built it, else the raw files
    (compacted.parquet, or the minute files for a day still in progress).
    """
    frames: list[pd.DataFrame] = []
    days = sorted(p.name[5:] for p in (live_dir / "station_status").glob("date=*"))
    for day in days:
        if since_utc is not None and day < (since_utc - pd.Timedelta(days=1)).strftime("%Y-%m-%d"):
            continue
        clean = live_dir / "clean" / "station_status" / f"date={day}" / "clean.parquet"
        raw_dir = live_dir / "station_status" / f"date={day}"
        if clean.exists():
            cols = ["poll_minute_utc", "station_id", "num_bikes", "num_docks", "is_renting", "is_installed"]
            frames.append(_normalize(pd.read_parquet(clean, columns=cols), clean=True))
            continue
        compacted = raw_dir / "compacted.parquet"
        files = [compacted] if compacted.exists() else sorted(raw_dir.glob("poll_*.parquet"))
        if compacted.exists():
            # minute files written after compaction (a day compacted early) are added too
            files += sorted(raw_dir.glob("poll_*.parquet"))
        if not files:
            continue
        # normalize in batches: the raw text columns cost ~10x the normalized frame
        for i in range(0, len(files), RAW_BATCH):
            raw = pd.concat([pd.read_parquet(f, columns=RAW_COLS) for f in files[i:i + RAW_BATCH]],
                            ignore_index=True)
            frames.append(_normalize(raw, clean=False))
            del raw
    if not frames:
        return pd.DataFrame(columns=["ts", "station_id", "bikes", "docks", "renting"])
    snaps = pd.concat(frames, ignore_index=True)
    if since_utc is not None:
        snaps = snaps[snaps["ts"] >= since_utc]
    snaps = snaps.drop_duplicates(["station_id", "ts"], keep="last")
    return snaps.sort_values(["station_id", "ts"], ignore_index=True)


def minute_departures(snaps: pd.DataFrame) -> pd.DataFrame:
    """One row per consecutive snapshot pair: (station_id, ts, gap_min, departures, renting)."""
    s = snaps.sort_values(["station_id", "ts"])
    same = s["station_id"].eq(s["station_id"].shift())
    gap = (s["ts"] - s["ts"].shift()).dt.total_seconds() / 60.0
    d_bikes = s["bikes"] - s["bikes"].shift()
    d_docks = s["docks"] - s["docks"].shift()
    dep = np.minimum((-d_bikes).clip(lower=0), d_docks.clip(lower=0)).clip(upper=MINUTE_CAP)
    # arrivals mirror departures: a bike appears and a dock fills (a repaired bike coming back
    # into service frees no dock, so it is not counted)
    arr = np.minimum(d_bikes.clip(lower=0), (-d_docks).clip(lower=0)).clip(upper=MINUTE_CAP)
    ok = same & gap.gt(0) & gap.le(MAX_PAIR_GAP_MIN)
    out = pd.DataFrame({
        "station_id": s["station_id"],
        "ts": s["ts"],
        "gap_min": gap,
        "departures": dep,
        "arrivals": arr,
        "renting": s["renting"] & s["renting"].shift(fill_value=False),
    })[ok.to_numpy()].reset_index(drop=True)
    out["truck"] = _truck_runs(out, "departures")
    out.loc[out["truck"], "departures"] = 0.0
    # a truck unloading looks like a long run of arrivals; same rule
    out["truck_in"] = _truck_runs(out, "arrivals")
    out.loc[out["truck_in"], "arrivals"] = 0.0
    return out


def _truck_runs(m: pd.DataFrame, col: str = "departures") -> pd.Series:
    """True for minutes inside a long unbroken one-way run at one station (a rebalancing truck)."""
    losing = m[col].gt(0).to_numpy()
    station = m["station_id"].to_numpy()
    contiguous = np.r_[False, (station[1:] == station[:-1]) & (m["gap_min"].to_numpy()[1:] <= 1.5)]
    # a new run starts wherever the previous minute was not a losing minute of the same station
    starts = losing & ~(np.r_[False, losing[:-1]] & contiguous)
    run_id = np.where(losing, np.cumsum(starts), 0)
    runs = pd.DataFrame({"run": run_id, "dep": m[col].to_numpy()})[losing]
    g = runs.groupby("run")["dep"].agg(["size", "sum"])
    trucks = g.index[(g["size"] >= TRUCK_RUN_MIN) & (g["sum"] >= TRUCK_RUN_BIKES)]
    return pd.Series(np.isin(run_id, trucks) & losing, index=m.index)


def local_hour(utc_hours: pd.Series | pd.Timestamp):
    """UTC hour(s) -> Toronto wall-clock hour without a zone (the trip pipeline's hour_ts)."""
    if isinstance(utc_hours, pd.Timestamp):
        return utc_hours.tz_convert(LOCAL_TZ).tz_localize(None)
    return utc_hours.dt.tz_convert(LOCAL_TZ).dt.tz_localize(None)


def hourly_flow(snaps: pd.DataFrame) -> pd.DataFrame:
    """Hourly estimate per station: station_id (int), hour_ts (local, naive), departures,
    arrivals, minutes_seen, in_service, complete.

    `departures` / `arrivals` are NaN where the hour was not covered well enough or the station
    was out of service.
    """
    if snaps.empty:
        return pd.DataFrame(columns=["station_id", "hour_ts", "departures", "arrivals", "minutes_seen",
                                     "in_service", "complete"])
    m = minute_departures(snaps)
    # floor in UTC, then label in Toronto time: Toronto's offsets are whole hours, and flooring an
    # aware local time raises on the repeated hour when clocks fall back
    utc_hour = m["ts"].dt.floor("h")
    m = m.assign(hour_ts=local_hour(utc_hour),
                 utc_hour=utc_hour,
                 seen=np.minimum(m["gap_min"], 1.0))
    g = m.groupby(["station_id", "hour_ts"], sort=False)
    h = g.agg(departures=("departures", "sum"), arrivals=("arrivals", "sum"),
              minutes_seen=("seen", "sum"), renting_share=("renting", "mean"),
              utc_hours=("utc_hour", "nunique")).reset_index()
    h["station_id"] = h["station_id"].astype(int)
    h["in_service"] = h["renting_share"] >= 0.5
    # When clocks fall back, 1 AM happens twice: two real hours share one local label. Like the
    # trip pipeline's dst_ok, that hour is left out instead of being counted as one.
    h["complete"] = (h["minutes_seen"] >= MIN_COVERAGE * 60) & (h["utc_hours"] == 1)
    usable = h["in_service"] & h["complete"]
    scale = 60.0 / h["minutes_seen"].clip(lower=1)
    h["departures"] = np.where(usable, h["departures"] * scale, np.nan)
    h["arrivals"] = np.where(usable, h["arrivals"] * scale, np.nan)
    return h.drop(columns=["renting_share", "utc_hours"]).sort_values(["station_id", "hour_ts"], ignore_index=True)


def latest_status(snaps: pd.DataFrame) -> pd.DataFrame:
    """The newest snapshot per station (bikes and docks right now)."""
    last = snaps.sort_values("ts").groupby("station_id", sort=False).tail(1)
    return last.reset_index(drop=True)
