# Quiet-station "weakness" — diagnosis and hybrid test

Read-only analysis of the saved v2026 rolling-origin backtest predictions (8 folds, 10.15M scored rows).
Nothing was refit. Volume tiers rebuilt exactly as the backtest did (each fold's train totals, 1/3
quantiles) — tier MAEs reproduce `backtest_fold_by_tier.csv`. Scripts: `build_frame.py`, `analyze.py`.

## Verdict

**The GBM is not worse at quiet stations — MAE is the wrong yardstick there.** At quiet stations
91% of hours have zero departures. MAE is minimised by the *median*, which for such sparse counts is 0;
the GBM is trained (Poisson loss) to predict the *mean*. The 4-week baseline "wins" only because it
predicts exactly 0 in 77% of quiet-station rows.

**The quiet-station hybrid is not worth shipping** (−0.2% MAE, 5/8 folds, and it makes the probabilistic
forecast worse).

**Keep the GBM mean as the main forecast; offer its Poisson median as a second output.** The median
cuts MAE 10% in **8/8 folds** (every 95% CI far below zero), but it is not better all-round: it loses on
RMSE and **undercounts total rides by 15.5%** (60% at quiet stations), because it rounds every
"probably no ride" hour down to 0. See section 5.

## Evidence

### 1. The GBM only loses on zero-departure hours (`tier_diagnostics.csv`, all folds pooled)

| quiet tier | GBM | 4-week mean |
|---|---:|---:|
| share of hours with 0 departures | 91% | 91% |
| share of predictions exactly 0 | ~0% | **77%** |
| mean prediction (actual mean 0.142) | **0.149** | 0.138 |
| MAE on hours with 0 departures | 0.096 | **0.085** |
| MAE on hours with ≥1 departure | **1.101** | 1.158 |
| MAE overall | 0.184 | **0.178** |
| Poisson deviance (probabilistic accuracy) | **0.411** | 1.358 |

The GBM is better calibrated, better on every hour where someone actually rides, and **3.3× better**
on Poisson deviance. It loses MAE purely by predicting small non-zero means (e.g. 0.15) on hours that
turn out to be 0.

### 2. A "predict zero for everyone" forecast exposes the metric (`variants_by_fold.csv`)

In **Jan–Feb 2026, predicting 0 departures everywhere beats both the GBM and the 4-week mean on MAE**
(0.254 vs 0.276 / 0.320), and nearly ties the GBM in Jan–Feb 2025 (0.320 vs 0.316). A forecast with no
information "winning" is a sign the metric, not the models, is driving the result in low-volume regimes.

### 3. Why spring is the weak season: the baseline's *bias direction* (`quiet_tier_by_fold.csv`)

The 4-week mean always lags. Whether that lag helps or hurts its MAE depends on the season:

| fold | 4-week mean bias (quiet) | GBM bias (quiet) | MAE winner at quiet |
|---|---:|---:|---|
| 2025 Apr–May (spring) | **−23%** (too low) | +3% | 4-week mean |
| 2026 Mar–Apr (spring) | **−36%** (too low) | +9% | 4-week mean |
| 2025 Nov–Dec (autumn) | **+50%** (too high) | +5% | GBM (by a lot) |
| summer / winter folds | −9% … +15% | +3% … +16% | roughly tied |

In spring, demand ramps up and the 4-week mean under-predicts; for mostly-zero counts, MAE *rewards*
under-prediction, so the lagging baseline looks good. In autumn demand falls, the baseline over-predicts
and is punished — that is the GBM's 26% "win" in Nov–Dec 2025. The GBM's own bias is small and stable
(+3% to +9%, except +16% in the very sparse Jan–Feb 2025). **The seasonal swings in GBM-vs-baseline are
mostly the baseline's lag, not the GBM changing quality.**

### 4. Hybrid and median variants — MAE by fold

| fold | GBM | 4-week mean | hybrid (quiet→4wk) | GBM median (quiet only) | **GBM median (all)** |
|---|---:|---:|---:|---:|---:|
| 2025 Jan–Feb | 0.3159 | 0.3520 | 0.3152 | 0.3097 | **0.2569** |
| 2025 Apr–May | 0.6610 | 0.6915 | 0.6550 | 0.6399 | **0.5945** |
| 2025 Aug–Sep | 0.9375 | 0.9938 | 0.9379 | 0.9108 | **0.8693** |
| 2025 Nov–Dec | 0.4554 | 0.6132 | 0.4591 | 0.4478 | **0.3972** |
| 2026 Jan–Feb | 0.2761 | 0.3202 | 0.2762 | 0.2730 | **0.2179** |
| 2026 Mar–Apr | 0.5086 | 0.5070 | 0.5038 | 0.4981 | **0.4441** |
| 2026 Jun–Jul | 0.9567 | 1.0039 | 0.9543 | 0.9351 | **0.8909** |
| 2026 Aug–Sep | 0.9468 | 1.0214 | 0.9455 | 0.9268 | **0.8821** |
| **mean** | 0.6323 | 0.6879 | 0.6309 | 0.6177 | **0.5691** |
| folds better than GBM | — | 1 | 5 | 8 | **8** |

- **hybrid (quiet → 4-week mean):** −0.2% mean MAE, wins only 5/8 folds, and Poisson deviance gets
  worse (0.907 → 1.154). Not worth it.
- **GBM median (all rows):** median of a Poisson with the GBM's mean (0 whenever the mean is below
  ln 2 ≈ 0.69). −10.0% mean MAE vs the GBM, −17% vs the 4-week mean; daily-block bootstrap CIs vs GBM
  are between −0.055 and −0.071 in every fold. Same model, no refit — only the point summary changes.

### 5. Mean vs median all-round — the median is not simply "better"

All 10.15M scored rows pooled (pooled MAE differs slightly from the per-fold means above; ranking is
the same):

| scorecard | GBM mean | GBM median | better |
|---|---:|---:|---|
| MAE | 0.669 | **0.605** | median |
| exact hits (rounded mean vs median) | 65.2% | **67.2%** | median |
| RMSE | **1.478** | 1.503 | mean |
| total rides vs actual 10.35M | **10.28M (−0.7%)** | 8.74M (**−15.5%**) | mean |

| tier | MAE mean / median | total vs actual, mean / median |
|---|---|---|
| busy | 1.171 / **1.112** | **−1.3%** / −10.2% |
| mid | 0.515 / **0.443** | **+0.6%** / −27.2% |
| quiet | 0.184 / **0.124** | +4.7% / **−60.0%** |

The median wins hour-by-hour distance at every tier (even busy stations have near-empty night hours),
but it systematically under-forecasts: any hour with under ~50% chance of a ride becomes 0, and those
small chances add up to real rides across many hours. The mean keeps them, so its totals are right.

## What this means

1. **Don't build the quiet-station hybrid.** The "weakness" is a metric artefact.
2. **The mean (current GBM output) stays the main forecast.** It is calibrated (totals within ~1%),
   better on RMSE, and the median can always be derived from it — not the other way round.
3. **Add the Poisson median as a second output** for one-station, one-hour "most likely" numbers and for
   any MAE-scored comparison. Never sum medians across stations or hours.
4. **Match the summary to the question and the scorecard:** totals / planning / rebalancing → mean,
   judged by RMSE, Poisson deviance or total error; "most likely count in one hour" → median, judged by MAE.
5. **Report Poisson deviance (or RMSE) alongside MAE** in the README and backtest, and note that MAE favours
   zero-heavy forecasts at low volumes. Headline claims stay true (GBM beats the baseline on both metrics
   overall), but the quiet-station and spring comparisons should not be read as GBM weaknesses.

## Figures

- `actual_vs_forecast.png` — two real days at a quiet (7609) and busy (7121) station: actual departures
  vs GBM mean, GBM median and the 4-week mean, with MAE for each.
- `mean_vs_median.png` — dot plots of hourly counts showing where the median and the mean fall.
- `one_hour_possibilities.png` — the Poisson distribution of outcomes for one quiet and one busy hour,
  with its mean and median.
- `two_guessers.png` — toy 10-hour example: "always 0" wins MAE, "always 0.3" gets the total right.

## Caveats

- Same fold predictions as the backtest; inherits its caveats (hyperparameters tuned on Jun–Jul 2026,
  observed rather than forecast weather).
- The Poisson-median assumes Poisson-distributed counts. Real counts are a bit over-dispersed; a
  negative-binomial or quantile-loss GBM might do slightly better on MAE, but the median result already
  holds in all 8 folds.
- "Quiet" is by train-period *total* departures, so young stations with little history can land in it;
  it doesn't change the conclusion (the zero-heavy pattern is what drives MAE).
