# Phase C stop — baselines + Poisson (before GBM)

## Setup (VERIFIED)

- Split: train through **2026-05-31**; val Jun–Jul 2026; test Aug–Sep 2026
- Tuned Poisson `alpha` on val only; refit on train+val; scored test once
- Shared mask: `score_ok ∧ station_how_4w IS NOT NULL`
- Outage threshold: **336h (14 days)** after winter/quiet audit

Mask kept **20,080,829** / 22,219,177 rows.

## Test metrics overall (Aug–Sep 2026)

| model            |       n |     mae |    rmse |   poisson_deviance |   mean_y |   mean_pred |
|:-----------------|--------:|--------:|--------:|-------------------:|---------:|------------:|
| weekly_naive     | 1511069 | 1.21083 | 2.87322 |            6.86909 |  1.62272 |     1.64554 |
| station_how_4w   | 1511069 | 1.02135 | 2.29893 |            2.22012 |  1.62272 |     1.64313 |
| poisson_interact | 1511069 | 1.24838 | 2.62604 |            1.90063 |  1.62272 |     1.60708 |
| poisson_station  | 1511069 | 1.04888 | 2.43849 |            1.42893 |  1.62272 |     1.44999 |

## By volume tier (MAE)

| model            |    busy |      mid |    quiet |
|:-----------------|--------:|---------:|---------:|
| poisson_interact | 2.14675 | 0.939305 | 0.609104 |
| poisson_station  | 2.02151 | 0.770474 | 0.280917 |
| station_how_4w   | 1.96641 | 0.789597 | 0.245922 |
| weekly_naive     | 2.37927 | 0.910592 | 0.267972 |

## Seen in train vs new after train

|       n |      mae |    rmse |   poisson_deviance |   mean_y |   mean_pred |   pred_floor |   frac_pred_at_or_below_floor |   n_pred_at_or_below_floor | model            | seen_group      |
|--------:|---------:|--------:|-------------------:|---------:|------------:|-------------:|------------------------------:|---------------------------:|:-----------------|:----------------|
|   43192 | 0.784196 | 2.13488 |            5.75895 | 0.883219 |    0.878334 |        1e-06 |                      0.718073 |                      31015 | weekly_naive     | new_after_train |
| 1467877 | 1.22339  | 2.89209 |            6.90176 | 1.64448  |    1.66812  |        1e-06 |                      0.577483 |                     847674 | weekly_naive     | seen_in_train   |
|   43192 | 0.681822 | 1.74028 |            2.31477 | 0.883219 |    0.861716 |        1e-06 |                      0.525236 |                      22686 | station_how_4w   | new_after_train |
| 1467877 | 1.03134  | 2.31333 |            2.21734 | 1.64448  |    1.66612  |        1e-06 |                      0.364548 |                     535111 | station_how_4w   | seen_in_train   |
|   43192 | 0.931193 | 1.93017 |            1.57764 | 0.883219 |    1.07832  |        1e-06 |                      0        |                          0 | poisson_interact | new_after_train |
| 1467877 | 1.25771  | 2.64374 |            1.91013 | 1.64448  |    1.62264  |        1e-06 |                      0        |                          0 | poisson_interact | seen_in_train   |
|   43192 | 0.847644 | 2.11473 |            1.72759 | 0.883219 |    0.653079 |        1e-06 |                      0        |                          0 | poisson_station  | new_after_train |
| 1467877 | 1.0548   | 2.44737 |            1.42015 | 1.64448  |    1.47344  |        1e-06 |                      0        |                          0 | poisson_station  | seen_in_train   |

Test rows: seen_in_train=1,467,877, new_after_train=43,192

### How models handle unseen stations

- **weekly_naive**: Uses lag_168h only — works for unseen stations if they have 168h history on the shared mask.
- **station_how_4w**: Needs ≥2 of 4 prior same-HOW weeks; no station ID parameters.
- **poisson_interact**: No station one-hot; unseen stations use shared calendar/weather/lag coefficients only.
- **poisson_station**: OneHotEncoder(handle_unknown='ignore') — unseen station IDs get zero station dummies.

## vs old Sep-2024 POC

| model                          |   poc_sep2024_mae |   poc_sep2024_rmse |   poc_sep2024_poisson_deviance |   v2026_augsep2026_mae |   v2026_augsep2026_rmse |   v2026_augsep2026_poisson_deviance |   mae_delta | mae_worse   | note                                                          |
|:-------------------------------|------------------:|-------------------:|-------------------------------:|-----------------------:|------------------------:|------------------------------------:|------------:|:------------|:--------------------------------------------------------------|
| weekly_naive                   |             1.08  |              2.238 |                          6.477 |                1.21083 |                 2.87322 |                             6.86909 |   0.130835  | True        | nan                                                           |
| poisson_interact               |             1.102 |              1.988 |                          1.646 |                1.24838 |                 2.62604 |                             1.90063 |   0.146378  | True        | nan                                                           |
| poisson_station                |             0.948 |              1.836 |                          1.277 |                1.04888 |                 2.43849 |                             1.42893 |   0.100878  | True        | nan                                                           |
| station_how_4w_vs_poc_how_mean |             0.951 |            nan     |                        nan     |                1.02135 |               nan       |                           nan       |   0.0703534 | True        | POC reported station_how_mean not how_4w — ASSUMED comparable |

`mae_worse=true` means Aug–Sep 2026 MAE is **higher** than POC Sep-2024. Windows/weather/masks differ — not a pure bake-off.

## Not in this stop

- GBM models
- Rolling-origin backtest
