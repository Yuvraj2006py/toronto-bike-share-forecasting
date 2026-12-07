"""Do a station's neighbours help forecast it? (the York thesis idea, tested cheaply)

Adds inputs built from the stations within walking distance, all from the hour before the one
being forecast (the same information `lag_1h` uses, so the live job could compute them too):

- nb{R}_lag_1h   rides that left the neighbours within R metres last hour
- nb{R}_norm_1h  what those neighbours usually do at that hour (sum of their 4-week same-hour mean)
- nb{R}_ratio_1h (lag + 1) / (norm + 1): is the area busier than usual right now?
- nb{R}_n        how many neighbours were in service (density)
- city_lag_1h, city_ratio_1h  the same for the whole city
- own_ratio_1h   the station's own last hour against its usual (a control: is it the neighbours,
                 or just the "busier than usual" signal?)
- arr_lag_1h     bikes that arrived at the station last hour (a second control)

Every variant is fit with the locked Phase C settings on the same rows, so only the inputs differ.

Run:
    python -m src.v2026.neighbours build                 # writes neighbour_features.parquet
    python -m src.v2026.neighbours sweep                 # all variants, one fold, sampled train
    python -m src.v2026.neighbours folds --variants base,nb500
"""

from __future__ import annotations

import argparse
import gc
import json
import time
from pathlib import Path

import numpy as np
import pandas as pd

from src.db import PROJECT_ROOT
from src.modeling import GBM_FEATURES, TARGET, build_gbm
from src.v2026.paths import V2026_DB_PATH, V2026_PROCESSED
from src.live.neighbours import COLUMNS as LIVE_COLUMNS
from src.v2026.phase_c_backtest import FOLDS, LOCKED_PARAMS, daily_block_bootstrap, score

GEO = V2026_PROCESSED / "app" / "stations_geo.parquet"
NB_PATH = V2026_PROCESSED / "neighbour_features.parquet"
OUT = PROJECT_ROOT / "reports" / "v2026" / "phase_e" / "neighbours"
RADII = (500, 1000)

NB_COLS = {R: [f"nb{R}_lag_1h", f"nb{R}_norm_1h", f"nb{R}_ratio_1h", f"nb{R}_n"] for R in RADII}
CITY_COLS = ["city_lag_1h", "city_ratio_1h"]
VARIANTS: dict[str, list[str]] = {
    "base": [],
    "nb500": NB_COLS[500],
    "nb1000": NB_COLS[1000],
    "nb500_1000": NB_COLS[500] + NB_COLS[1000],
    "city": CITY_COLS,
    "own_ratio": ["own_ratio_1h"],
    "arrivals": ["arr_lag_1h"],
    "nb500_city": NB_COLS[500] + CITY_COLS,
    "all": NB_COLS[500] + NB_COLS[1000] + CITY_COLS + ["own_ratio_1h", "arr_lag_1h"],
    # which parts of "all" carry the gain
    "nb_arr": NB_COLS[500] + NB_COLS[1000] + ["arr_lag_1h"],
    "all_no_city": NB_COLS[500] + NB_COLS[1000] + ["own_ratio_1h", "arr_lag_1h"],
    "all_no_own": NB_COLS[500] + NB_COLS[1000] + CITY_COLS + ["arr_lag_1h"],
    "all_no_nb": CITY_COLS + ["own_ratio_1h", "arr_lag_1h"],
    # control: is the gain just the model learning where a station is?
    "geo": ["lat", "lon"],
    "all_no_city_geo": NB_COLS[500] + NB_COLS[1000] + ["own_ratio_1h", "arr_lag_1h", "lat", "lon"],
    # what the live job can compute today: no "usual for this hour" (needs 4 weeks of live history)
    "live_ready": ["arr_lag_1h", *LIVE_COLUMNS],
}


# ------------------------------------------------------------------------ building


def adjacency(radius_m: float) -> tuple[np.ndarray, np.ndarray]:
    """Station ids and a 0/1 matrix: A[i, j] = 1 when j is within `radius_m` of i (not i itself)."""
    from src.live.neighbours import within

    g = pd.read_parquet(GEO).dropna(subset=["lat", "lon"]).sort_values("station_id")
    return g["station_id"].to_numpy(), within(g["lat"].to_numpy(), g["lon"].to_numpy(), radius_m)


def build() -> Path:
    import duckdb

    t0 = time.time()
    con = duckdb.connect(str(V2026_DB_PATH), read_only=True)
    try:
        con.execute("SET enable_progress_bar = false")
        long = con.execute(
            """
            SELECT a.start_station_id AS sid, a.hour_ts,
                   CASE WHEN a.in_service THEN a.departures END::FLOAT AS dep,
                   CASE WHEN a.in_service THEN a.arrivals END::FLOAT AS arr,
                   h.station_how_4w::FLOAT AS how
            FROM hourly_arrivals_v2026 a
            LEFT JOIN station_how_4w h ON h.start_station_id = a.start_station_id AND h.hour_ts = a.hour_ts
            """
        ).fetchdf()
    finally:
        con.close()
    long["hour_ts"] = pd.to_datetime(long["hour_ts"])
    hours = pd.date_range(long["hour_ts"].min(), long["hour_ts"].max(), freq="h")
    sids = np.sort(long["sid"].unique())
    hi = hours.get_indexer(long["hour_ts"])
    si = np.searchsorted(sids, long["sid"].to_numpy())

    def grid(col: str) -> np.ndarray:
        m = np.full((len(hours), len(sids)), np.nan, dtype="float32")
        m[hi, si] = long[col].to_numpy(dtype="float32")
        return m

    dep, arr, how = grid("dep"), grid("arr"), grid("how")
    del long
    gc.collect()
    served = ~np.isnan(dep)
    dep0 = np.nan_to_num(dep)
    # "usual" counts only where the station was in service that hour, so lag and norm cover the same stations
    how0 = np.where(served, np.nan_to_num(how), 0).astype("float32")

    feats: dict[str, np.ndarray] = {}
    for R in RADII:
        geo_ids, adj = adjacency(R)
        # map the geo adjacency onto every station in the data (unknown locations get no neighbours)
        pos = pd.Index(geo_ids).get_indexer(sids)
        known = pos >= 0
        A = np.zeros((len(sids), len(sids)), dtype="float32")
        A[np.ix_(known, known)] = adj[np.ix_(pos[known], pos[known])]
        lag = dep0 @ A.T
        norm = how0 @ A.T
        n = served.astype("float32") @ A.T
        unknown = ~known[None, :]
        for name, val in ((f"nb{R}_lag_1h", lag), (f"nb{R}_norm_1h", norm),
                          (f"nb{R}_ratio_1h", (lag + 1) / (norm + 1)), (f"nb{R}_n", n)):
            v = np.where(unknown, np.nan, val).astype("float32")
            feats[name] = v
        print(f"  radius {R} m: median neighbours {np.median(A.sum(1)[known]):.0f}")
        del A, adj, lag, norm, n
        gc.collect()

    city = dep0.sum(1, keepdims=True)
    city_norm = how0.sum(1, keepdims=True)
    feats["city_lag_1h"] = np.broadcast_to(city, dep.shape).astype("float32")
    feats["city_ratio_1h"] = np.broadcast_to((city + 1) / (city_norm + 1), dep.shape).astype("float32")
    feats["own_ratio_1h"] = np.where(served, (dep0 + 1) / (how0 + 1), np.nan).astype("float32")
    feats["arr_lag_1h"] = arr

    # every input describes hour t-1, so it is stored against the hour it helps forecast (t);
    # written a month at a time so the long table never sits in memory whole
    import pyarrow as pa
    import pyarrow.parquet as pq

    NB_PATH.parent.mkdir(parents=True, exist_ok=True)
    writer, total, step = None, 0, 24 * 31
    for lo in range(0, len(hours) - 1, step):
        hi_ = min(lo + step, len(hours) - 1)
        chunk = pd.DataFrame({
            "start_station_id": np.tile(sids, hi_ - lo).astype("int64"),
            "hour_ts": np.repeat(hours[lo + 1:hi_ + 1], len(sids)),
        })
        for name, v in feats.items():
            chunk[name] = v[lo:hi_].reshape(-1)
        chunk = chunk.dropna(subset=["nb500_lag_1h", "own_ratio_1h", "arr_lag_1h"], how="all")
        table = pa.Table.from_pandas(chunk, preserve_index=False)
        writer = writer or pq.ParquetWriter(NB_PATH, table.schema)
        writer.write_table(table)
        total += len(chunk)
    if writer:
        writer.close()
    print(f"wrote {NB_PATH} ({total:,} rows) in {time.time() - t0:.0f}s")
    return NB_PATH


# ----------------------------------------------------------------------- experiments


GEO_COLS = ["lat", "lon"]
ALL_EXTRA = sorted({c for cols in VARIANTS.values() for c in cols} - set(GEO_COLS))


def load(test_start: str, test_end: str, train_every: int, train_from: str | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Train rows before the fold (a fixed 1-in-`train_every` sample, the same for every variant)
    and every test row, with the Phase C mask (score_ok and a 4-week baseline)."""
    import duckdb

    base = sorted({"start_station_id", "hour_ts", TARGET, *GBM_FEATURES})
    sel = (", ".join(f"f.{c}" for c in base) + ", h.station_how_4w, " + ", ".join(f"n.{c}" for c in ALL_EXTRA)
           + ", g.lat, g.lon")
    frm = f"""
        FROM features_v2026 f
        JOIN station_how_4w h ON h.start_station_id = f.start_station_id AND h.hour_ts = f.hour_ts
        LEFT JOIN read_parquet('{NB_PATH.as_posix()}') n
          ON n.start_station_id = f.start_station_id AND n.hour_ts = f.hour_ts
        LEFT JOIN read_parquet('{GEO.as_posix()}') g ON g.station_id = f.start_station_id
        WHERE f.score_ok AND h.station_how_4w IS NOT NULL"""
    since = f" AND f.hour_ts >= TIMESTAMP '{train_from}'" if train_from else ""
    con = duckdb.connect(str(V2026_DB_PATH), read_only=True)
    try:
        con.execute("SET enable_progress_bar = false")
        train = con.execute(
            f"SELECT {sel} {frm} AND f.hour_ts < TIMESTAMP '{test_start}'{since}"
            f" AND hash(f.start_station_id, f.hour_ts) % {train_every} = 0"
        ).fetchdf()
        test = con.execute(
            f"SELECT {sel} {frm} AND f.hour_ts >= TIMESTAMP '{test_start}' AND f.hour_ts < TIMESTAMP '{test_end}'"
        ).fetchdf()
    finally:
        con.close()
    for df in (train, test):
        df["hour_ts"] = pd.to_datetime(df["hour_ts"])
        for c in df.columns:
            if c not in ("hour_ts", "start_station_id"):
                df[c] = df[c].astype("float32")
    return train, test


def fit_predict(train: pd.DataFrame, test: pd.DataFrame, extra: list[str]) -> np.ndarray:
    g = LOCKED_PARAMS["gbm_full_poisson"]
    feats = [*GBM_FEATURES, *extra]
    model = build_gbm(loss="poisson", max_iter=g["trees"], learning_rate=g["learning_rate"],
                      max_leaf_nodes=g["max_leaf_nodes"])
    model.fit(train[feats], train[TARGET])
    return np.asarray(model.predict(test[feats]), dtype="float64")


def busy_mask(test: pd.DataFrame) -> dict[str, np.ndarray]:
    """Slices where neighbours should matter most."""
    ratio = test["nb500_ratio_1h"].to_numpy()
    y = test[TARGET].to_numpy()
    return {
        "all": np.ones(len(test), dtype=bool),
        "area_busier_than_usual_x1.5": np.nan_to_num(ratio) >= 1.5,
        "area_quieter_than_usual_x0.67": np.nan_to_num(ratio, nan=1) <= 0.67,
        "busy_hours_y>=5": y >= 5,
        "downtown_dense_nb500_n>=10": np.nan_to_num(test["nb500_n"].to_numpy()) >= 10,
    }


def run_fold(spec: dict[str, str], variants: list[str], train_every: int, train_from: str | None, tag: str) -> list[dict]:
    t0 = time.time()
    train, test = load(spec["test_start"], spec["test_end"], train_every, train_from)
    print(f"[{spec['fold']}] train {len(train):,} rows, test {len(test):,} rows ({time.time() - t0:.0f}s)")
    y = test[TARGET].to_numpy(dtype="float64")
    day = test["hour_ts"].dt.floor("D").to_numpy()
    slices = busy_mask(test)
    preds: dict[str, np.ndarray] = {}
    rows: list[dict] = []
    for v in variants:
        t1 = time.time()
        preds[v] = fit_predict(train, test, VARIANTS[v])
        m = score(y, preds[v])
        row = {"fold": spec["fold"], "tag": tag, "variant": v, "train_rows": len(train), "test_rows": len(test),
               "mae": m["mae"], "rmse": m["rmse"], "mean_y": m["mean_y"], "seconds": round(time.time() - t1)}
        for name, sel in slices.items():
            if name != "all" and sel.any():
                row[f"mae[{name}]"] = float(np.abs(y[sel] - preds[v][sel]).mean())
                row[f"rows[{name}]"] = int(sel.sum())
        if v != "base" and "base" in preds:
            bs = daily_block_bootstrap(day, np.abs(y - preds[v]), np.abs(y - preds["base"]))
            row.update({"diff_vs_base": bs["diff"], "ci_lo": bs["ci_lo"], "ci_hi": bs["ci_hi"],
                        "frac_better": bs["frac_boot_a_better"], "pct_vs_base": 100 * bs["diff"] / rows[0]["mae"]})
        rows.append(row)
        print(f"  {v:12s} MAE {m['mae']:.4f}" + (f"  vs base {row['pct_vs_base']:+.2f}% "
              f"[{row['ci_lo']:+.4f}, {row['ci_hi']:+.4f}]" if "pct_vs_base" in row else "") + f"  ({row['seconds']}s)")
        gc.collect()
    del train, test
    gc.collect()
    return rows


def save(rows: list[dict], name: str) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"{name}.csv"
    old = pd.read_csv(path) if path.exists() else pd.DataFrame()
    new = pd.DataFrame(rows)
    if not old.empty:
        keys = set(zip(new["fold"], new["variant"], new["tag"]))
        old = old[[k not in keys for k in zip(old["fold"], old["variant"], old["tag"])]]
    pd.concat([old, new], ignore_index=True).to_csv(path, index=False)
    print(f"saved {path}")


def importance(fold: str, variant: str, train_every: int) -> None:
    """Permutation importance on a test slice: which of the new inputs the model leans on."""
    from sklearn.inspection import permutation_importance

    spec = next(f for f in FOLDS if f["fold"] == fold)
    train, test = load(spec["test_start"], spec["test_end"], train_every)
    feats = [*GBM_FEATURES, *VARIANTS[variant]]
    g = LOCKED_PARAMS["gbm_full_poisson"]
    model = build_gbm(loss="poisson", max_iter=g["trees"], learning_rate=g["learning_rate"],
                      max_leaf_nodes=g["max_leaf_nodes"]).fit(train[feats], train[TARGET])
    sample = test.sample(n=min(300_000, len(test)), random_state=0)
    r = permutation_importance(model, sample[feats], sample[TARGET], scoring="neg_mean_absolute_error",
                               n_repeats=3, random_state=0, n_jobs=1)
    out = pd.DataFrame({"feature": feats, "mae_increase": r.importances_mean, "std": r.importances_std})
    out = out.sort_values("mae_increase", ascending=False)
    OUT.mkdir(parents=True, exist_ok=True)
    out.to_csv(OUT / f"importance_{fold}_{variant}.csv", index=False)
    print(out.to_string(index=False))


# ----------------------------------------------------------------------- production


MODELS_DIR = PROJECT_ROOT / "models" / "v2026"
SHIPPED = ["arr_lag_1h", *LIVE_COLUMNS]  # the live-ready variant: no 4-week "usual" ratios


def retrain(stage: str, every: int) -> None:
    """The live departures model with the neighbour inputs, trained the way the current one was
    (src/v2026/robust_retrain.py: some history hidden so it copes with a short live history).

    eval:  fit on rows before Aug 2026, with and without the new inputs (same rows, same masking),
           and score Aug-Sep 2026 with full history and as live sees it in its first days.
    final: fit on every row through Sep 2026; saves models/v2026/gbm_full_poisson_neighbours.joblib.
    """
    import joblib

    from src.v2026.robust_retrain import MASK, SEED, mask_history, warmup_view

    g = LOCKED_PARAMS["gbm_full_poisson"]
    new_feats = [*GBM_FEATURES, *SHIPPED]
    t0 = time.time()
    if stage == "final":
        train, _ = load("2026-10-01", "2026-10-02", every)
    else:
        train, test = load("2026-08-01", "2026-10-01", every)
    counts = mask_history(train, np.random.default_rng(SEED), **MASK)
    print(f"train {len(train):,} rows (1 in {every}), masked {counts} ({time.time() - t0:.0f}s)")

    def fit(feats: list[str]):
        t = time.time()
        m = build_gbm(loss="poisson", max_iter=g["trees"], learning_rate=g["learning_rate"],
                      max_leaf_nodes=g["max_leaf_nodes"]).fit(train[feats], train[TARGET])
        print(f"  fit {len(feats)} inputs in {time.time() - t:.0f}s")
        return m

    OUT.mkdir(parents=True, exist_ok=True)
    if stage == "final":
        model = fit(new_feats)
        path = MODELS_DIR / "gbm_full_poisson_neighbours.joblib"
        joblib.dump(model, path)
        meta = {"rows": len(train), "every": every, "masked": counts, "features": new_feats,
                "through": "2026-09-30", "params": g, "model": path.relative_to(PROJECT_ROOT).as_posix(),
                "seconds": round(time.time() - t0)}
        (OUT / "final.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
        print(json.dumps(meta, indent=2))
        return

    models = {"current_inputs": fit(list(GBM_FEATURES)), "with_neighbours": fit(new_feats)}
    del train
    gc.collect()
    y = test[TARGET].to_numpy("float64")
    day = test["hour_ts"].dt.floor("D").to_numpy()
    views = {"full_history": test, "no_lag_168h": warmup_view(test, one_day=False),
             "one_day_of_history": warmup_view(test, one_day=True)}
    results: dict = {}
    for name, view in views.items():
        pred = {k: np.clip(m.predict(view[list(m.feature_names_in_)]), 0, None) for k, m in models.items()}
        r = {k: {"mae": float(np.abs(y - p).mean()), "total_bias_pct": float((p.sum() - y.sum()) / y.sum() * 100)}
             for k, p in pred.items()}
        bs = daily_block_bootstrap(day, np.abs(y - pred["with_neighbours"]), np.abs(y - pred["current_inputs"]))
        r["pct_change"] = 100 * bs["diff"] / r["current_inputs"]["mae"]
        r["ci"] = [bs["ci_lo"], bs["ci_hi"]]
        results[name] = r
        print(f"  {name}: {r['current_inputs']['mae']:.4f} -> {r['with_neighbours']['mae']:.4f} "
              f"({r['pct_change']:+.2f}%), totals {r['current_inputs']['total_bias_pct']:+.1f}% / "
              f"{r['with_neighbours']['total_bias_pct']:+.1f}%")
    meta = {"every": every, "test": ["2026-08-01", "2026-10-01"], "test_rows": len(test), "masked": counts,
            "features": new_feats, "results": results, "seconds": round(time.time() - t0)}
    (OUT / "retrain_eval.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["build", "sweep", "folds", "importance", "eval", "final"])
    ap.add_argument("--variants", default=",".join(VARIANTS))
    ap.add_argument("--folds", default="2026_augsep")
    ap.add_argument("--train-every", type=int, default=5, help="fit on 1 in N train rows (memory)")
    ap.add_argument("--train-from", default=None)
    ap.add_argument("--tag", default="sample5")
    ap.add_argument("--name", default="sweep")
    a = ap.parse_args(argv)
    if a.cmd == "build":
        build()
        return
    if a.cmd in ("eval", "final"):
        retrain(a.cmd, a.train_every)
        return
    variants = a.variants.split(",")
    if a.cmd == "importance":
        importance(a.folds, variants[0], a.train_every)
        return
    if "base" not in variants:
        variants = ["base", *variants]
    for name in a.folds.split(","):
        spec = next(f for f in FOLDS if f["fold"] == name)
        save(run_fold(spec, variants, a.train_every, a.train_from, a.tag), a.name)


if __name__ == "__main__":
    main()
