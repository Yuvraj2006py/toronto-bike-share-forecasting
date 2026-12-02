"""Do the availability odds come true? Checked on the poller's own history.

For every station and every hour T with a saved forecast, start from the bikes and docks seen at
T:00 and predict the chance of a bike (and of a free dock) 15, 30 and 60 minutes later; then look
at what the poller actually saw at those minutes.

Three sets of rates go into the same birth-death chain:
  * forecast  — the hourly job's departures and arrivals forecasts (what riders would get);
  * oracle    — that hour's own estimated departures and arrivals (perfect rates: this isolates the
                chain itself, i.e. what rebalancing trucks and burstiness cost);
and two simple references:
  * persistence — "it will look like it does now" (p_bike = 1 if it has a bike now);
  * base rate   — the share of stations with a bike at that horizon overall.

Scores: Brier score (mean squared error of the probability; lower is better), calibration by
bins (stated chance vs how often it happened), and the same on the cases that matter most:
stations that start with 1-3 bikes (or 1-3 free docks).

Run:
    python -m src.live.availability_check            # writes reports/v2026/phase_d/availability/
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from src.live import departures as dep
from src.live.availability import station_outlook

REPORT_DIR = dep.PROJECT_ROOT / "reports" / "v2026" / "phase_d" / "availability"
HORIZONS = (15, 30, 60)
BINS = [0, 0.05, 0.1, 0.2, 0.4, 0.6, 0.8, 0.9, 0.95, 1.0001]


def minute_states(snaps: pd.DataFrame) -> pd.DataFrame:
    s = snaps.copy()
    s["minute"] = s["ts"].dt.tz_convert(dep.LOCAL_TZ).dt.tz_localize(None)
    return s.set_index(["station_id", "minute"])[["bikes", "docks", "renting"]].sort_index()


def build_cases(live_dir: Path) -> pd.DataFrame:
    hist_dir = live_dir / "forecast" / "history"
    files = sorted(hist_dir.glob("date=*/hour=*.parquet"))
    if not files:
        raise SystemExit("no forecast history: run python -m src.live.forecast --backfill first")
    fc = pd.concat([pd.read_parquet(f, columns=["station_id", "hour_ts", "gbm_pred", "arr_pred"])
                    for f in files if "arr_pred" in pd.read_parquet(f).columns], ignore_index=True)
    hourly = pd.read_parquet(live_dir / "derived" / "hourly_flow.parquet")
    first = fc["hour_ts"].min().tz_localize(dep.LOCAL_TZ).tz_convert("UTC") - pd.Timedelta(minutes=5)
    states = minute_states(dep.read_snapshots(live_dir, since_utc=first))
    have = set(states.index)

    j = fc.merge(hourly[["station_id", "hour_ts", "departures", "arrivals"]], on=["station_id", "hour_ts"], how="left")
    rows = []
    for r in j.itertuples(index=False):
        t0 = pd.Timestamp(r.hour_ts)
        key0 = (r.station_id, t0)
        if key0 not in have:
            continue
        s0 = states.loc[key0]
        if not bool(s0["renting"]):
            continue
        for h in HORIZONS:
            key = (r.station_id, t0 + pd.Timedelta(minutes=h))
            if key not in have:
                continue
            s1 = states.loc[key]
            rows.append({
                "station_id": r.station_id, "hour_ts": t0, "h": h,
                "bikes0": int(s0["bikes"]), "docks0": int(s0["docks"]),
                "bikes1": int(s1["bikes"]), "docks1": int(s1["docks"]),
                "dep_fc": r.gbm_pred, "arr_fc": r.arr_pred,
                "dep_or": r.departures, "arr_or": r.arrivals,
            })
    return pd.DataFrame(rows)


def add_predictions(cases: pd.DataFrame) -> pd.DataFrame:
    out = cases.copy()
    for tag in ("fc", "or"):
        pb, pd_ = np.full(len(out), np.nan), np.full(len(out), np.nan)
        memo: dict[tuple, dict] = {}
        for i, r in enumerate(out.itertuples(index=False)):
            d, a = getattr(r, f"dep_{tag}"), getattr(r, f"arr_{tag}")
            if pd.isna(d) or pd.isna(a):
                continue
            key = (r.bikes0, r.docks0, round(float(d), 2), round(float(a), 2))
            o = memo.get(key)
            if o is None:
                o = station_outlook(r.bikes0, r.docks0, float(d), float(a), HORIZONS)
                memo[key] = o
            pb[i], pd_[i] = o[r.h]["p_bike"], o[r.h]["p_dock"]
        out[f"p_bike_{tag}"], out[f"p_dock_{tag}"] = pb, pd_
    out["p_bike_persist"] = (out["bikes0"] > 0).astype(float)
    out["p_dock_persist"] = (out["docks0"] > 0).astype(float)
    out["has_bike"] = (out["bikes1"] > 0).astype(float)
    out["has_dock"] = (out["docks1"] > 0).astype(float)
    return out


def brier(p: pd.Series, y: pd.Series) -> float:
    m = p.notna()
    return float(((p[m] - y[m]) ** 2).mean()) if m.any() else float("nan")


def calibration(p: pd.Series, y: pd.Series) -> list[dict]:
    m = p.notna()
    b = pd.cut(p[m], BINS, right=False)
    g = pd.DataFrame({"p": p[m], "y": y[m], "bin": b}).groupby("bin", observed=True)
    return [{"bin": str(k), "n": len(v), "stated": float(v["p"].mean()), "happened": float(v["y"].mean())}
            for k, v in g]


def score(df: pd.DataFrame) -> dict:
    res: dict = {"cases": len(df), "hours": int(df["hour_ts"].nunique()), "by_horizon": {}}
    for h, d in df.groupby("h"):
        base_b, base_d = d["has_bike"].mean(), d["has_dock"].mean()
        low_b = d[d["bikes0"].between(1, 3)]
        low_d = d[d["docks0"].between(1, 3)]
        entry = {"cases": len(d), "share_with_bike": float(base_b), "share_with_dock": float(base_d)}
        for what, sub, yb in (("bike", d, "has_bike"), ("dock", d, "has_dock"),
                              ("bike_low_start", low_b, "has_bike"), ("dock_low_start", low_d, "has_dock")):
            col = "bike" if what.startswith("bike") else "dock"
            base = base_b if col == "bike" else base_d
            entry[what] = {
                "cases": len(sub),
                "happened": float(sub[yb].mean()) if len(sub) else None,
                "brier_forecast": brier(sub[f"p_{col}_fc"], sub[yb]),
                "brier_oracle": brier(sub[f"p_{col}_or"], sub[yb]),
                "brier_persistence": brier(sub[f"p_{col}_persist"], sub[yb]),
                "brier_base_rate": brier(pd.Series(base, index=sub.index), sub[yb]),
            }
        entry["calibration_bike_forecast"] = calibration(d["p_bike_fc"], d["has_bike"])
        entry["calibration_bike_low_start"] = calibration(low_b["p_bike_fc"], low_b["has_bike"])
        entry["calibration_dock_forecast"] = calibration(d["p_dock_fc"], d["has_dock"])
        res["by_horizon"][int(h)] = entry
    return res


def write_report(res: dict, span: tuple[str, str]) -> None:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    (REPORT_DIR / "availability_check.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
    L = ["# Availability check (poller history)", "",
         f"{res['cases']:,} station-horizon cases over {res['hours']} hours ({span[0]} to {span[1]}).",
         "Brier score: lower is better (0 = perfect, 0.25 = a coin flip on a 50/50 event).", ""]
    for h, e in res["by_horizon"].items():
        L += [f"## {h} minutes ahead", "",
              "| Question | cases | happened | forecast | oracle rates | persistence | base rate |",
              "|---|---|---|---|---|---|---|"]
        for what, label in (("bike", "a bike (all)"), ("bike_low_start", "a bike (starts with 1-3)"),
                            ("dock", "a free dock (all)"), ("dock_low_start", "a dock (starts with 1-3 free)")):
            s = e[what]
            if not s["cases"]:
                continue
            L.append(f"| {label} | {s['cases']:,} | {s['happened']:.1%} | {s['brier_forecast']:.4f} | "
                     f"{s['brier_oracle']:.4f} | {s['brier_persistence']:.4f} | {s['brier_base_rate']:.4f} |")
        L += ["", "Calibration, chance of a bike (stations starting with 1-3 bikes):", "",
              "| stated | happened | cases |", "|---|---|---|"]
        L += [f"| {c['stated']:.0%} | {c['happened']:.0%} | {c['n']:,} |" for c in e["calibration_bike_low_start"]]
        L.append("")
    (REPORT_DIR / "AVAILABILITY_CHECK.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--live-dir", type=Path, default=dep.LIVE_DIR)
    a = ap.parse_args()
    cases = build_cases(a.live_dir)
    df = add_predictions(cases)
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    df.to_parquet(REPORT_DIR / "cases.parquet", index=False)
    span = (str(df["hour_ts"].min()), str(df["hour_ts"].max()))
    res = score(df)
    write_report(res, span)
    # the /ops track record reads the latest check from the live folder
    (a.live_dir / "derived").mkdir(parents=True, exist_ok=True)
    (a.live_dir / "derived" / "availability_check.json").write_text(
        json.dumps({**res, "span": span}, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
