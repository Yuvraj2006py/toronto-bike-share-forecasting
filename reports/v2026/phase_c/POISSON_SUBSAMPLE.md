# Poisson subsample — method + val sensitivity

## How the 4M rows were drawn (VERIFIED)

- Universe: shared-mask **train+val** (`score_ok ∧ station_how_4w`)
- Fit universe size: **18,569,760**
- Draw: `fit.sample(n=4_000_000, random_state=1)`
- **Not stratified** by time, station, or volume — uniform random over rows
- Tuning used a separate train-only draw: `train.sample(n=2_000_000, random_state=0)`

## Val-score sensitivity (`poisson_station`, fixed best alpha)

| attempt           |   fit_rows |     mae |    rmse |   poisson_deviance |   mae_over_mean |   fit_seconds |
|:------------------|-----------:|--------:|--------:|-------------------:|----------------:|--------------:|
| subsample_500000  |     500000 | 1.07521 | 2.43996 |            1.42481 |        0.662823 |       28.7437 |
| subsample_1000000 |    1000000 | 1.07431 | 2.43205 |            1.41753 |        0.662271 |       42.1423 |
| subsample_2000000 |    2000000 | 1.07302 | 2.43131 |            1.41576 |        0.661472 |       83.8721 |
| subsample_4000000 |    4000000 | 1.07288 | 2.4306  |            1.41554 |        0.661386 |      155.496  |

Full fit attempted: **False** — error: `MemoryError: Unable to allocate 496. MiB for an array with shape (129988320,) and data type int32`
