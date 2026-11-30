# Mean departures + scale-free comparison (pre-GBM refresh)

- **v2026 test mean_y** (shared `score_ok ∧ how_4w` mask): **1.62272** (n=1,511,069)
- **POC Sep-2024 mean_y**: **1.45466** (n=617,518)
- Ratio v2026/POC: **1.116×** (volume grew; raw MAE alone overstates degradation)

## POC vs v2026 (with MAE/mean)

| model                          |   poc_sep2024_mean_y |   poc_sep2024_mae |   poc_sep2024_mae_over_mean |   poc_sep2024_rmse |   poc_sep2024_poisson_deviance |   v2026_augsep2026_mean_y |   v2026_augsep2026_mae |   v2026_augsep2026_mae_over_mean |   v2026_augsep2026_rmse |   v2026_augsep2026_poisson_deviance |   mae_delta |   mae_over_mean_delta | mae_worse   | mae_over_mean_worse   | note                                                          |
|:-------------------------------|---------------------:|------------------:|----------------------------:|-------------------:|-------------------------------:|--------------------------:|-----------------------:|---------------------------------:|------------------------:|------------------------------------:|------------:|----------------------:|:------------|:----------------------|:--------------------------------------------------------------|
| weekly_naive                   |              1.45466 |             1.08  |                    0.742441 |              2.238 |                          6.477 |                   1.62272 |                1.21083 |                         0.746178 |                 2.87322 |                             6.86909 |   0.130835  |            0.00373625 | True        | True                  | nan                                                           |
| poisson_interact               |              1.45466 |             1.102 |                    0.757565 |              1.988 |                          1.646 |                   1.62272 |                1.24838 |                         0.769313 |                 2.62604 |                             1.90063 |   0.146378  |            0.0117481  | True        | True                  | nan                                                           |
| poisson_station                |              1.45466 |             0.948 |                    0.651698 |              1.836 |                          1.277 |                   1.62272 |                1.04888 |                         0.646371 |                 2.43849 |                             1.42893 |   0.100878  |           -0.00532715 | True        | False                 | nan                                                           |
| station_how_4w_vs_poc_how_mean |              1.45466 |             0.951 |                    0.653761 |            nan     |                        nan     |                   1.62272 |                1.02135 |                         0.62941  |                 2.29893 |                             2.22012 |   0.0703534 |           -0.0243513  | True        | False                 | POC reported station_how_mean not how_4w — ASSUMED comparable |

## new_after_train only (compare models within subset — not vs overall MAE)

| model            |     n |      mae |    rmse |   poisson_deviance |   mean_y |   mae_over_mean |
|:-----------------|------:|---------:|--------:|-------------------:|---------:|----------------:|
| station_how_4w   | 43192 | 0.681822 | 1.74028 |            2.31477 | 0.883219 |        0.771974 |
| weekly_naive     | 43192 | 0.784196 | 2.13488 |            5.75895 | 0.883219 |        0.887884 |
| poisson_station  | 43192 | 0.847644 | 2.11473 |            1.72759 | 0.883219 |        0.959721 |
| poisson_interact | 43192 | 0.931193 | 1.93017 |            1.57764 | 0.883219 |        1.05432  |
