# Phase B (features stop) — review

## 1. ZIP vs POC extra rows (+9,090)

See `zip_vs_poc_extra_rows.md`. **~80%** of extras are in **Jul–Sep 2024** (2,985 / 2,229 / 2,023). Jan–Jun extras are small (9–800/month).

## 2. Outages (`in_service=FALSE`)

**Locked threshold: 168 consecutive zero hours (7 days).**

Evidence (`zero_run_threshold_scan.csv`): median zero-run = 2h, p95 = 19h, p99 = 56h, p99.5 = 92h. 168h is above p99.5 of ordinary quiet stretches.

| Metric | Value |
|--------|------:|
| Outage runs | 4,557 |
| Stations affected | 638 |
| Hours flagged | 2,051,092 |

Examples (longest): Yonge/Macpherson (~613d), Warehouse EBS-Station (~497d), Erskine/Redpath (~427d) — see `outage_examples.csv`.

Outage hours stay in the table for timeline continuity but use `departures_hist = NULL` so lags/rolling do **not** treat them as zero demand. They are excluded from `score_ok`.

## 3. DST

Full write-up: `dst_explanation.md`.

- **Spring-forward:** deleted phantom `02:00` (2,694 hourly + 3 weather rows). Zero real trips existed there.
- **Fall-back:** flagged ambiguous `01:00` with `dst_ok=FALSE` (1,861 rows; 1,724 of those still in-service). Naive local time collapses two real hours.
- Open-Meteo: `timezone=America/Toronto`. 2026 fall-back N/A (outside span).

## 4. Feature table

Artifact: `data/processed/v2026/features_v2026.parquet` + DuckDB `features_v2026`.

- Rolling ends at **t−1** (`RANGE … AND INTERVAL 1 HOUR PRECEDING`)
- Ontario holidays **2024–2026** (28 days)
- Weather = Previous Runs `_previous_day1`
- Shared mask `score_ok = in_service ∧ dst_ok ∧ weather_ok ∧ lag_168h IS NOT NULL` (no lag zero-fill)
- Leakage shift check: **177/177** past-only recomputes matched; include-current probe **0** hits

### Split counts (`score_ok`)

| Split | Rows | score_ok | excluded |
|-------|-----:|---------:|---------:|
| train | 19,116,962 | 16,422,184 | 2,694,778 |
| val | 1,541,707 | 1,449,963 | 91,744 |
| test | 1,560,508 | 1,464,620 | 95,888 |

### Mask exclusion breakdown (all rows)

| Reason | Hours |
|--------|------:|
| Outage | 2,050,748 |
| Missing lag_168h | 539,480 |
| Weather null window | 290,458 |
| DST ambiguous only | 1,724 |

## Next (Phase C, after approval)

Retrain under adjacent split; station churn metrics (train-seen vs new); winter/spring backtest folds.
