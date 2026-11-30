# Phase C stop — GBM test results (before backtest)

## Setup (VERIFIED)

- Split: train through **2026-05-31**; val Jun–Jul 2026; test Aug–Sep 2026
- Tuned on val only (trees via staged_predict; lr; max_leaf_nodes); **no** sklearn early stopping
- Refit on train+val (or largest feasible subsample if OOM); scored test once
- Shared mask: `score_ok ∧ station_how_4w IS NOT NULL`

Test mean_y: **1.62272** (POC Sep-2024: **1.45466**)

## Best params

```json
{
  "gbm_dayahead_poisson": {
    "model": "gbm_dayahead_poisson",
    "learning_rate": 0.05,
    "max_leaf_nodes": 31,
    "best_trees": 475,
    "tune_train_rows": 3000000,
    "fit_seconds": 243.74122643470764,
    "mae": 1.124280905415104,
    "rmse": 2.3790685615476845,
    "poisson_deviance": 1.5391759036486683,
    "mae_over_mean": 0.6930730362427306
  },
  "gbm_full_poisson": {
    "model": "gbm_full_poisson",
    "learning_rate": 0.05,
    "max_leaf_nodes": 63,
    "best_trees": 500,
    "tune_train_rows": 3000000,
    "fit_seconds": 497.73193883895874,
    "mae": 0.9599843457940017,
    "rmse": 2.058297712381161,
    "poisson_deviance": 1.1564912814664121,
    "mae_over_mean": 0.5917909501800935
  }
}
```

## Row counts

```json
{
  "gbm_dayahead_poisson": {
    "tune_train_rows": 3000000,
    "tune_train_cap": 3000000,
    "refit_rows": 18569760,
    "refit_note": "full train+val shared-mask",
    "learning_rate": 0.05,
    "max_leaf_nodes": 31,
    "trees": 475,
    "horizon": "1 day",
    "features": [
      "hour_of_day",
      "day_of_week",
      "month",
      "is_weekend",
      "is_holiday",
      "lag_24h",
      "lag_168h",
      "temp_c",
      "precip_mm",
      "wind_speed_kmh"
    ]
  },
  "gbm_full_poisson": {
    "tune_train_rows": 3000000,
    "tune_train_cap": 3000000,
    "refit_rows": 18569760,
    "refit_note": "full train+val shared-mask",
    "learning_rate": 0.05,
    "max_leaf_nodes": 63,
    "trees": 500,
    "horizon": "1 hour",
    "features": [
      "hour_of_day",
      "day_of_week",
      "month",
      "is_weekend",
      "is_holiday",
      "lag_1h",
      "lag_24h",
      "lag_168h",
      "roll_mean_24h",
      "roll_std_24h",
      "roll_mean_168h",
      "roll_std_168h",
      "temp_c",
      "precip_mm",
      "wind_speed_kmh"
    ]
  }
}
```

## Test metrics (GBM)

| model                |       n |      mae |    rmse |   poisson_deviance |   mean_y |   mae_over_mean |   mean_pred |
|:---------------------|--------:|---------:|--------:|-------------------:|---------:|----------------:|------------:|
| gbm_dayahead_poisson | 1511069 | 1.11005  | 2.34869 |            1.52134 |  1.62272 |        0.684068 |     1.61034 |
| gbm_full_poisson     | 1511069 | 0.946806 | 1.98983 |            1.13375 |  1.62272 |        0.583469 |     1.628   |

## By volume tier (MAE)

| model                |    busy |      mid |    quiet |
|:---------------------|--------:|---------:|---------:|
| gbm_dayahead_poisson | 1.97681 | 0.87081  | 0.428829 |
| gbm_full_poisson     | 1.79799 | 0.747506 | 0.238863 |

## new_after_train only (within-subset ranking — do not compare to overall MAE)

| model                |     n |      mae |    rmse |   poisson_deviance |   mean_y |   mae_over_mean |
|:---------------------|------:|---------:|--------:|-------------------:|---------:|----------------:|
| gbm_full_poisson     | 43192 | 0.631334 | 1.46287 |           0.899794 | 0.883219 |        0.71481  |
| station_how_4w       | 43192 | 0.681822 | 1.74028 |           2.31477  | 0.883219 |        0.771974 |
| weekly_naive         | 43192 | 0.784196 | 2.13488 |           5.75895  | 0.883219 |        0.887884 |
| gbm_dayahead_poisson | 43192 | 0.794545 | 1.71166 |           1.23021  | 0.883219 |        0.899601 |
| poisson_station      | 43192 | 0.847644 | 2.11473 |           1.72759  | 0.883219 |        0.959721 |
| poisson_interact     | 43192 | 0.931193 | 1.93017 |           1.57764  | 0.883219 |        1.05432  |

## POC vs v2026 (incl. MAE/mean)

| model                          |   poc_sep2024_mean_y |   poc_sep2024_mae |   poc_sep2024_mae_over_mean |   poc_sep2024_rmse |   poc_sep2024_poisson_deviance |   v2026_augsep2026_mean_y |   v2026_augsep2026_mae |   v2026_augsep2026_mae_over_mean |   v2026_augsep2026_rmse |   v2026_augsep2026_poisson_deviance |   mae_delta |   mae_over_mean_delta | mae_worse   | mae_over_mean_worse   | note                                                          |
|:-------------------------------|---------------------:|------------------:|----------------------------:|-------------------:|-------------------------------:|--------------------------:|-----------------------:|---------------------------------:|------------------------:|------------------------------------:|------------:|----------------------:|:------------|:----------------------|:--------------------------------------------------------------|
| weekly_naive                   |              1.45466 |             1.08  |                    0.742441 |              2.238 |                          6.477 |                   1.62272 |               1.21083  |                         0.746178 |                 2.87322 |                             6.86909 |   0.130835  |            0.00373625 | True        | True                  | nan                                                           |
| poisson_interact               |              1.45466 |             1.102 |                    0.757565 |              1.988 |                          1.646 |                   1.62272 |               1.24838  |                         0.769313 |                 2.62604 |                             1.90063 |   0.146378  |            0.0117481  | True        | True                  | nan                                                           |
| poisson_station                |              1.45466 |             0.948 |                    0.651698 |              1.836 |                          1.277 |                   1.62272 |               1.04888  |                         0.646371 |                 2.43849 |                             1.42893 |   0.100878  |           -0.00532715 | True        | False                 | nan                                                           |
| station_how_4w_vs_poc_how_mean |              1.45466 |             0.951 |                    0.653761 |            nan     |                        nan     |                   1.62272 |               1.02135  |                         0.62941  |                 2.29893 |                             2.22012 |   0.0703534 |           -0.0243513  | True        | False                 | POC reported station_how_mean not how_4w — ASSUMED comparable |
| gbm_dayahead_poisson           |              1.45466 |             1.003 |                    0.689508 |              1.851 |                          1.384 |                   1.62272 |               1.11005  |                         0.684068 |                 2.34869 |                             1.52134 |   0.107049  |           -0.0054395  | True        | False                 | nan                                                           |
| gbm_full_poisson               |              1.45466 |             0.874 |                    0.600828 |              1.668 |                          1.077 |                   1.62272 |               0.946806 |                         0.583469 |                 1.98983 |                             1.13375 |   0.0728056 |           -0.0173581  | True        | False                 | nan                                                           |

## Not in this stop

- Rolling-origin backtest (winter/spring folds)
