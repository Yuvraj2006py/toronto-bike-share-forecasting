"""Quiet-station weakness: diagnosis + hybrid tests on saved backtest predictions (no refits).

Needs data/processed/v2026/backtest_preds/hybrid_frame.parquet from build_frame.py.
Writes CSVs next to this file. Run from repo root:
    python -m reports.v2026.phase_c.hybrid.analyze
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import poisson
from sklearn.metrics import mean_poisson_deviance

from src.v2026.paths import V2026_PROCESSED
from src.v2026.phase_c_backtest import FOLDS, daily_block_bootstrap

HERE = Path(__file__).parent
ORDER = [f["fold"] for f in FOLDS]

df = pd.read_parquet(V2026_PROCESSED / "backtest_preds" / "hybrid_frame.parquet")
y = df["y"].to_numpy("f8")
g = df["gbm_full_poisson"].to_numpy("f8")
h = df["station_how_4w"].to_numpy("f8")
quiet = (df["tier"] == "quiet").to_numpy()
gmed = poisson.ppf(0.5, np.clip(g, 1e-9, None))  # median of Poisson(GBM mean)


def dev(yy, pp):
    return float(mean_poisson_deviance(yy, np.clip(pp, 1e-6, None)))


# 1. Where the GBM loses: zero vs non-zero hours, by tier.
rows = []
for tier, idx in df.groupby("tier").indices.items():
    yy, gg, hh = y[idx], g[idx], h[idx]
    z = yy == 0
    rows.append({
        "tier": tier, "n": len(idx), "mean_y": yy.mean(), "share_y_zero": z.mean(),
        "share_how4w_exactly_0": (hh == 0).mean(), "mean_pred_gbm": gg.mean(), "mean_pred_how4w": hh.mean(),
        "mae_gbm": np.abs(yy - gg).mean(), "mae_how4w": np.abs(yy - hh).mean(),
        "mae_gbm_on_y0": np.abs(yy - gg)[z].mean(), "mae_how4w_on_y0": np.abs(yy - hh)[z].mean(),
        "mae_gbm_on_ypos": np.abs(yy - gg)[~z].mean(), "mae_how4w_on_ypos": np.abs(yy - hh)[~z].mean(),
        "deviance_gbm": dev(yy, gg), "deviance_how4w": dev(yy, hh),
    })
pd.DataFrame(rows).to_csv(HERE / "tier_diagnostics.csv", index=False)

# 2. Hybrids / point-forecast variants, MAE by fold (+ CI vs GBM).
cands = {
    "gbm_full_poisson": g,
    "station_how_4w": h,
    "hybrid_quiet_to_how4w": np.where(quiet, h, g),
    "gbm_median_all": gmed,
    "gbm_median_quiet_only": np.where(quiet, gmed, g),
    "predict_zero": np.zeros_like(g),
}
day = df["hour_ts"].dt.floor("D").to_numpy()
fold = df["fold"].to_numpy()
out = []
ae_g = np.abs(y - g)
for name, p in cands.items():
    ae = np.abs(y - p)
    for f in ORDER:
        s = fold == f
        bs = daily_block_bootstrap(day[s], ae[s], ae_g[s], n_boot=1000)
        out.append({"fold": f, "variant": name, "mae": ae[s].mean(),
                    "diff_vs_gbm": bs["diff"], "ci_lo": bs["ci_lo"], "ci_hi": bs["ci_hi"],
                    "poisson_deviance": dev(y[s], p[s]) if name not in ("gbm_median_all", "gbm_median_quiet_only", "predict_zero") else np.nan})
byfold = pd.DataFrame(out)
byfold.to_csv(HERE / "variants_by_fold.csv", index=False)

# 3. Quiet tier by fold: bias of each forecast.
q = []
for f in ORDER:
    s = (fold == f) & quiet
    q.append({"fold": f, "n": int(s.sum()), "mean_y": y[s].mean(), "mean_gbm": g[s].mean(), "mean_how4w": h[s].mean(),
              "how4w_bias_pct": 100 * (h[s].mean() / y[s].mean() - 1), "gbm_bias_pct": 100 * (g[s].mean() / y[s].mean() - 1),
              "mae_gbm": np.abs(y[s] - g[s]).mean(), "mae_how4w": np.abs(y[s] - h[s]).mean(),
              "mae_gbm_median": np.abs(y[s] - gmed[s]).mean(), "mae_predict_zero": y[s].mean(),
              "share_gbm_median_zero": (gmed[s] == 0).mean()})
pd.DataFrame(q).to_csv(HERE / "quiet_tier_by_fold.csv", index=False)

piv = byfold.pivot(index="fold", columns="variant", values="mae").loc[ORDER]
print(piv.round(4).to_string())
print(piv.mean().round(4).to_string())
print(byfold[byfold.variant == "gbm_median_all"][["fold", "diff_vs_gbm", "ci_lo", "ci_hi"]].round(4).to_string(index=False))
print(pd.DataFrame(q).round(4).to_string(index=False))
