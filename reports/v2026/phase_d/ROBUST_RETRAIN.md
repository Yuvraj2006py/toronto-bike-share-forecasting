# Robust retrain: models that cope with missing history (2026-12-01)

Status: **deployed 2026-12-02 00:28 UTC** (backfilled from 2026-11-30 06:00). The VM's own score
right after, last 24 hours: departures predicted 20,188 vs 20,394 estimated (−1.0%), MAE 0.551;
arrivals 19,391 vs 19,948 (−2.8%), MAE 0.540. Before the deploy both read about 30% low. The July
models are kept as `models/v2026/*_jul2026.joblib`.
Code: `src/v2026/robust_retrain.py`, `src/live/compare_models.py`; tests `tests/test_robust_retrain.py`.
Numbers: `reports/v2026/phase_d/robust/*.json`.

## Why

The v2026 models were only trained on rows that had `lag_168h` (score_ok), so they had never seen
it missing. Live, during the first week of polling or after an outage, they read about 30% low.

## What changed

Training rows are masked to look like those live hours, built the way live builds them
(`src/live/forecast.history_features`):

| Share of training rows | What is removed | Live situation it copies |
|---|---|---|
| 20% | `lag_168h` | a gap a week ago, days 2–7 of a warm-up |
| 10% (inside the 20%) | also: the 168 h rolling mean and std set equal to the 24 h ones | one day of polling: live's 168 h window then holds only those 24 hours (checked in a test) |
| 5%, separately | `lag_24h` | an outage yesterday |

Same parameters and tree counts as before (lr 0.05, 63 leaves; 500 trees for departures, 700 for
arrivals), no re-tuning. The gradient-boosting model handles missing values natively.

## Check 1: Aug–Sep 2026 backtest (trained before Aug, as the current models were)

Departures, 1.51M station-hours:

| Test view | MAE current → new | Poisson deviance | Total bias |
|---|---|---|---|
| Full history | 0.947 → 0.948 | 1.134 → 1.135 | +0.3% → +0.4% |
| No `lag_168h` | 0.963 → 0.967 | 1.227 → **1.168** | −14.3% → **−0.4%** |
| One day of history | 0.971 → 0.980 | 1.274 → **1.213** | −14.9% → **−1.2%** |

Arrivals:

| Test view | MAE current → new | Poisson deviance | Total bias |
|---|---|---|---|
| Full history | 0.924 → 0.929 | 1.104 → 1.110 | −0.3% → −0.1% |
| No `lag_168h` | 0.948 → 0.945 | 1.209 → **1.137** | −15.1% → **−0.7%** |
| One day of history | 0.958 → 0.960 | 1.262 → **1.185** | −15.5% → **−1.3%** |

(4-week same-hour average, full history: MAE 1.021 departures, 1.007 arrivals.)

Read honestly:
- **Full history costs a little**: MAE +0.1% (departures) and +0.6% (arrivals), deviance +0.1% / +0.6%.
  Arrivals RMSE rose from 1.97 to 2.15. The largest errors are event hours at one station (7569,
  over 200 arrivals in an hour against a usual 10–30), and RMSE is dominated by a few of those. That's
  the likely cause, not confirmed (the check model wasn't saved).
- **Missing history improves where it matters for the app**: the 15% low reading is gone and
  deviance is 5–6% better. **MAE does not improve**: for skewed counts a forecast that reads low
  scores well on MAE. The availability chain uses the forecast as a rate, so the mean (bias,
  deviance) is the measure that counts there.

## Check 2: live, on the VM's saved forecasts

31 hours (Nov 30 06:00 to Dec 1 13:00), 33,404 station-hours, none with `lag_168h` yet. The new
models are re-scored on exactly the features the job used (`python -m src.live.compare_models --old-suffix _jul2026`);
the re-scorer reproduces the stored predictions of the current models to 4e-16. Against the
**estimated** flow from bike counts (that estimate isn't validated against trip data yet):

| | Departures MAE | Departures bias | Arrivals MAE | Arrivals bias |
|---|---|---|---|---|
| Current (through Jul) | 0.591 | −31.2% | 0.559 | −30.7% |
| New (through Sep, masked) | **0.585** | **−17.9%** | **0.557** | **−17.7%** |
| Nov 30 only (day 1) | 0.691 → 0.685 | −33.3% → −22.8% | 0.664 → 0.664 | −32.4% → −23.1% |
| Dec 1 only | 0.452 → 0.446 | −26.6% → −7.1% | 0.413 → 0.407 | −26.5% → −5.2% |

The new models are better on every live measure. Part of the gain is two more months of training
data (Aug–Sep), not only the masking. Nov 30 is still about 23% low: the VM started polling at
17:00 on Nov 29, so most Nov 30 hours had less than a day of history and no `lag_24h`, a deeper
gap than the masking copies. The remaining low reading could also come from the estimator (it
counts 19% more rides than Nov 2025) rather than the model.

## Files

- `models/v2026/gbm_full_poisson_robust.joblib`, `gbm_arrivals_poisson_robust.joblib`: masked
  fits on all 20.08M shared-mask rows through 2026-09-30 (about 12 and 15 minutes).
- Deployed by copying them over `gbm_full_poisson.joblib` / `gbm_arrivals_poisson.joblib` (old
  ones kept as `*_jul2026.joblib`) and running `live_poller/deploy_forecast.ps1 -Backfill 2026-11-30T06:00`.
  To roll back, copy the `*_jul2026` files back and deploy again.

## Reproduce

```powershell
python -m src.v2026.robust_retrain --target departures --stage eval    # ~15 min
python -m src.v2026.robust_retrain --target arrivals --stage eval
python -m src.v2026.robust_retrain --target departures --stage final   # writes *_robust.joblib
python -m src.v2026.robust_retrain --target arrivals --stage final
python -m src.live.compare_models --old-suffix _jul2026 --out reports/v2026/phase_d/robust/live_compare.json
```
