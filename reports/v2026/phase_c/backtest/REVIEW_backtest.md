# Phase C — v2026 rolling-origin backtest

Expanding train from 2024-01; two-month test windows; shared mask `score_ok ∧ station_how_4w` on fit and test rows. Hyperparameters locked from Phase C (tuned on Jun–Jul 2026). `tuning_bias`: **clean** = Aug–Sep 2026 only; **tuning_window** = scored on the tuning months; **params_from_later_data** = earlier folds use settings chosen with later data (mild optimistic bias).

## MAE by fold

| fold        | season   | tuning_bias            |       n |   mean_y |   gbm_dayahead_poisson |   gbm_full_poisson |   persistence |   poisson_station |   station_how_4w |   weekly_naive |
|:------------|:---------|:-----------------------|--------:|---------:|-----------------------:|-------------------:|--------------:|------------------:|-----------------:|---------------:|
| 2025_janfeb | winter   | params_from_later_data | 1021208 |   0.3199 |                 0.3705 |             0.3159 |        0.37   |            0.4281 |           0.352  |         0.3673 |
| 2025_aprmay | spring   | params_from_later_data | 1254892 |   0.9229 |                 0.7643 |             0.661  |        0.8308 |            0.7055 |           0.6915 |         0.8199 |
| 2025_augsep | summer   | params_from_later_data | 1382411 |   1.5997 |                 1.0778 |             0.9375 |        1.2211 |            1.0301 |           0.9938 |         1.1678 |
| 2025_novdec | autumn   | params_from_later_data | 1235833 |   0.5829 |                 0.5287 |             0.4554 |        0.5662 |            0.5478 |           0.6132 |         0.613  |
| 2026_janfeb | winter   | params_from_later_data |  972618 |   0.2535 |                 0.3355 |             0.2761 |        0.3128 |            0.4211 |           0.3202 |         0.3298 |
| 2026_marapr | spring   | params_from_later_data | 1283687 |   0.6344 |                 0.5991 |             0.5086 |        0.6207 |            0.5707 |           0.507  |         0.6009 |
| 2026_junjul | summer   | tuning_window          | 1493206 |   1.6222 |                 1.122  |             0.9567 |        1.2357 |            1.0844 |           1.0039 |         1.2019 |
| 2026_augsep | summer   | clean                  | 1511069 |   1.6227 |                 1.1104 |             0.9468 |        1.2209 |            1.0496 |           1.0214 |         1.2108 |

## gbm_full_poisson − station_how_4w (MAE), 95% CI from daily-block bootstrap

Negative = GBM better. `frac_boot_a_better` = share of bootstrap draws where GBM wins.

| fold        |    diff |   ci_lo |   ci_hi |   n_days |   frac_boot_a_better |
|:------------|--------:|--------:|--------:|---------:|---------------------:|
| 2025_janfeb | -0.0361 | -0.0564 | -0.0183 |       59 |               1      |
| 2025_aprmay | -0.0305 | -0.053  | -0.0111 |       61 |               0.9995 |
| 2025_augsep | -0.0562 | -0.0737 | -0.0414 |       61 |               1      |
| 2025_novdec | -0.1578 | -0.1871 | -0.1284 |       61 |               1      |
| 2026_janfeb | -0.0441 | -0.0634 | -0.0269 |       59 |               1      |
| 2026_marapr |  0.0016 | -0.0096 |  0.0133 |       61 |               0.389  |
| 2026_junjul | -0.0472 | -0.0658 | -0.0311 |       61 |               1      |
| 2026_augsep | -0.0745 | -0.102  | -0.0518 |       61 |               1      |

## Summary across folds

| model                | family   | horizon   |   n_folds |   mae_mean |   mae_std |   mae_over_mean_mean |   mean_mae_minus_ref |   n_folds_beats_ref |   n_folds_sig_better |   n_folds_sig_worse |
|:---------------------|:---------|:----------|----------:|-----------:|----------:|---------------------:|---------------------:|--------------------:|---------------------:|--------------------:|
| gbm_full_poisson     | gbm      | 1 hour    |         8 |     0.6323 |    0.2673 |               0.7669 |              -0.0556 |                   7 |                    7 |                   0 |
| station_how_4w       | baseline | ~4 weeks  |         8 |     0.6879 |    0.2718 |               0.8541 |               0      |                 nan |                  nan |                 nan |
| poisson_station      | poisson  | 1 week    |         8 |     0.7297 |    0.2654 |               0.9453 |               0.0418 |                   1 |                    1 |                   6 |
| gbm_dayahead_poisson | gbm      | 1 day     |         8 |     0.7385 |    0.3087 |               0.9013 |               0.0507 |                   1 |                    1 |                   5 |
| weekly_naive         | baseline | 1 week    |         8 |     0.789  |    0.3442 |               0.9442 |               0.1011 |                   1 |                    0 |                   5 |
| persistence          | baseline | 1 hour    |         8 |     0.7973 |    0.363  |               0.9397 |               0.1094 |                   2 |                    1 |                   5 |

## gbm_full_poisson vs station_how_4w by volume tier (tiers from each fold's train)

| volume_tier     |   folds |   gbm_wins |   mean_diff |
|:----------------|--------:|-----------:|------------:|
| busy            |       8 |          8 |     -0.1279 |
| mid             |       8 |          7 |     -0.0263 |
| new_after_train |       8 |          4 |     -0.0325 |
| quiet           |       8 |          3 |      0.0045 |

## Fold fit details

| fold        |   fit_rows |   persistence_lag168_fallback_rows |   poisson_station_fit_rows |   poisson_station_seconds |   gbm_dayahead_poisson_seconds |   gbm_full_poisson_seconds |   test_rows |   seconds_total |
|:------------|-----------:|-----------------------------------:|---------------------------:|--------------------------:|-------------------------------:|---------------------------:|------------:|----------------:|
| 2025_aprmay |    8185561 |                                  0 |                    4000000 |                      98.4 |                          185.7 |                      315.7 |     1254892 |           618.4 |
| 2025_augsep |   10751277 |                                  0 |                    4000000 |                      90.8 |                          222.9 |                      399.7 |     1382411 |           733.5 |
| 2025_janfeb |    6608507 |                                  0 |                    4000000 |                      90.3 |                          145.4 |                      256.7 |     1021208 |           508.5 |
| 2025_novdec |   12839614 |                                  0 |                    4000000 |                      94.1 |                          253.7 |                      466.9 |     1235833 |           834.4 |
| 2026_augsep |   18569760 |                                  0 |                    4000000 |                     107.7 |                          460.1 |                     1520.1 |     1511069 |          2116.3 |
| 2026_janfeb |   14075447 |                                  0 |                    4000000 |                     101.2 |                          266.4 |                      507.1 |      972618 |           895.3 |
| 2026_junjul |   17076554 |                                  0 |                    4000000 |                     104.1 |                          323.4 |                      606.1 |     1493206 |          1061.2 |
| 2026_marapr |   15048065 |                                760 |                    4000000 |                     104.7 |                          284.5 |                      537   |     1283687 |           950.1 |

## Verdict (written after the run, 2026-11-29)

**GBM holds up across seasons.** `gbm_full_poisson` beats `station_how_4w` in **7 of 8 folds**, all 7 with
95% CIs entirely below zero; the 8th (Mar–Apr 2026) is a statistical tie (+0.3%, CI −0.010 to +0.013).
It is **never significantly worse**. Mean MAE across folds 0.632 vs 0.688 (−8.1%).

| fold | GBM vs how_4w MAE |
|---|---:|
| 2025 Jan–Feb (winter) | −10.3% |
| 2025 Apr–May (spring) | −4.4% |
| 2025 Aug–Sep (summer) | −5.7% |
| 2025 Nov–Dec (autumn) | **−25.7%** |
| 2026 Jan–Feb (winter) | −13.8% |
| 2026 Mar–Apr (spring) | +0.3% (tie) |
| 2026 Jun–Jul (summer, tuning window) | −4.7% |
| 2026 Aug–Sep (summer, **clean**) | −7.3% |

- **Reproduction:** the clean Aug–Sep 2026 fold reproduces Phase C exactly (GBM 0.9468, how_4w 1.0214).
- **Biggest wins are when demand changes fast** (autumn cool-down): the 4-week mean lags; GBM's recent-hour
  lags + temperature adjust immediately.
- **Spring is the weak season** (smallest win in 2025, tie in 2026).
- **Where GBM loses: quiet stations.** By tier, GBM wins busy stations 8/8 (mean −0.128 MAE) and mid 7/8, but
  quiet stations only 3/8 (mean +0.005). Worst cell: Mar–Apr 2026 quiet (+20%) and mid (+9%). Consistent with
  the Task 3 audit (GBM worse at quiet stations 04–09h).
- `poisson_station` and `gbm_dayahead_poisson` are worse than the 4-week baseline on average; GBM beats
  `poisson_station` in every fold (−6% to −34%).
- **Caveat:** 7 of 8 folds use hyperparameters tuned on Jun–Jul 2026 (later data). Locked params were not
  re-tuned per fold, so earlier folds may be mildly flattered; only Aug–Sep 2026 is clean.

**Suggested next step:** test a simple hybrid — use `station_how_4w` for stations in the quiet tier (from
train), GBM elsewhere — and re-score on these saved fold predictions (no refit needed).
