# PROJECT_CONTEXT — Toronto Bike Share demand forecasting

Plain-English audit of the repo **as it exists on disk right now**.  
Claims are marked **VERIFIED** (read in code / files, or run read-only) or **ASSUMED**.  
Nothing in this audit re-trained models; metrics come from saved reports unless noted.

Research date of this audit: **2026-11-22**.

---

## 1. Overview

### 1.1 What this project is

A **batch ML pipeline** that predicts **how many bikes will leave each station in the next hour**, trained on **2024 Jan–Sep** Bike Share Toronto trip files, plus historical weather and calendar features. A **map demo** and **Streamlit lab** explore **pre-scored September 2024** predictions — they do **not** run a live operational forecast.

### 1.2 Repo structure

| Path | Role | Evidence |
|------|------|----------|
| `src/` | Pipeline phases, modeling, FastAPI | VERIFIED — module list under `src/` |
| `sql/` | Versioned DuckDB SQL for hourly labels + features | VERIFIED — `02_hourly_departures.sql`, `03_features.sql` |
| `app/` | Streamlit analytical lab | VERIFIED — `app/streamlit_lab.py` |
| `web/` | Vite + React + MapLibre map UI | VERIFIED — `web/package.json`, `web/src/App.tsx` |
| `data/raw/` | Local ridership CSVs (gitignored) | VERIFIED — Jan–Sep 2024 CSVs present |
| `data/processed/` | DuckDB + Parquet artifacts | VERIFIED — `bikeshare.duckdb`, feature/pred parquets |
| `models/` | Saved joblib models + Phase 4 metadata | VERIFIED — `gbm_full_poisson.joblib`, etc. |
| `reports/` | Findings, CSVs, figures per phase | VERIFIED — `phase4/`, `phase5/`, `phase6/`, `phase4_fair/` |
| `tests/` | Unit tests for modeling, API, fair-eval, app helpers | VERIFIED |
| `scripts/` | One-off helpers (e.g. Sep mask drop profiling) | VERIFIED — `scripts/profile_sep_mask_drops.py` |
| `notebooks/` | Exploratory notebook | VERIFIED — `01_load_explore_clean.ipynb` |
| `docker-compose.yml` | Runs API + map + lab | VERIFIED |
| `FEASIBILITY.md` | External research on live GBFS / trip feeds | VERIFIED — present; **not** wired into runtime code |
| `README.md` | Demo + reproduce instructions | VERIFIED |

### 1.3 What you can run today

**Full offline pipeline (writes data/models — not needed just to demo):**

```bash
python -m src.phase1_load_explore
python -m src.phase1_clean
python -m src.phase2_hourly
python -m src.phase3_weather      # network: Open-Meteo historical API
python -m src.phase3_features
python -m src.phase4_experiments baselines   # also: poisson, poisson_station, gbm, gbm_tune
python -m src.phase4_final
python -m src.phase5_interpret
python -m src.phase6_prep         # network: GBFS station_information once
```

**Fair-eval extras (newer; separate from Phase 4 reports):**

```bash
python -m src.phase4_fair_baselines
python -m src.phase4_fair_backtest
```

**Serving / demo (artifacts already present under `data/processed/`):**

```bash
# Docker
docker compose up --build
# Map http://localhost:8080 · API http://localhost:8000/api/health · Lab http://localhost:8501

# Local
uvicorn src.api:app --port 8000
cd web && npm install && npm run dev    # http://localhost:5173
streamlit run app/streamlit_lab.py      # http://localhost:8501
```

**Tests:**

```bash
python -m pytest tests
cd web && npm test
```

VERIFIED from `README.md`, module docstrings, and `docker-compose.yml`.

---

## 2. Data

### 2.1 Sources used

| Source | Used for | Years / window | Live at serve time? |
|--------|----------|----------------|---------------------|
| Bike Share Toronto ridership CSVs | Trip-level training labels → hourly departures | **2024-01-01 → 2024-09-30** only in this checkout | **No** |
| Open-Meteo historical weather API | `temp_c`, `precip_mm`, `wind_speed_kmh` | Same Jan–Sep 2024 window | **No** (fetched at build; observed history) |
| Ontario holiday calendar (`holidays` lib) | `is_holiday` | 2024 | N/A (static calendar) |
| GBFS `station_information` | Station lat/lon/name/capacity for the map | Snapshot at `phase6_prep` time | **One-shot fetch during prep only** — not polled continuously |

**VERIFIED raw months on disk:**  
`data/raw/2024/Bike share ridership 2024-01.csv` … `2024-09.csv` (nine files).  
README mentions 2022–2023 “kept for later” — **those years are not in `data/raw/` in this checkout** (VERIFIED by listing).

**VERIFIED DuckDB ranges (read-only query):**

| Table | Rows | Time span | Stations |
|-------|------|-----------|----------|
| `trips_clean` | 5,333,750 | 2024-01-01 → 2024-09-30 | 867 start stations |
| `hourly_departures` / `features_2024` | 5,310,806 | 2024-01-01 00:00 → 2024-09-30 23:00 | 867 |
| `weather_hourly` | 6,576 | same window | city-level (one Toronto point) |

### 2.2 Cleaning and storage

**Cleaning (VERIFIED — `src/phase1_clean.py`):**

1. Drop trips with duration &lt; 60 seconds  
2. Drop trips with duration &gt; 24 hours  
3. Keep null end stations (still count as departures)  
4. Keep all user types  

**Staging (VERIFIED — `src/phase1_load_explore.py`):** messy City CSVs → UTF-8 staged parquet under `data/processed/staged_parquet/`, then DuckDB `trips_raw` → `trips_clean`.

**Hourly labels (VERIFIED — `sql/02_hourly_departures.sql`):**  
Grain = `(start_station_id, hour_ts)` → `departures` = count of cleaned trips starting that hour. Zero-fill after a station’s first appearance; no pre-open zeros.

**Storage layout (VERIFIED):**

| Artifact | Format |
|----------|--------|
| `data/processed/bikeshare.duckdb` | DuckDB (tables: `trips_raw`, `trips_clean`, `hourly_departures`, `weather_hourly`, `ontario_holidays`, `features_2024`) |
| `trips_clean.parquet`, `hourly_departures.parquet`, `features_2024.parquet`, `weather_2024.parquet` | Parquet mirrors |
| `stations_geo.parquet`, `app_hourly_preds_2024_09.parquet`, `app_meta.json` | App / API inputs |
| `models/*.joblib` | Fitted models |

There is **no Postgres / warehouse / streaming store** in the running system (VERIFIED — DuckDB + files only).

### 2.3 Is any live or API data used?

**Short answer:**

| Kind | Used? | Where |
|------|-------|--------|
| Live trip / ridership stream | **No** | — |
| Live GBFS `station_status` (bikes/docks available) | **No** | Not referenced in `src/` outside research text |
| GBFS `station_information` (locations) | **Yes, once at prep** | `src/phase6_prep.py` → `https://tor.publicbikesystem.net/ube/gbfs/v1/en/station_information` |
| Open-Meteo historical API | **Yes, at weather build** | `src/phase3_weather.py` → archive API for 2024 |
| Live Open-Meteo forecast at map serve time | **No** | API serves weather columns already baked into September parquet |
| Continuous polling / cron | **No** | No scheduler in repo |

Evidence — GBFS geo fetch only:

```33:68:src/phase6_prep.py
GBFS_STATION_INFO = "https://tor.publicbikesystem.net/ube/gbfs/v1/en/station_information"
...
def fetch_stations() -> pd.DataFrame:
    resp = requests.get(GBFS_STATION_INFO, timeout=30)
    resp.raise_for_status()
    return parse_gbfs_stations(resp.json())
```

Evidence — API serves preloaded parquet, not live GBFS:

```137:145:src/api.py
    async def lifespan(app: FastAPI):
        try:
            app.state.store = AppStore.load(directory)
            app.state.load_error = None
        except DataUnavailable as exc:
            app.state.store = None
            app.state.load_error = str(exc)
```

`FEASIBILITY.md` discusses live polling as a **future** design; it is **not implemented** in code (VERIFIED by repo-wide search for `station_status` / `cron` / `poll` in Python — only research + MapLibre layer wait).

---

## 3. The prediction task

### 3.1 Exactly what is predicted

| Item | Answer | Evidence |
|------|--------|----------|
| Target | **Departures** (trips starting at a station in that hour) | `TARGET = "departures"` in `src/modeling.py`; SQL in `02_hourly_departures.sql` |
| Grain | **Per station × per hour** | `(start_station_id, hour_ts)` |
| Not predicted | Arrivals, bikes available, dock availability | No such targets in modeling code |
| Primary horizon (app default) | **1 hour ahead** (`gbm_full_poisson` uses `lag_1h` + rolling windows ending at t−1) | `reports/phase4/findings.md`, `DAY_AHEAD_FEATURES` comment in `modeling.py` |
| Other horizons trained | Weekly-naive / Poisson ≈ **1 week** signal via `lag_168h`; day-ahead GBM uses features available **24h** ahead | Same sources |

App behaviour nuance (**VERIFIED** — `src/app_data.py`): the map maps *your current Toronto clock* onto the **latest September 2024 hour with the same weekday + hour**, then shows that hour’s **precomputed** predictions. It is a demo replay, not “predict now for the next real hour.”

### 3.2 Exact feature list (from code)

**All columns built into `features_2024` (VERIFIED — `sql/03_features.sql`):**

- Target: `departures`
- Calendar: `hour_of_day`, `day_of_week`, `month`, `is_weekend`, `is_holiday`
- Lags: `lag_1h` (t−1), `lag_24h` (t−24), `lag_168h` (t−168 / same hour last week)
- Rolling (past-only, **current hour excluded**):  
  - `roll_mean_24h`, `roll_std_24h` → windows **t−24 … t−1**  
  - `roll_mean_168h`, `roll_std_168h` → windows **t−168 … t−1**
- Weather: `temp_c`, `precip_mm`, `wind_speed_kmh`

**Locked model feature sets (VERIFIED — pasted from `src/modeling.py`):**

```27:68:src/modeling.py
POISSON_FEATURES = [
    "hour_of_day",
    "day_of_week",
    "is_weekend",
    "is_holiday",
    "lag_168h",
    "temp_c",
    "precip_mm",
]

GBM_FEATURES = [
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
    "wind_speed_kmh",
]

# lag_1h and every rolling window include hour t-1, so a model using them can
# only forecast one hour ahead. This subset is usable 24 hours ahead.
DAY_AHEAD_FEATURES = [
    "hour_of_day",
    "day_of_week",
    "month",
    "is_weekend",
    "is_holiday",
    "lag_24h",
    "lag_168h",
    "temp_c",
    "precip_mm",
    "wind_speed_kmh",
]
```

**Official Poisson model adds station ID** (one-hot) outside the small locked list:  
`poisson_station` uses `POISSON_FEATURES + ["start_station_id"]` (VERIFIED — `phase4_final.py` / `phase4_metadata.json`).

### 3.3 Train / validation / test split

**Time-based only — not random** (VERIFIED):

```20:22:src/modeling.py
# Locked split: train Jan–Jul, validate Aug, test Sep (test scored once, at the end)
TRAIN_END = pd.Timestamp("2024-08-01")
VAL_END = pd.Timestamp("2024-09-01")
```

```90:92:src/modeling.py
def assign_split(hour_ts: pd.Series) -> pd.Series:
    split = np.where(hour_ts < TRAIN_END, "train", np.where(hour_ts < VAL_END, "val", "test"))
    return pd.Series(split, index=hour_ts.index)
```

| Split | Calendar | Approx rows in `features_2024` (VERIFIED DuckDB) |
|-------|----------|--------------------------------------------------|
| train | &lt; 2024-08-01 (Jan–Jul) | 4,062,499 |
| val | Aug 2024 | 627,955 |
| test | Sep 2024 | 620,352 |

**Scoring mask:** Phase 4 final / app exclude rows missing `lag_168h` (cold-start stations). September scored rows ≈ **617,518** (VERIFIED — `models/phase4_metadata.json`, `app_meta.json`).

**Final fit:** models in `phase4_final` refit on **train+val (Jan–Aug)**, then score Sep once (VERIFIED — `src/phase4_final.py`).

---

## 4. Models and results

### 4.1 Models that exist

| Name | Type | Horizon | Saved artifact |
|------|------|---------|----------------|
| `weekly_naive` | Baseline = `lag_168h` | ~1 week | (feature column; not a joblib) |
| `station_how_mean` | Mean departures per station × hour-of-week on fit data | any | `models/station_how_mean.joblib` |
| `poisson_interact` | Poisson GLM (locked features + hour×off-day) | ~1 week | `models/poisson_interact.joblib` |
| `poisson_station` | Poisson GLM + station one-hot (**official Poisson**) | ~1 week | `models/poisson_station.joblib` |
| `gbm_dayahead_poisson` | HistGradientBoosting (Poisson loss), day-ahead feature set | 1 day | `models/gbm_dayahead_poisson.joblib` |
| `gbm_full_poisson` | HistGradientBoosting (Poisson loss), full features (**app default**) | **1 hour** | `models/gbm_full_poisson.joblib` |

Experiment-only baselines also appear in validation CSVs (`zero`, `daily_naive`, etc.) — VERIFIED `src/phase4_experiments.py`.

**Fair-eval additions** (`src/fair_eval.py`, `reports/phase4_fair/`): shared scoring mask, `station_how_4w` (mean of same hour-of-week over prior 2–4 weeks), `persistence` (lag_1h), rolling-origin backtest folds — VERIFIED present; **not** what the map app uses.

### 4.2 Metrics and numbers

Metrics: **MAE, RMSE, mean Poisson deviance** (plus mean actual / mean pred). VERIFIED — `regression_metrics` in `src/modeling.py`.

**September 2024 holdout (Phase 4 final) — VERIFIED from `reports/phase4/test_results.csv` / `models/phase4_metadata.json`:**

Mean actual departures ≈ **1.455** per station-hour. Lower MAE is better. n ≈ **617,518**.

| Model | MAE | RMSE | Poisson deviance | vs weekly naive MAE |
|-------|-----|------|------------------|---------------------|
| weekly_naive | **1.080** | 2.238 | 6.477 | — |
| station_how_mean | 0.951 | 2.010 | 1.553 | +11.9% |
| poisson_interact | 1.101 | 1.988 | 1.646 | −2.0% |
| poisson_station | **0.948** | 1.836 | 1.277 | +12.2% |
| gbm_dayahead_poisson | 1.003 | 1.851 | 1.384 | +7.1% |
| **gbm_full_poisson** | **0.873** | **1.668** | **1.077** | **+19.1%** |

App MAE spot-check matches Phase 4 (VERIFIED — `data/processed/app_meta.json`).

**Rolling-origin fair backtest (5 folds) — VERIFIED from `reports/phase4_fair/backtest_summary.csv`:**  
Mean MAE: `gbm_full_poisson` **0.882** (±0.031) vs `station_how_4w` **0.903** — GBM still best on average, smaller gap than the single Sep headline. Notes warn of optimistic bias on folds that use tree counts tuned on August (`backtest_notes.json`).

**Not re-run:** `phase4_final` / full backtest would retrain (not read-only). Saved CSVs were used instead.

---

## 5. Serving and automation

### 5.1 Apps / API / dashboard

| Surface | What it does | Live model scoring? |
|---------|--------------|---------------------|
| **FastAPI** (`src/api.py`) | `/api/health`, `/api/meta`, `/api/map`, `/api/station/{id}` — returns GeoJSON-ish map payloads and station detail from memory | **No** — loads `app_hourly_preds_2024_09.parquet` + `stations_geo.parquet` |
| **Map UI** (`web/`) | City map coloured by GBM next-hour departures; time bar; station panel with GBM / naive / Poisson, lags, weather, 24h sparkline | Reads API only |
| **Streamlit lab** (`app/streamlit_lab.py`) | Phase 4 metrics table, Phase 5 SHAP/coef figures, station explorer | Reads parquet + report CSVs |

Docker wires all three (`docker-compose.yml`).

### 5.2 Scheduling / automation

**Everything is manual** (VERIFIED):

- No cron, Airflow, Prefect, or GitHub Actions workflow found for data refresh  
- Pipeline phases are run by hand (`python -m src…`)  
- Weather and GBFS geo are fetched only when you run those scripts  
- API does not refresh data after startup  

---

## 6. Honest gaps

### 6.1 Unfinished / inconsistent / easy to misunderstand

1. **No live GBFS inventory loop** — research doc (`FEASIBILITY.md`) describes polling; product code only snapshots `station_information` for map pins.  
2. **Demo ≠ operations** — “now” on the map is a **Sep 2024 weekday/hour twin**, not a forecast for today’s next hour (`resolve_demo_hour`).  
3. **Data stops at Sep 2024** — despite FEASIBILITY noting 2025/2026 trip files exist on Open Data.  
4. **~50 scored stations lack geo** — map shows 815 / 865 (`app_meta.json`); dropped IDs are often churned / closed stations.  
5. **GBFS URL is legacy v1** in code (`tor.publicbikesystem.net/.../v1/...`) while FEASIBILITY prefers v2/v3 producer URLs — works for prep today, but inconsistent with the research doc.  
6. **Fair-eval vs Phase 4** — newer shared-mask / HOW-4w / backtest lives in `reports/phase4_fair/` and is **not** reflected in the README headline or map copy.  
7. **Weather is city-centroid**, not per-station (VERIFIED — single LAT/LON in `phase3_weather.py`).  
8. **`gdrive_2024/` duplicate raw copy** exists alongside `data/raw/2024/` — unclear which is “canonical” for humans; code reads `data/raw/2024/` (VERIFIED).

### 6.2 Leakage risks

| Risk | Status | Notes |
|------|--------|-------|
| Random train/test shuffle | **Avoided** | Time split only |
| Rolling/lag including current `departures` | **Guarded in SQL** | `ROWS BETWEEN N PRECEDING AND 1 PRECEDING`; Phase 3 leakage probe |
| sklearn GBM built-in early stopping | **Disabled** | Comment in `build_gbm`: random holdout would mix future hours; trees tuned on August instead |
| **Observed weather for the same hour as the target** | **POC leak vs real ops** | At true predict time you only have a *forecast*. Code documents this as “POC yes / ops no” (`sql/03_feature_safety_notes.md`) |
| Using trip-derived lags for “live” next hour | **Would need fresh trip or inventory history** | Official trip ZIPs lag by **weeks** (FEASIBILITY; ASSUMED for current ops unless you poll yourself). This pipeline never builds that live history |
| Fair backtest tree counts tuned on August | **Mild optimistic bias** on some folds | Documented in `backtest_notes.json` |

### 6.3 Features that depend on lagged / delayed data

| Feature family | Needs | Live-ops implication |
|----------------|-------|----------------------|
| `lag_*`, `roll_*`, weekly naive | Past **departure counts** from trips (or equivalent) | Trip Open Data lags weeks → **cannot refresh labels/features from official ZIPs in near-real-time** without your own event stream |
| `temp_c` / precip / wind (as built) | Observed weather for hour *t* | Needs a weather **forecast** product for real serving |
| Calendar / holiday | Clock + holiday table | Fine in advance |
| Station one-hot / geo | Station ID + GBFS info | Fine; IDs churn over years |

### 6.4 Bottom line for “should we add live GBFS polling?”

**Today’s system is a historical POC + interactive Sep 2024 demo.**  
Live GBFS **`station_status` is not used at all**. Adding a poller would be a **new data product** (inventory / stockout / serving features), not a small toggle — and it still would **not** replace trip files for true departure labels (net bike counts ≠ departures). That judgment aligns with `FEASIBILITY.md` and with what the code actually does.

---

## Evidence index (quick)

| Claim area | Primary files |
|------------|---------------|
| Pipeline entry points | `README.md`, `src/phase*.py` |
| Cleaning rules | `src/phase1_clean.py` |
| Target definition | `sql/02_hourly_departures.sql` |
| Features + lag windows | `sql/03_features.sql`, `src/modeling.py` |
| Split | `src/modeling.py` `assign_split` |
| Metrics | `reports/phase4/test_results.csv`, `models/phase4_metadata.json` |
| Fair backtest | `reports/phase4_fair/backtest_summary.csv` |
| GBFS use | `src/phase6_prep.py` only (`station_information`) |
| Serving | `src/api.py`, `src/app_store.py`, `web/`, `app/streamlit_lab.py` |
| Automation | Absent (search); `docker-compose.yml` is manual start |
