"""Task 3 audit: fit-row flag audit + where GBM wins vs station_how_4w.

Read-only DuckDB. Re-predicts test with SAVED gbm_full_poisson (no refit/tuning).
Writes only into reports/v2026/phase_c/audit_gbm/.
Run from repo root:  python reports/v2026/phase_c/audit_gbm/task3_audit.py
"""

import json
import sys
from pathlib import Path

import duckdb
import joblib
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))

from src.modeling import GBM_FEATURES, TARGET, regression_metrics  # noqa: E402
from src.v2026.paths import V2026_DB_PATH  # noqa: E402

OUT = Path(__file__).resolve().parent
MODEL = ROOT / "models" / "v2026" / "gbm_full_poisson.joblib"
TIERS = ROOT / "reports" / "v2026" / "phase_c" / "volume_tiers_train.csv"

HOW_CTE = """
WITH base AS (
  SELECT start_station_id, hour_ts,
         CASE WHEN in_service THEN departures ELSE NULL END AS d
  FROM features_v2026),
how AS (
  SELECT b.start_station_id, b.hour_ts,
    CASE WHEN ((l1.d IS NOT NULL)::INT+(l2.d IS NOT NULL)::INT+(l3.d IS NOT NULL)::INT+(l4.d IS NOT NULL)::INT) >= 2
         THEN (COALESCE(l1.d,0)+COALESCE(l2.d,0)+COALESCE(l3.d,0)+COALESCE(l4.d,0))::DOUBLE
              / ((l1.d IS NOT NULL)::INT+(l2.d IS NOT NULL)::INT+(l3.d IS NOT NULL)::INT+(l4.d IS NOT NULL)::INT)
    END AS station_how_4w
  FROM base b
  LEFT JOIN base l1 ON l1.start_station_id=b.start_station_id AND l1.hour_ts=b.hour_ts-INTERVAL 168 HOUR
  LEFT JOIN base l2 ON l2.start_station_id=b.start_station_id AND l2.hour_ts=b.hour_ts-INTERVAL 336 HOUR
  LEFT JOIN base l3 ON l3.start_station_id=b.start_station_id AND l3.hour_ts=b.hour_ts-INTERVAL 504 HOUR
  LEFT JOIN base l4 ON l4.start_station_id=b.start_station_id AND l4.hour_ts=b.hour_ts-INTERVAL 672 HOUR)
"""


def part1(con):
    q = HOW_CTE + """
    , j AS (
      SELECT f.*, h.station_how_4w,
        CASE WHEN f.hour_ts < TIMESTAMP '2026-08-01' THEN 'fit(train+val)'
             WHEN f.hour_ts < TIMESTAMP '2026-10-01' THEN 'test' ELSE 'other' END AS part
      FROM features_v2026 f JOIN how h USING (start_station_id, hour_ts))
    SELECT part,
      COUNT(*) n_all,
      SUM(score_ok::INT) n_score_ok,
      SUM((score_ok AND station_how_4w IS NOT NULL)::INT) n_fit_mask,
      SUM((score_ok AND station_how_4w IS NULL)::INT) n_scoreok_dropped_how4w_null,
      SUM(((score_ok AND station_how_4w IS NOT NULL) AND NOT in_service)::INT) fit_in_service_false,
      SUM(((score_ok AND station_how_4w IS NOT NULL) AND NOT dst_ok)::INT) fit_dst_ok_false,
      SUM(((score_ok AND station_how_4w IS NOT NULL) AND NOT weather_ok)::INT) fit_weather_ok_false,
      SUM(((score_ok AND station_how_4w IS NOT NULL) AND NOT score_ok)::INT) fit_score_ok_false,
      SUM(((score_ok AND station_how_4w IS NOT NULL) AND (in_service IS NULL OR dst_ok IS NULL OR weather_ok IS NULL OR score_ok IS NULL))::INT) fit_flag_null,
      SUM(((score_ok AND station_how_4w IS NOT NULL) AND lag_168h IS NULL)::INT) fit_lag168_null,
      SUM(((score_ok AND station_how_4w IS NOT NULL) AND lag_1h IS NULL)::INT) fit_lag1_null,
      SUM(((score_ok AND station_how_4w IS NOT NULL) AND roll_mean_24h IS NULL)::INT) fit_roll24_null,
      SUM(((score_ok AND station_how_4w IS NOT NULL) AND temp_c IS NULL)::INT) fit_temp_null,
      -- sanity: how the rows NOT in fit break down (overlapping reasons)
      SUM((NOT in_service)::INT) all_in_service_false,
      SUM((NOT dst_ok)::INT) all_dst_ok_false,
      SUM((NOT weather_ok)::INT) all_weather_ok_false,
      SUM((lag_168h IS NULL)::INT) all_lag168_null
    FROM j GROUP BY part ORDER BY part
    """
    return con.execute(q).fetchdf()


def load_test(con):
    cols = ", ".join(f"f.{c}" for c in ["start_station_id", "hour_ts", "departures"] + GBM_FEATURES if c)
    q = HOW_CTE + f"""
    SELECT {cols}, h.station_how_4w
    FROM features_v2026 f JOIN how h USING (start_station_id, hour_ts)
    WHERE f.score_ok AND h.station_how_4w IS NOT NULL
      AND f.hour_ts >= TIMESTAMP '2026-08-01' AND f.hour_ts < TIMESTAMP '2026-10-01'
    """
    df = con.execute(q).fetchdf()
    df["hour_ts"] = pd.to_datetime(df["hour_ts"])
    fl = [c for c in GBM_FEATURES + [TARGET, "station_how_4w"] if c not in ("hour_of_day", "day_of_week", "month")]
    for c in fl:
        df[c] = df[c].astype("float32")
    return df


def seg_table(df, key, label):
    rows = []
    for k, g in df.groupby(key, observed=True):
        y = g["y"].to_numpy()
        eg = np.abs(y - g["gbm"].to_numpy())
        eb = np.abs(y - g["base"].to_numpy())
        mg, mb = eg.mean(), eb.mean()
        dg = regression_metrics(y, g["gbm"].to_numpy())["poisson_deviance"]
        db = regression_metrics(y, g["base"].to_numpy())["poisson_deviance"]
        rows.append({
            "dimension": label, "segment": k, "n": len(g), "mean_y": y.mean(),
            "mae_gbm": mg, "mae_base": mb, "mae_diff_gbm_minus_base": mg - mb,
            "mae_improvement_pct": 100 * (mb - mg) / mb if mb > 0 else np.nan,
            "dev_gbm": dg, "dev_base": db,
            "dev_improvement_pct": 100 * (db - dg) / db if db > 0 else np.nan,
            "share_rows_gbm_closer": float((eg < eb).mean()),
            "share_rows_base_closer": float((eg > eb).mean()),
            "share_rows_tie": float((eg == eb).mean()),
            "total_abs_err_saved": float(eb.sum() - eg.sum()),
        })
    return pd.DataFrame(rows)


def verdict(pct):
    if pct >= 10:
        return "GBM wins big"
    if pct >= 3:
        return "GBM wins modestly"
    if pct > -3:
        return "tie"
    return "GBM LOSES"


def main():
    con = duckdb.connect(str(V2026_DB_PATH), read_only=True)
    p1 = part1(con)
    p1.to_csv(OUT / "fit_row_flag_audit.csv", index=False)
    print(p1.T.to_string())
    df = load_test(con)
    con.close()
    print("test rows", len(df))

    model = joblib.load(MODEL)  # saved model, predict only
    gbm = np.asarray(model.predict(df[GBM_FEATURES]), dtype="float64")
    tiers = pd.read_csv(TIERS).set_index("start_station_id")["volume_tier"]
    d = pd.DataFrame({
        "station": df["start_station_id"].to_numpy(),
        "hour": df["hour_of_day"].to_numpy(),
        "dow": df["day_of_week"].to_numpy(),
        "precip": df["precip_mm"].to_numpy(dtype="float64"),
        "y": df[TARGET].to_numpy(dtype="float64"),
        "gbm": gbm,
        "base": df["station_how_4w"].to_numpy(dtype="float64"),
    })
    d["tier"] = d["station"].map(tiers).fillna("new_after_train")
    d["daytype"] = np.where(df["is_weekend"].to_numpy() == 1, "weekend", "weekday")
    d["precip_bucket"] = np.where(d["precip"] > 0, "precip>0", "no_precip")
    d["precip_bucket3"] = pd.cut(d["precip"], [-1, 0, 1, 5, 1e9], labels=["0", "(0,1]", "(1,5]", ">5"])
    d["hour_band"] = pd.cut(d["hour"], [-1, 5, 9, 15, 19, 23],
                            labels=["00-05 night", "06-09 am peak", "10-15 midday", "16-19 pm peak", "20-23 evening"])

    overall = {
        "n": len(d),
        "mae_gbm": float(np.abs(d.y - d.gbm).mean()),
        "mae_base": float(np.abs(d.y - d.base).mean()),
        "reported_mae_gbm_full": 0.946806,
        "reported_mae_station_how_4w": 1.02135,
    }
    overall["match_reported_gbm"] = abs(overall["mae_gbm"] - 0.946806) < 1e-4
    overall["match_reported_base"] = abs(overall["mae_base"] - 1.02135) < 1e-4
    print(overall)
    (OUT / "repredict_sanity.json").write_text(json.dumps(overall, indent=2))

    tabs = [
        seg_table(d, "tier", "volume_tier"),
        seg_table(d, "hour", "hour_of_day"),
        seg_table(d, "hour_band", "hour_band"),
        seg_table(d, "daytype", "weekday_weekend"),
        seg_table(d, "precip_bucket", "precip"),
        seg_table(d, "precip_bucket3", "precip_detail"),
    ]
    cross = d.assign(tier_precip=d["tier"] + " | " + d["precip_bucket"],
                     tier_daytype=d["tier"] + " | " + d["daytype"],
                     tier_band=d["tier"] + " | " + d["hour_band"].astype(str))
    tabs += [seg_table(cross, "tier_precip", "tier x precip"),
             seg_table(cross, "tier_daytype", "tier x daytype"),
             seg_table(cross, "tier_band", "tier x hour_band")]
    all_t = pd.concat(tabs, ignore_index=True)
    all_t["call"] = all_t["mae_improvement_pct"].map(verdict)
    all_t.to_csv(OUT / "gbm_vs_how4w_by_segment.csv", index=False)

    # station-level: how many stations does GBM lose at
    st = d.groupby("station").apply(
        lambda g: pd.Series({"n": len(g), "mean_y": g.y.mean(),
                             "mae_gbm": np.abs(g.y - g.gbm).mean(),
                             "mae_base": np.abs(g.y - g.base).mean()}), include_groups=False)
    st["tier"] = st.index.map(tiers).fillna("new_after_train")
    st["gbm_better"] = st.mae_gbm < st.mae_base
    st.to_csv(OUT / "gbm_vs_how4w_by_station.csv")
    stsum = st.groupby("tier").agg(stations=("n", "size"), pct_gbm_better=("gbm_better", "mean")).reset_index()
    stsum.to_csv(OUT / "station_win_rate_by_tier.csv", index=False)

    pd.set_option("display.width", 250, "display.max_columns", 30)
    show = ["dimension", "segment", "n", "mean_y", "mae_gbm", "mae_base", "mae_improvement_pct",
            "dev_improvement_pct", "share_rows_gbm_closer", "share_rows_base_closer", "call"]
    print(all_t[show].round(4).to_string())
    print(stsum)
    print(st.groupby("tier").gbm_better.mean())


if __name__ == "__main__":
    main()
