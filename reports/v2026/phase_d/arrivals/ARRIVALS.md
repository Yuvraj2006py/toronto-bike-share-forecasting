# Arrivals model (Phase D)

Target: trips ending at each station-hour. Test Aug–Sep 2026, 1,511,069 station-hours (shared mask), mean 1.622 arrivals per station-hour.

Feature set chosen on val: **A_arrival_history** (700 trees).

| Model | MAE | RMSE | Poisson deviance |
|---|---|---|---|
| GBM (Poisson) | 0.924 | 1.969 | 1.104 |
| 4-week same-hour average | 1.007 | 2.332 | 2.224 |
| Same hour last week | 1.193 | 2.911 | 6.786 |

GBM vs 4-week average: **-8.3% MAE** (95% CI of the per-row MAE difference, days resampled: -0.1100 to -0.0604).
Total arrivals: actual 2,451,116, GBM 2,444,521 (-0.3%).

Val (Jun–Jul 2026, 3M-row tuning sample):

| Feature set | val MAE | trees |
|---|---|---|
| A_arrival_history | 0.9413 | 700 |
| B_plus_departures | 0.9472 | 700 |

By station volume (test-window quartiles):

| Tier | mean arrivals | GBM MAE | 4-week avg MAE |
|---|---|---|---|
| quiet | 0.07 | 0.130 | 0.122 |
| low | 0.43 | 0.490 | 0.503 |
| mid | 1.56 | 1.066 | 1.142 |
| busy | 4.43 | 2.009 | 2.261 |

Refit: full train+val (18,569,760 rows). Model: `models/v2026/gbm_arrivals_poisson.joblib`.

## Notes

- **Same footing as departures.** Same station-hour spine, outage / DST / weather flags, mask
  (`score_ok` ∧ 4-week baseline) and split, so the test rows are identical (1,511,069). On those
  rows the departures GBM has MAE 0.947 vs 1.021 for its 4-week baseline (−7.3%); arrivals are
  about as predictable (0.924 vs 1.007, −8.3%).
- **Departures context did not help.** Adding the station's and the city's departures last hour
  (set B) was slightly worse on val (0.9472 vs 0.9413), so the model uses arrival history only.
  The live job still computes those inputs in case a later model uses them.
- **Tree count hit the 700 cap** on val (still improving slowly), so a longer run may gain a
  little. Not tuned further: the gain per 25 trees was already under 0.0005 MAE.
- **Quiet stations:** the 4-week average is slightly better (0.122 vs 0.130), the same MAE
  artefact as for departures (mostly zero hours); totals are what matter there.
- **Live:** arrivals are estimated from the poller as bikes appearing with a dock filled (truck
  unloading runs filtered). On Nov 30 the feed gave 18,074 arrivals against 18,714 departures:
  every ride ends somewhere, so the near-match (−3.4%) is an independent check on the estimator.
  The VM job forecasts arrivals every hour alongside departures (`arr_pred` in `forecast/latest.parquet`).

Run: `python -m src.v2026.arrivals` (about 25 minutes; needs the v2026 DuckDB). Results:
`arrivals_results.json`, val curves `val_curves.csv`, test predictions
`data/processed/v2026/arrivals_test_preds.parquet`.
