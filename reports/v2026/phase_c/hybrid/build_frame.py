"""Join saved backtest predictions with per-fold station stats computed from each fold's TRAIN rows only.

Read-only: DuckDB opened read_only=True; nothing is refit.
Writes data/processed/v2026/backtest_preds/hybrid_frame.parquet (gitignored).

Run: python reports/v2026/phase_c/hybrid/build_frame.py
"""

from __future__ import annotations

import duckdb
import numpy as np
import pandas as pd

from src.v2026.paths import V2026_DB_PATH, V2026_PROCESSED
from src.v2026.phase_c_backtest import FOLDS

PRED_DIR = V2026_PROCESSED / "backtest_preds"
OUT = PRED_DIR / "hybrid_frame.parquet"

con = duckdb.connect(str(V2026_DB_PATH), read_only=True)
con.execute("SET enable_progress_bar = false")
frames = []
for f in FOLDS:
    ts = f["test_start"]
    # Same universe as the backtest fit rows: shared mask, hour_ts < test_start.
    st = con.execute(
        f"""
        SELECT f.start_station_id,
               SUM(f.departures)                                  AS train_total,
               COUNT(*)                                           AS train_hours,
               AVG(f.departures)                                  AS train_rate,
               AVG(CASE WHEN f.hour_ts >= TIMESTAMP '{ts}' - INTERVAL 56 DAY
                        THEN f.departures END)                    AS rate_last8w,
               AVG((f.departures = 0)::INT)                       AS train_zero_frac
        FROM features_v2026 f
        JOIN station_how_4w h USING (start_station_id, hour_ts)
        WHERE f.score_ok AND h.station_how_4w IS NOT NULL AND f.hour_ts < TIMESTAMP '{ts}'
        GROUP BY 1
        """
    ).fetchdf()
    # Tiers exactly as fair_eval.assign_volume_tiers: train TOTAL, 1/3 quantiles.
    q_lo, q_hi = st["train_total"].quantile([1 / 3, 2 / 3])
    st["tier"] = np.where(st["train_total"] <= q_lo, "quiet",
                          np.where(st["train_total"] > q_hi, "busy", "mid"))
    p = pd.read_parquet(PRED_DIR / f"fold_{f['fold']}.parquet")
    p = p.merge(st, on="start_station_id", how="left")
    p["tier"] = p["tier"].fillna("new_after_train")
    p["fold"] = f["fold"]
    p["season"] = f["season"]
    frames.append(p)
    print(f["fold"], len(p), p["tier"].value_counts().to_dict())
con.close()

df = pd.concat(frames, ignore_index=True)
df.to_parquet(OUT, index=False)
print("wrote", OUT, len(df))
