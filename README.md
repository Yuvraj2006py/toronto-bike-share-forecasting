# Toronto Bike Share — Hourly Station Demand Forecasting

**Next-hour departures for every Bike Share Toronto station.** A gradient-boosted model (GBM) beats the
best simple baseline in **7 of 8 two-month test windows across every season of 2025–2026** (the 8th is a
tie), is never significantly worse, and is **8% more accurate on average** (MAE 0.632 vs 0.688) and
**2.4× better on Poisson deviance** (0.875 vs 2.065).

Two pipelines feed it:

```text
TRIPS (batch, City of Toronto Open Data, weeks behind)
  trip ZIPs 2024–2026 → DuckDB clean → hourly departures per station → outage/DST/weather flags
  → lags + rolling + calendar + day-before weather forecast → models → rolling-origin backtest

LIVE (24/7 on an Azure VM)
  GBFS v3 station_status every 60 s → nightly compact + clean + QA → Azure Blob backup
  → heartbeat + email alerts
```

## Results (v2026)

Rolling-origin backtest: expanding training window from Jan 2024, eight two-month test windows, identical
scoring rows for every model. The baseline is `station_how_4w` — the average of the same station, weekday
and hour over the previous four weeks.

| test window | season | GBM MAE | 4-week mean MAE | GBM vs baseline |
|---|---|---:|---:|---:|
| 2025 Jan–Feb | winter | 0.316 | 0.352 | −10.3% |
| 2025 Apr–May | spring | 0.661 | 0.692 | −4.4% |
| 2025 Aug–Sep | summer | 0.938 | 0.994 | −5.7% |
| 2025 Nov–Dec | autumn | 0.455 | 0.613 | −25.7% |
| 2026 Jan–Feb | winter | 0.276 | 0.320 | −13.8% |
| 2026 Mar–Apr | spring | 0.509 | 0.507 | +0.3% (tie) |
| 2026 Jun–Jul | summer† | 0.957 | 1.004 | −4.7% |
| 2026 Aug–Sep | summer, **clean** | **0.947** | 1.021 | −7.3% |

All differences except Mar–Apr 2026 have 95% confidence intervals (daily-block bootstrap) entirely below
zero. † Hyperparameters were tuned on Jun–Jul 2026, so only Aug–Sep 2026 is fully clean; earlier windows
use settings chosen with later data (mild optimistic bias).

Mean across the 8 windows:

| model | horizon | MAE | RMSE | Poisson deviance |
|---|---|---:|---:|---:|
| **`gbm_full_poisson`** | 1 hour | **0.632** | **1.291** | **0.875** |
| `station_how_4w` (baseline) | ~4 weeks | 0.688 | 1.483 | 2.065 |
| `poisson_station` (GLM) | 1 week | 0.730 | 1.509 | 1.082 |
| `gbm_dayahead_poisson` | 1 day | 0.739 | 1.468 | 1.138 |
| `weekly_naive` (same hour last week) | 1 week | 0.789 | 1.815 | 5.729 |
| `persistence` (last hour) | 1 hour | 0.797 | 1.782 | 5.467 |

Details: [`reports/v2026/phase_c/backtest/REVIEW_backtest.md`](reports/v2026/phase_c/backtest/REVIEW_backtest.md).

### Reading the metrics (why more than MAE)

At quiet stations ~91% of hours have zero departures. MAE rewards the *median*, which there is 0; the GBM
predicts the *mean* (e.g. 0.15). So on MAE alone the 4-week baseline — which often outputs exactly 0 —
looks better at quiet stations and in spring, even though the GBM is better calibrated and 3.3× better on
Poisson deviance there. In Jan–Feb 2026 a forecast of "0 everywhere" beats both models on MAE.

The GBM therefore has two outputs for two questions:

| question | output | why |
|---|---|---|
| expected demand — totals, planning, rebalancing | **mean** (default) | totals within ~1% of actual |
| single "most likely" count for one station-hour, or MAE-scored | **Poisson median** | −10% MAE in 8/8 windows, but undercounts total rides by ~15% |

Never sum medians. Details: [`reports/v2026/phase_c/hybrid/FINDINGS.md`](reports/v2026/phase_c/hybrid/FINDINGS.md).

### Weather

Weather features come from Open-Meteo **day-before forecasts** (`_previous_day1`), so there is no
observed-weather leak. For the 1-hour model, swapping in observed weather or removing weather entirely
changes MAE by ≤ 0.4% (not significant): recent departures already reflect current conditions.
Details: [`reports/v2026/phase_c/weather_source/FINDINGS.md`](reports/v2026/phase_c/weather_source/FINDINGS.md).

## Model card (v2026)

| item | choice |
|---|---|
| target | hourly departures per station |
| data | Jan 2024 – Sep 2026 trips; ~22M station-hours, ~1,000+ stations |
| main model | `gbm_full_poisson` — scikit-learn HistGradientBoosting, Poisson loss, lr 0.05, 63 leaves, 500 trees |
| features | hour, weekday, month, weekend, Ontario holiday, lags 1h/24h/168h, rolling mean/std 24h and 168h, day-before temperature / precipitation / wind forecast |
| split | train ≤ May 2026 · tune Jun–Jul 2026 · test Aug–Sep 2026 (scored once); 8-window backtest on top |
| scoring rows | `score_ok` (station in service, no DST glitch, weather forecast present, `lag_168h` present) ∧ 4-week baseline defined |
| leakage rules | time-only splits; lags/rolling use past hours only; outage zeros excluded from history; no sklearn early stopping (random holdout would mix future hours) |
| known limits | city-level weather (one Toronto point); trip files lag live operations by weeks; empty-station hours still count as zero demand (live inventory data will fix this) |

## Live data pipeline

A standalone poller ([`live_poller/`](live_poller/)) records every station's bikes and docks each minute
from the GBFS v3 feed — data the trip files can't provide (empty/full stations, rebalancing, e-bike mix).
It runs 24/7 on an Azure for Students VM:

- **every 60 s** — snapshot of all ~1,077 stations
- **nightly** — compact the day, build a clean table (one row per station-minute, capacity, `is_empty`,
  `is_full`, quality flags) and a QA report (GREEN / AMBER / RED), back up raw + clean to Azure Blob
  Storage, then delete minute files
- **every 10 min** — health heartbeat; Azure emails if it stops for an hour or the VM goes down

Pull the data locally with `live_poller\pull_live_data.ps1`. Setup, schema and operations:
[`live_poller/README.md`](live_poller/README.md).

### Live forecast (Phase D steps 2–3)

The poller's bike counts become **estimated departures** per station-hour (a bike leaving with
its dock freed; rebalancing-truck runs filtered out), which rebuild the model's lag features in
real time. `python -m src.live.forecast` then forecasts the hour in progress with the v2026
one-hour model. It runs at :03 past every hour on the VM, and its track record (forecast vs
estimate) is kept for the last 24 hours. The map opens in **Live** mode: forecast columns, rings
on stations with no bikes or no docks, bikes right now per station and a freshness badge.
Method, sanity check and warm-up: [`reports/v2026/phase_d/LIVE.md`](reports/v2026/phase_d/LIVE.md).

**Arrivals** (bikes docking) are modelled the same way: test MAE 0.924 vs 1.007 for the 4-week
average (−8.3%), totals within 0.3% ([`ARRIVALS.md`](reports/v2026/phase_d/arrivals/ARRIVALS.md)).
Departures and arrivals together give each station's net flow, and with the bikes there now, the
**chance of a bike or a free dock in 15, 30 and 60 minutes**. It beats "it'll stay as it is" by
19–26% on the poller's history
([`AVAILABILITY_CHECK.md`](reports/v2026/phase_d/availability/AVAILABILITY_CHECK.md)).

The web app opens on **Get a bike**: from your location (kept on the phone) it names the nearest
station that should still have a bike when you walk there, judged at your own walking time; **Drop
off** finds a dock with space at your arrival, plus a backup
([use cases](reports/v2026/phase_d/RIDER_USE_CASES.md)). The 3D city is under **Explore the city**.

## Reproduce the v2026 pipeline

Trip ZIPs from the City of Toronto Open Data
["Bike Share Toronto Ridership Data"](https://open.toronto.ca/dataset/bike-share-toronto-ridership-data/)
package, extracted under `data/raw/2024_full/`, `data/raw/2025/`, `data/raw/2026/`.

```bash
pip install -r requirements.txt

python -m src.v2026.ingest                    # stage CSVs → DuckDB, schema contract, DQ report
python -m src.v2026.hourly                    # hourly departures per station
python -m src.v2026.weather                   # Open-Meteo day-before forecasts
python -m src.v2026.flags                     # outage (336 h zero-run) + DST flags
python -m src.v2026.features                  # lags, rolling, calendar, score_ok
python -m src.v2026.phase_c_baselines_poisson # baselines + Poisson GLMs
python -m src.v2026.phase_c_gbm               # tune on Jun–Jul, test Aug–Sep 2026
python -m src.v2026.phase_c_backtest          # 8-window backtest (resumable; ~2.5 h)

python -m pytest tests
```

Raw data, DuckDB, parquet and model files stay local (`data/`, `models/` are gitignored).

## Demo: map + analytical lab

```bash
docker compose up --build      # map http://localhost:8080 · API :8000/api/health · lab :8501
```

> The map opens in **Live** mode (this hour's forecast from the poller, see above) and has a **Replay** mode
> that maps the Aug–Sep 2026 test window onto your current weekday and hour, with the "Play the day" time-lapse. Each station shows the expected departures (mean), the most likely single
> number (Poisson median), the 4-week-average baseline and its track record over the window. The Streamlit
> lab still shows the 2024 POC.

Without Docker:

```bash
python -m src.phase6_prep          # once: GBFS station locations (+ the 2024 POC table the lab uses)
python -m src.v2026.app_prep       # v2026 map table -> data/processed/v2026/app/ (needs the backtest)
uvicorn src.api:app --port 8000    # APP_DATA_DIR=data/processed serves the 2024 POC instead
cd web && npm install && npm run dev   # http://localhost:5173 (proxies /api)
streamlit run app/streamlit_lab.py     # http://localhost:8501
```

## 2024 proof of concept (v1)

The first version trained on Jan–Aug 2024 and tested on September 2024: GBM MAE **0.873** vs weekly naive
1.080. Two caveats: it used **observed** weather (a leak — not available at prediction time; measured on
v2026 as worth ≤ 0.4% MAE), and it was a single test month. The v2026 backtest above supersedes it.
Pipeline: `python -m src.phase1_load_explore` … `src.phase6_prep`; findings in
[`reports/phase4/`](reports/phase4/), [`reports/phase4_fair/`](reports/phase4_fair/) and
[`reports/phase5/`](reports/phase5/).

## Data and licences

- **Trips:** City of Toronto Open Data, Bike Share Toronto Ridership —
  [Open Government Licence – Toronto](https://open.toronto.ca/open-data-licence/)
- **Live inventory and stations:** Bike Share Toronto GBFS v3 (via Mobility Database), CC-BY-4.0
- **Weather:** [Open-Meteo](https://open-meteo.com/) Previous Runs API (forecasts) and archive (experiment only)

## Repo layout

```text
src/v2026/    current pipeline: ingest, hourly, flags, weather, features, models, backtest
src/          2024 POC pipeline, shared modeling + fair-eval helpers, FastAPI
sql/          versioned DuckDB SQL (sql/v2026/ for the current pipeline)
live_poller/  GBFS poller, nightly clean/backup, heartbeat, systemd units
app/          Streamlit analytical lab
web/          Vite + React + MapLibre map
reports/      findings per phase (reports/v2026/ is current)
tests/        pipeline, modeling, API tests
```

## Roadmap

- ~~Point the map and API at the v2026 model; show mean and median~~ (done 2026-11-30)
- ~~Estimate live departures from the GBFS poller; hourly live forecast; live bikes/docks on the map~~
  (done 2026-12-01). Still to do: check the estimates against the Nov–Dec 2026 trip files once published
- Use live inventory to flag empty-station hours (censored demand) in training
- Station availability forecasting ("will there be a bike in 30 minutes?") from the live data
- Public deployment of the map + API
