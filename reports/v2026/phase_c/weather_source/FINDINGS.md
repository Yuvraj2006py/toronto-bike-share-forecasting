# Does weather-data quality matter? (deployment question)

Script: `src/v2026/weather_source_experiment.py` · log: `run.log` · numbers: `results.csv`,
`forecast_vs_observed.json`.

## Setup

`gbm_full_poisson` (1-hour-ahead), clean fold only: train < 2026-08-01, test Aug–Sep 2026, shared mask
`score_ok ∧ station_how_4w`, locked Phase C params (lr 0.05, 63 leaves, 500 trees). 1,511,069 test rows.
Three weather inputs, everything else identical:

- **A. forecast_day1** — Open-Meteo Previous Runs `_previous_day1` (issued 1–2 days earlier). This is
  what the v2026 pipeline already uses; predictions reused from the backtest (which reproduced Phase C
  exactly).
- **B. observed** — Open-Meteo archive (what actually happened). Not available at prediction time: the
  "weather cheat". The 2024 POC used this.
- **C. no_weather** — temp / precip / wind removed.

## Correction to earlier docs

The v2026 pipeline **never had the weather leak**. `src/v2026/weather.py` only downloads `_previous_day1`
forecasts and `sql/v2026/03_features.sql` builds weather features from that table alone; hours without a
day-before forecast are excluded, not filled with observed weather. The leak (`src/phase3_weather.py`,
archive API) exists only in the **2024 POC**, whose MAE 0.873 the README headline still quotes.

## Results

| weather input | MAE | RMSE | Poisson deviance | MAE vs A (95% CI, daily-block bootstrap) |
|---|---:|---:|---:|---|
| A. day-before forecast | 0.9468 | 1.9902 | 1.1336 | — |
| B. observed (leak) | 0.9434 | 1.9847 | **1.1264** | −0.0035 [−0.0101, +0.0014] |
| C. no weather | 0.9449 | **1.9803** | 1.1327 | −0.0019 [−0.0037, +0.0001] |

All three are within 0.4% MAE of each other and every CI crosses zero.

**How good were the day-before forecasts?** (23,654 hours, `forecast_vs_observed.json`)

| variable | forecast MAE | correlation with observed |
|---|---:|---:|
| temperature | 1.3 °C | 0.99 |
| wind | 3.6 km/h | 0.74 |
| precipitation | 0.15 mm | **0.20** — the forecast missed **62%** of actual rain hours |

## Interpretation

1. **The weather leak was worth almost nothing for the 1-hour model** (≤ 0.4% MAE, not significant).
   The POC's 0.873 vs v2026's 0.947 gap is therefore *not* weather leakage — it is mostly the different
   test period and the ~12% higher demand (MAE/mean is similar: 0.60 POC vs 0.58 v2026).
2. **For a 1-hour-ahead forecast, weather adds no measurable accuracy on top of recent departures.**
   `lag_1h` and the rolling windows already "see" current conditions: if it is raining now, the last
   hour's departures have already dropped. Even perfect knowledge of when it rains only shaves 0.4%.
3. **The day-before forecast is excellent for temperature, weak for rain** — rain timing is hard to
   forecast a day out, which is why perfect (observed) weather helps slightly more than forecasts.

## What it means for deployment

- **The 1-hour model does not depend on a live weather feed.** Keeping the day-before forecast is fine
  and costs nothing in accuracy; dropping weather entirely would also be fine (one less live dependency).
  A fresher forecast source is not worth engineering effort for this model.
- **Untested: the day-ahead model** (`gbm_dayahead_poisson`), which has no `lag_1h` / rolling features and
  so may lean on weather much more. If a deployed product offers "tomorrow's demand", re-run this
  comparison for that model before deciding its weather inputs.
- **Untested: other seasons.** This is one summer fold. Weather (especially rain and cold) may matter more
  in spring/autumn transitions; a cheaper check would be the same 3-way comparison on one spring fold.

## Rain hours only (2026-12-08)

The results above average over all hours, and rain is about 8% of daytime hours. On rain hours alone
(observed precipitation 0.3 mm or more, 7 AM to 10 PM) the forecast runs far too high.

Same Aug-Sep 2026 fold, 66 rain hours:

| weather input | total too high by | MAE |
|---|---:|---:|
| A. day-before forecast (shipped until 2026-12-08) | 27% | 1.194 |
| B. observed (not available live) | 8% | 1.058 |
| C. no weather | 34% | 1.218 |

Dry hours are within 1% on total for all three.

All eight backtest folds (Jan 2025 to Sep 2026, real trips, 7,260 daytime hours, shipped inputs):

| hour | hours | total too high by |
|---|---:|---:|
| dry, forecast dry | 6,389 | -2% |
| dry, forecast said rain | 268 | -11% |
| rain, forecast said dry | 323 | 26% |
| rain, forecast said rain | 280 | 31% |

**Reading:** the model learned from day-before forecasts, where "rain" is wrong about half the time,
so it only partly cuts its numbers when told it will rain. Live (Nov 22 to Dec 8, 2026) the same
shows: 12 hours with over 0.5 mm were 51% high, dry hours 9%.

**Fix tested:** training on short-notice forecasts helps a little; see `../../phase_e/rain/README.md`.
