# PROJECT_CONTEXT — Toronto Bike Share demand forecasting

Plain-English snapshot of what exists and works **as of 2026-11-30**. Numbers come from the saved
reports listed in each section. The previous version of this file (2026-11-22) audited only the 2024 POC;
it is in git history.

---

## 1. What this project is

A forecasting system for **how many bikes will leave each Bike Share Toronto station in the next hour**,
plus a live inventory collector.

| part | status | where |
|---|---|---|
| **v2026 pipeline** — trips 2024-01 → 2026-09, models, 8-window backtest | done, current | `src/v2026/`, `sql/v2026/`, `reports/v2026/` |
| **Live GBFS poller** — every station's bikes/docks each minute, nightly clean + backup, alerts | running 24/7 on Azure | `live_poller/` |
| **2024 POC (v1)** — Jan–Sep 2024, first models | superseded; still powers the demo | `src/phase*.py`, `sql/`, `reports/phase4*/`, `reports/phase5/` |
| **Map + API** | works locally, serves **v2026** (Aug–Sep 2026 replay); lab still POC | `web/`, `src/api.py`, `src/v2026/app_prep.py`, `app/` |

---

## 2. Data

### 2.1 Trips (batch)

Source: City of Toronto Open Data, *Bike Share Toronto Ridership Data* (CKAN package
`bike-share-toronto-ridership-data`, Open Government Licence – Toronto). Official yearly ZIPs on disk
under `data/raw/2024_full/`, `2025/`, `2026/` (gitignored).

| year | raw trips | start stations |
|---|---:|---:|
| 2024 | 6,953,094 | 879 |
| 2025 | 7,812,520 | 1,048 |
| 2026 (Jan–Sep) | 6,830,174 | 1,098 |

Cleaning (`src/v2026/ingest.py`, unchanged from POC): drop trips < 60 s or > 24 h, keep null end
stations, keep all user types → **21,534,545** clean trips, 1,143 start stations.
DQ report: `reports/v2026/ingestion/dq_report.md`.

### 2.2 Hourly table and flags

`hourly_departures` / `features_v2026`: **22,219,177** station-hours (grain `start_station_id, hour_ts`,
local time). Flags (`src/v2026/flags.py`, `reports/v2026/phase_b/`):

- `in_service` — FALSE inside runs of ≥ 336 h (14 days) of zero departures (station closed / offline).
  Checked against arrivals: only 0.18% of flagged hours had any bike returned.
- `dst_ok` — FALSE on daylight-saving transition hours.
- `weather_ok` — FALSE where no day-before forecast exists (2024-01-01 → 2024-01-19 06:00).
- `score_ok = in_service ∧ dst_ok ∧ weather_ok ∧ lag_168h IS NOT NULL` — the rows models train and score on.

### 2.3 Weather

Open-Meteo **Previous Runs `_previous_day1`** — the forecast issued the day before — for one Toronto point
(`src/v2026/weather.py`). No observed weather is used anywhere in v2026 (the POC used observed weather;
see 4.4).

### 2.4 Live inventory (GBFS v3)

`live_poller/` polls `station_status` every 60 s (≈ 1,077 stations, ≈ 1.55M rows/day) and
`station_information` daily. Runs on Azure since 2026-11-30 (laptop-only before). **History:** partial
days 2026-11-22, 11-23 and 11-29; **11-24 → 11-28 missing permanently**; continuous from 11-29 evening.
Not yet used by any model. Schema, cleaning rules and QA statuses: `live_poller/README.md`.

---

## 3. The prediction task

| item | value |
|---|---|
| target | departures (trips starting at a station in that hour) |
| grain | station × hour |
| main horizon | 1 hour ahead (`gbm_full_poisson` uses `lag_1h` and windows ending at t−1) |
| also trained | 1 day ahead (`gbm_dayahead_poisson`, no features newer than t−24) |
| not predicted | arrivals, bikes available, dock availability |

Features (`sql/v2026/03_features.sql`, safety table in `sql/v2026/03_feature_safety_notes.md`): hour, weekday,
month, weekend, Ontario holiday, `lag_1h`, `lag_24h`, `lag_168h`, rolling mean/std over 24 h and 168 h
(current hour excluded; outage hours excluded from history), day-before temperature, precipitation, wind.

Split (`src/v2026/paths.py`): train ≤ 2026-05-31 · tune Jun–Jul 2026 · test Aug–Sep 2026, scored once.
Baselines and models are all scored on the same rows: `score_ok ∧ station_how_4w IS NOT NULL`
(1,511,069 test rows).

---

## 4. Models and results

### 4.1 Models

| name | what it is | horizon |
|---|---|---|
| `persistence` | last hour's count | 1 h |
| `weekly_naive` | same hour last week | 1 week |
| `station_how_4w` | mean of the same station/weekday/hour over the previous 4 weeks (main baseline) | ~4 weeks |
| `poisson_station` | Poisson GLM with station one-hot (4M-row subsample; full fit OOMs) | 1 week |
| `gbm_dayahead_poisson` | HistGradientBoosting, Poisson loss, day-ahead features | 1 day |
| **`gbm_full_poisson`** | HistGradientBoosting, Poisson loss, lr 0.05, 63 leaves, 500 trees | **1 h** |

Phase C test (Aug–Sep 2026, `reports/v2026/phase_c/test_metrics_overall.csv`): GBM **0.947** MAE vs
`station_how_4w` 1.021. A 1,500-tree retune (`reports/v2026/phase_c/retune/`) found ~1,300 trees only
marginally better on validation (0.957 vs 0.960); not adopted.

### 4.2 Rolling-origin backtest (`reports/v2026/phase_c/backtest/`)

Eight two-month windows (2025 Jan–Feb, Apr–May, Aug–Sep, Nov–Dec; 2026 Jan–Feb, Mar–Apr, Jun–Jul,
Aug–Sep), expanding train from Jan 2024, locked params.

- GBM beats `station_how_4w` in **7/8** windows, every 95% CI below zero; Mar–Apr 2026 is a tie (+0.3%).
- Mean MAE **0.632** vs 0.688 (−8.1%); RMSE 1.291 vs 1.483; Poisson deviance **0.875** vs 2.065.
- Clean window (Aug–Sep 2026) reproduces Phase C exactly (0.9468 / 1.0214).
- Biggest win: autumn (Nov–Dec 2025, −25.7%), when the 4-week mean lags falling demand.
- Caveat: params tuned on Jun–Jul 2026, so 7 windows carry mild optimistic bias.

### 4.3 Quiet stations: an MAE artefact (`reports/v2026/phase_c/hybrid/`)

The GBM "lost" to the baseline at quiet stations in 5/8 windows. Cause: 91% of quiet-station hours are 0;
MAE rewards the median (0), the GBM predicts the mean. The GBM is better on hours with rides, calibrated,
and 3.3× better on Poisson deviance there. Conclusions:

- quiet→baseline hybrid rejected (−0.2% MAE, 5/8 windows, worse deviance);
- the GBM's **Poisson median** is −10% MAE in 8/8 windows but **undercounts total rides by 15.5%**;
- keep the **mean** as the main output (totals within ~1%); offer the median for single "most likely" numbers;
- always report deviance or RMSE alongside MAE.

### 4.4 Weather source (`reports/v2026/phase_c/weather_source/`)

Clean window, `gbm_full_poisson` refit three ways: day-before forecast 0.9468 · observed (leak) 0.9434 ·
no weather 0.9449 MAE — all within 0.4%, CIs cross zero. So the POC's observed-weather leak was
negligible, and the 1-hour model doesn't need a live weather feed. Day-before forecasts: temperature MAE
1.3 °C, but they miss 62% of rain hours. **Untested:** the day-ahead model and non-summer windows.

### 4.5 2024 POC (v1)

Train Jan–Aug 2024, test Sep 2024: GBM 0.873 vs weekly naive 1.080 (`reports/phase4/`). Used observed weather
and a single test month; superseded by 4.2. Its 5-fold 2024 backtest is in `reports/phase4_fair/`.

---

## 5. Serving and automation

| piece | what runs | automated? |
|---|---|---|
| FastAPI `src/api.py` | serves precomputed **v2026** predictions (`data/processed/v2026/app/`, built by `src/v2026/app_prep.py`): mean, median, 4-week baseline, per-station track record | manual start |
| Map `web/` | MapLibre map over the API (weekday/hour replay of Aug–Sep 2026) | manual start |
| Lab `app/streamlit_lab.py` | POC metrics, SHAP, station explorer | manual start |
| Trip pipeline `src/v2026/` | ingest → features → models → backtest | **manual** (trip files publish monthly) |
| Live poller (Azure VM) | 60 s polls; nightly compact/clean/QA/backup at 00:20 UTC; heartbeat every 10 min | **yes** (systemd) |
| Alerts | Azure log alert: no heartbeat 1 h; metric alert: VM unavailable → email | **yes** |

Azure resources (resource group `bike-poller-rg`, Azure for Students credit, ≈ $14–15/month): VM
`bike-poller` (B2ats_v2, North Central US), Blob storage (raw + clean daily backups), Log Analytics
workspace, action group, two alert rules. The student subscription only allows five regions
(northcentralus, westus, norwayeast, belgiumcentral, francecentral). No database server: daily Parquet +
DuckDB fits append-only bulk data better and cheaper than managed Postgres.

---

## 6. Honest gaps

1. **Live departures are estimated, not yet validated.** Since 2026-12-01 the map's Live mode forecasts
   the current hour from departures inferred from GBFS bike counts (`src/live/`,
   `reports/v2026/phase_d/LIVE.md`). The daily totals look right (Nov 30: 18.7k vs 15.7k on Nov 2025 Mondays),
   but there are no overlapping trip files to check station-hours against until Nov–Dec 2026 are published.
2. **Warm-up.** The model never saw a missing `lag_168h`, so the live forecast reads low (−31% on Nov 30)
   until a week of continuous history (about 2026-12-07) and again after any long poller outage.
3. **Censored demand.** Hours when a station was empty count as zero departures. The live inventory can flag
   these once a few weeks have accumulated.
4. **City-level weather** (one point); weather barely matters for the 1-hour model, so low priority.
5. **Hyperparameter bias** in 7 of 8 backtest windows (tuned on Jun–Jul 2026).
6. **Untested:** whether weather matters more for the day-ahead model or in spring/autumn.
7. **VM disk** fills in ~1 year at ~55 MB/day with no local pruning yet (Blob copies stay; disk alert at 85%).
8. **Station churn:** 1,143 start stations over three years; new stations need ≥ 2 of 4 prior weeks before
   they are scored.

---

## Evidence index

| claim | files |
|---|---|
| trip volumes, cleaning | `reports/v2026/ingestion/dq_report.md`, `by_year.csv` |
| flags, outages, DST, weather join | `reports/v2026/phase_b/` |
| Phase C test metrics | `reports/v2026/phase_c/test_metrics_overall.csv`, `REVIEW_gbm.md` |
| backtest | `reports/v2026/phase_c/backtest/REVIEW_backtest.md`, `backtest_summary.csv` |
| quiet stations, mean vs median | `reports/v2026/phase_c/hybrid/FINDINGS.md` |
| weather source | `reports/v2026/phase_c/weather_source/FINDINGS.md` |
| live pipeline, alerts | `live_poller/README.md` |
| POC | `reports/phase4/findings.md`, `reports/phase4_fair/`, `reports/phase5/` |
