# Training on short-notice weather forecasts (2026-12-08)

**It helps rain hours a little and costs nothing on dry ones. It does not fix them.**
Shipped 2026-12-08. Script: `src/v2026/rain_experiment.py`; raw numbers: `by_day.csv`.

Why: the model learned from day-before forecasts but the live job reads a fresh one
(`../../phase_c/weather_source/FINDINGS.md`, "Rain hours only").

| Forecast (hours with 0.3 mm or more) | caught of rain hours | rain calls that came true |
|---|---:|---:|
| day-before | 42% | 49% |
| short-notice | 43% | 70% |

## Eight backtest folds (Jan 2025 to Sep 2026, real trips, neighbour inputs)

"Today" = trained on day-before, fed short-notice, which is what the live site does.
Rain and dry are 7 AM to 10 PM, by the rain that actually fell.

| Hours | MAE today | MAE new training | change (95% range) | total too high, today to new |
|---|---:|---:|---|---|
| Rain | 0.673 | 0.651 | -3.2% (-4.0 to -2.3), 8 of 8 folds | 20% to 15% |
| Dry | 0.874 | 0.872 | -0.2% (-0.3 to -0.1), 6 of 8 folds | 0% to -1% |
| All | 0.648 | 0.646 | -0.35% (-0.48 to -0.25), 7 of 8 folds | 1% to 0% |

## Live hours (Nov 22 to Dec 8, 2026; the live model against the candidate)

| Hours | MAE | change | total too high |
|---|---|---:|---|
| Rain (18 h) | 0.319 to 0.302 | -5.3% | 44% to 31% |
| Dry (211 h) | 0.529 to 0.524 | -0.9% | 9% to 7% |
| All | 0.512 to 0.506 | -1.1% | 10% to 7% |

## Limits

- Open-Meteo's historical forecast is a little fresher than what the live job reads at run time,
  so the backtest gain is the upper end.
- 18 live rain hours is a small sample.
- Rain is still 15% (backtest) to 31% (live) too high: more than half of rain hours are not forecast at all.

## Shipped

The live departures model (`models/v2026/gbm_full_poisson.joblib`) is now the candidate from `final`:
the neighbour model's recipe on short-notice weather, 1 in 4 rows through Sep 2026. The previous one
is kept as `gbm_full_poisson_daywx.joblib`; to go back, copy it over the live file and run
`live_poller/deploy_forecast.ps1`.

Check later: total too high on rainy days in the live track record, against the 44% above.
