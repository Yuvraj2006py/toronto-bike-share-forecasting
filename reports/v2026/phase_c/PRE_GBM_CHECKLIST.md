# Pre-GBM checklist (completed before GBM run)

## 1. Mean departures + MAE/mean

| Set | mean_y | n |
|-----|-------:|--:|
| v2026 test (shared `score_ok ∧ how_4w`) | **1.62272** | 1,511,069 |
| POC Sep-2024 test | **1.45466** | 617,518 |

Ratio v2026/POC ≈ **1.116×**. See `MEAN_AND_COMPARISON.md` and `poc_vs_v2026_comparison.csv` (includes `mae_over_mean` / deltas).

Notable: raw MAE is higher for all carried models, but **poisson_station** and **station_how_4w** improve on MAE/mean vs POC.

## 2. Poisson 4M subsample

- Universe: shared-mask train+val (**18,569,760** rows)
- Draw: `fit.sample(n=4_000_000, random_state=1)` — **uniform random over rows, not stratified**
- Tuning draw: `train.sample(n=2_000_000, random_state=0)`
- Full train+val refit: **MemoryError** (one-hot design matrix)
- Val sensitivity (`poisson_station`, best α): MAE **1.075 → 1.073** from 0.5M→4M — flat

Artifacts: `POISSON_SUBSAMPLE.md`, `poisson_subsample_sensitivity.csv`, `poisson_subsample_method.json`

## 3. Outage audit at 336h

Same table as 168h audit → `outage336_audit_report.md`

| Slice | 168h | 336h |
|-------|-----:|-----:|
| Winter mean frac | 0.213 | **0.154** |
| Non-winter mean frac | 0.051 | **0.030** |
| Winter/non-winter ratio | 4.16 | 5.10 (did not shrink) |
| Q1 quiet | 0.334 | **0.226** |
| Q4 busy | 0.010 | **0.009** |
| Q1/Q4 ratio | 32.5 | **24.2** (shrank) |
| Hours flagged | 2,050,748 | **1,372,992** (67%) |

Absolute winter/quiet removal fell; Q1/Q4 bias shrank; relative winter ratio rose because non-winter fell faster.

## 4. new_after_train subset reporting

Within-subset ranking only (n=43,192) — do **not** compare these MAE numbers to overall MAE. See `test_metrics_new_after_train_only.csv`.

Pre-GBM ranking by MAE: station_how_4w < weekly_naive < poisson_station < poisson_interact.
