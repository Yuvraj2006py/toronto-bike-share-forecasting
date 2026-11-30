# Task 3 — Fit-row audit and where the GBM wins (read-only)

Scope: `gbm_full_poisson` (the 1-hour-ahead GBM) vs `station_how_4w` on the Aug–Sep 2026 test set.
DuckDB was opened `read_only=True`. Nothing was refit or re-tuned. Test predictions come from re-running the **saved** model (`models/v2026/gbm_full_poisson.joblib`) with `predict()` only.
Files here: `task3_audit.py` (code), `task3_run.log`, `fit_row_flag_audit.csv`, `repredict_sanity.json`, `gbm_vs_how4w_by_segment.csv`, `gbm_vs_how4w_by_station.csv`, `station_win_rate_by_tier.csv`.

## Verdict
**GREEN.** 0 of 18,569,760 fit rows have `in_service`, `dst_ok`, `weather_ok` or `score_ok` = FALSE.
The single biggest place the GBM does NOT beat the baseline: **the 06:00–09:00 morning window at quiet stations**, where the GBM's MAE is 9.7% worse (0.1885 vs 0.1718, n=75,612). Across all stations, the 06–09 window is a tie (−0.1%, n=251,791) and hours 04–06 are 4–7% worse.

---

## 1. Fit-row audit (VERIFIED, queried live from `features_v2026`)

The 18,569,760 fit rows are rows with `hour_ts < 2026-08-01`, `score_ok = TRUE` and `station_how_4w IS NOT NULL`. I rebuilt `station_how_4w` inside the query (no table written) with the same logic as `phase_c_baselines_poisson.py`.

| Check on the 18,569,760 fit rows | Rows violating |
|---|---:|
| `in_service = FALSE` | **0** |
| `dst_ok = FALSE` | **0** |
| `weather_ok = FALSE` | **0** |
| `score_ok = FALSE` | **0** |
| any of those flags NULL | 0 |
| `lag_168h` NULL | 0 |

The row count reproduces exactly: 18,569,760 (VERIFIED). The 1,511,069 test rows also have 0 violations.

Why these flags can't leak: `score_ok` is defined as `in_service AND dst_ok AND weather_ok AND lag_168h IS NOT NULL`, and the fit filter requires `score_ok`. The query confirms that this holds row by row.

For context, the excluded rows in train+val (reasons overlap): 1,345,543 with `in_service=FALSE`, 1,861 with `dst_ok=FALSE`, 314,159 with `weather_ok=FALSE`, 1,531,191 with `lag_168h` missing. They are all kept out of the fit.

One side note: 2,218 fit rows have `lag_1h` NULL. This is allowed, because `score_ok` only requires `lag_168h`. These are rows whose previous hour was an outage hour (history is deliberately NULL there). HistGradientBoosting handles NaN natively, so this is not a flag leak. (VERIFIED count; the explanation is ASSUMED from the SQL design.)

### Why this isn't the earlier ~17.87M
(All counts from the phase B and C report files, plus the live query.)

| Step | Rows | Status |
|---|---:|---|
| Phase B `FEATURES_REVIEW.md`: train 16,422,184 + val 1,449,963 `score_ok` (168-hour outage threshold) | **17,872,147** (the "~17.87M") | VERIFIED in file |
| Live `score_ok` train+val now (336-hour outage threshold) | 18,756,088 | VERIFIED |
| minus rows where `station_how_4w` is NULL (fewer than 2 of 4 prior same-hour weeks) | −186,328 | VERIFIED |
| **Final GBM fit rows** | **18,569,760** | VERIFIED |

The difference (+697,613 rows) comes from the outage rule being relaxed from 168 h to 336 h before Phase C. This is documented in `outage336_audit_report.md`: flagged hours fell from 2,050,748 to 1,372,992. Fewer hours are marked `in_service=FALSE`, so more rows pass `score_ok`.

The Phase B `feature_split_counts.csv` already shows the newer 18,756,088 total, so only the prose in `FEATURES_REVIEW.md` is stale.

ASSUMED: that all 697,613 extra rows come from the threshold change. I can't re-run the 168 h flagging, because the live `in_service` is now at 336 h. The direction and size match the 677,756-hour drop in flagged hours across all splits.

---

## 2. Where the GBM wins (test, n = 1,511,069)

Sanity check (VERIFIED): the re-prediction reproduces the reported test MAE exactly. GBM is 0.946806 and `station_how_4w` is 1.02135, so this is the same saved model and the same rows.

Overall the GBM improves MAE by 7.3% and Poisson deviance a lot (1.134 vs 2.220).

Rule of thumb I used for "call" (a plain-language cutoff of mine, not a statistical test):
- wins big: MAE ≥10% lower
- wins modestly: 3–10% lower
- tie: within ±3%
- loses: more than 3% worse

### By volume tier
| Tier | n | GBM MAE | Baseline MAE | MAE gain | Call | Stations where GBM is better |
|---|---:|---:|---:|---:|---|---:|
| busy | 511,175 | 1.798 | 1.966 | +8.6% | modest win | 96% |
| mid | 502,931 | 0.7475 | 0.7896 | +5.3% | modest win | 85% |
| quiet | 453,771 | 0.2389 | 0.2459 | +2.9% | tie | **21%** |
| new after train (stations not seen in train) | 43,192 | 0.631 | 0.682 | +7.4% | modest win | 44% |

### By hour of day
(`gbm_vs_how4w_by_segment.csv` has all 24 hours.)

| Window | GBM MAE | Baseline MAE | MAE gain | Call |
|---|---:|---:|---:|---|
| 00–05 night | 0.312 | 0.316 | +1.4% | tie (hours 04–05 lose: −4.4%, −7.2%) |
| 06–09 AM peak | 0.844 | 0.843 | −0.1% | **tie** (hour 06 loses: −3.7%) |
| 10–15 midday | 1.161 | 1.280 | +9.3% | modest win (hours 13–15: +10% to +12%, big wins) |
| 16–19 PM peak | 1.618 | 1.769 | +8.5% | modest win |
| 20–23 evening | 1.010 | 1.121 | +9.9% | modest win (hours 20–21 big wins) |

### Weekday vs weekend
| Day type | n | MAE gain | Call |
|---|---:|---:|---|
| weekday | 1,065,162 | +6.6% | modest win |
| weekend | 445,907 | +8.9% | modest win |

### Precipitation hours
Precipitation is the forecast value in the table (the "previous day" weather run).

| Hours | n | GBM MAE | Baseline MAE | MAE gain | Call |
|---|---:|---:|---:|---:|---|
| no precip (0 mm) | 1,463,903 | 0.9505 | 1.0170 | +6.5% | modest win |
| precip > 0 | 47,166 | 0.8325 | 1.1559 | **+28.0%** | **big win** |
| 0–1 mm | 22,555 | 0.738 | 0.994 | +25.7% | big win |
| 1–5 mm | 20,519 | 0.915 | 1.295 | +29.3% | big win |
| >5 mm | 4,092 | 0.936 | 1.354 | +30.9% | big win |

### Summary: wins, ties and losses
- **Wins by a lot:**
  - Rain hours (+26% to +31%, in every tier).
  - Busy stations at midday and evening (+11%).
  - Hours 13–15 and 20–21 (+10% to +12%).
  - Busy stations on weekends (+10.3%).
- **Ties:**
  - Quiet stations overall (+2.9%).
  - Night hours 00–03.
  - The AM peak 06–09 at every volume tier (busy +1.4%, mid −1.2%, new stations −2.1%).
- **Loses:**
  - Quiet stations 06–09 (−9.7%).
  - Hours 04–06.
  - New stations at night (−4.2%).

### Two things to keep in mind (plain language)
1. **MAE and deviance tell different stories at quiet stations.** At quiet stations the baseline predicts exactly 0 for many hours, and the baseline is correct when the real count is also 0. That makes `station_how_4w` hard to beat on MAE in those hours. The deviance is far better for the GBM everywhere (+34% to +68%) because a 0 forecast is heavily penalized whenever a trip does occur. So "the GBM ties on MAE" does not mean "no benefit" if probabilities matter, e.g. for rebalancing. If only MAE matters, the baseline is nearly as good for quiet stations.
2. **The headline gain is driven by busy stations and rain.** Busy stations hold most of the error, so they dominate the overall number. The GBM beats the baseline at only 21% of quiet stations individually. It does so at 96% of busy stations.

---

## 3. Features that need data fresher than the published trip files

Published trip files arrive monthly (ASSUMED from how the pipeline ingests them: staged monthly files). A deployed 1-hour-ahead forecast would need hourly demand history right up to the forecast hour.

| Feature in `gbm_full_poisson` | Needs fresh data? | Why |
|---|---|---|
| `lag_1h` | **Yes** | The previous hour's departures at that station. |
| `roll_mean_24h`, `roll_std_24h` | **Yes** | Window is t−24 h to t−1 h; the newest hour is the one just ended. |
| `roll_mean_168h`, `roll_std_168h` | **Yes** (mostly) | Window is t−168 h to t−1 h. |
| `lag_24h` | Partly | At least 24 h old, so a one-day delay is enough. |
| `lag_168h` | No | One week old. |
| calendar (`hour_of_day`, `day_of_week`, `month`, `is_weekend`, `is_holiday`) | No | Known in advance. |
| `temp_c`, `precip_mm`, `wind_speed_kmh` | No (needs a forecast feed) | Built from the Open-Meteo "previous day 1" forecast run, which is available ahead of time. |

The rolling windows end at t−1, confirmed by the feature SQL (`RANGE BETWEEN … PRECEDING AND 1 HOUR PRECEDING`, VERIFIED in `sql/v2026/03_features.sql`).

The day-ahead model (`gbm_dayahead_poisson`) avoids the first group by using only `lag_24h` and `lag_168h`. It gets MAE 1.110, which is **worse** than the simple `station_how_4w` baseline (1.021). So the useful accuracy of `gbm_full_poisson` depends on the fresh features (VERIFIED from the metrics).

**Data source a deployed version would use** (ASSUMED, not tested here):
- The monthly published trip files cannot supply `lag_1h` or the rolling windows. They would be weeks old.
- The realistic source is Toronto Bike Share's live GBFS feed (station status, and station information for IDs), polled every few minutes and rolled up into hourly departures per station.
- GBFS gives bike and dock counts, not trips, so the departures would have to be inferred from changes in bike counts. Rebalancing moves bikes and would blur this. That means hourly counts would not match the trip-file counts the model was trained on, and the model would need re-validation on that proxy.
- If the operator offers a trip-level or near-real-time feed, that would be better. I did not check whether one exists.
- Weather: the same Open-Meteo forecast API (previous-day run) is fine, since it is a forecast.

---

## Claim register
| Claim | Status |
|---|---|
| 0 excluded-flag rows in the 18,569,760 fit rows | VERIFIED (live query) |
| 18,569,760 = 18,756,088 − 186,328 | VERIFIED |
| ~17.87M = Phase B 168 h figure (16,422,184 + 1,449,963) | VERIFIED (file) |
| All of the +697,613 gap is the 168 h→336 h change | ASSUMED (consistent with the documented drop in flagged hours) |
| Segment results (re-predicted with saved model) | VERIFIED (reproduces reported MAE to 6 digits) |
| The "wins big / tie / loses" cutoffs | my own convention |
| Whether differences in small segments are statistically significant | ASSUMED (no significance tests run; large n except new-station segments of ~7–12k rows) |
| Deployment data source (GBFS) | ASSUMED |

**One-line verdict: GREEN. 0 flagged rows among 18,569,760 fit rows. The GBM does not beat the baseline at quiet stations during the 06–09 morning window, where it is 9.7% worse on MAE.**
