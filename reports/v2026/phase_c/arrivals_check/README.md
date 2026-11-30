# Task 1 – Do the 336h `in_service=FALSE` flags remove hours when stations were open?

Folder is read-only analysis output. Script: `arrivals_check.py` (log: `run.log`). Probe: `probe_schema.py`.
DB opened `read_only=True`. No test scoring, no backtest, no Phase D.

## Plain-language idea
A station flagged "out of service" has had **zero departures for 14+ days straight**. If the station were truly open, bikes would still be *returned* there now and then. So we count trips whose `end_station_id` is that station during each flagged window. Arrivals = evidence the station was alive.

## Methods
- **VERIFIED** tables/columns (from `describe`): `hourly_departures(start_station_id, hour_ts, departures, in_service, ...)`, `trips_clean(end_station_id, end_time, ...)`.
- Flagged hours = rows in `hourly_departures` with `in_service = FALSE`. **VERIFIED** total = 1,372,992 of 22,219,177 (matches `outage336_audit_report.md`); departures inside them = 0; no NULL flags; min run length = 336.
- A "run" = consecutive flagged rows per station (1,635 runs, **VERIFIED**).
- Arrivals = `trips_clean` grouped by `end_station_id` and `date_trunc('hour', end_time)`, joined to flagged hours. Everything done in SQL (no 22M-row pandas load).
- Volume tier = quartile (`ntile(4)`) of each station's mean hourly departures over the full spine (Q1 quiet … Q4 busy; station counts 286/286/286/285, same as the Phase C audit).
- **ASSUMED**: `trips_clean` is the same trip set that built `hourly_departures` (departures match; not re-proven). Hour of arrival uses `end_time` in the same naive local-time convention as `start_time` (ASSUMED; DST hours are a tiny effect).
- **ASSUMED**: an arrival means "station physically open". Arrivals could also be operator rebalancing/truck drop-offs or a docked-bike return at an otherwise offline station – can't tell from the data.

## Results (all VERIFIED, computed from the DB)
Overall: **2,446 of 1,372,992 flagged hours (0.178%)** had ≥1 arrival; 2,666 arrivals total.
1,214 of 1,635 runs (74%) contain at least one arrival, but arrivals are rare *within* a run (e.g. 1–5 arrivals across hundreds/thousands of hours; 421 runs have none, 1,158 have 1–5, 56 have 6–50, none >50).

| Season | flagged hrs | hrs with arrival | share |
|---|---:|---:|---:|
| Winter (Dec–Feb) | 839,994 | 1,387 | 0.165% |
| Non-winter | 532,998 | 1,059 | 0.199% |

| Volume tier | flagged hrs | hrs with arrival | share |
|---|---:|---:|---:|
| Q1 quiet | 973,348 | 1,768 | 0.182% |
| Q2 | 254,367 | 541 | 0.213% |
| Q3 | 89,846 | 119 | 0.132% |
| Q4 busy | 55,431 | 18 | 0.032% |

(Tier × season in `arrivals_by_tier_season.csv`; tier cutoffs in `tier_definitions.csv`.)

### 10 largest "flagged but had arrivals" runs (by arrivals in run) – `top10_flagged_runs_with_arrivals.csv`
| station | start | end | run hrs | arrivals | hrs with arrival | tier |
|---|---|---|---:|---:|---:|---|
| 7835 | 2024-09-16 | 2024-10-06 | 478 | 23 | 20 | Q1 |
| 8060 | 2025-07-15 | 2025-08-02 | 427 | 18 | 16 | Q1 |
| 7730 | 2026-04-30 | 2026-08-01 | 2221 | 13 | 5 | Q3 |
| 7005 | 2025-05-27 | 2025-08-14 | 1884 | 13 | 1 | Q3 |
| 7152 | 2025-02-12 | 2025-11-07 | 6437 | 13 | 9 | Q3 |
| 7589 | 2025-11-29 | 2026-01-13 | 1082 | 11 | 11 | Q1 |
| 8073 | 2026-04-03 | 2026-04-17 | 340 | 11 | 4 | Q1 |
| 7987 | 2025-10-17 | 2025-11-03 | 408 | 10 | 8 | Q1 |
| 7345 | 2025-12-25 | 2026-01-08 | 341 | 10 | 10 | Q3 |
| 7692 | 2025-02-10 | 2025-02-25 | 354 | 10 | 9 | Q3 |

Even the worst run (station 7835) had arrivals in only 20 of 478 hours (4%) and zero departures – the station looks effectively dead (a trickle of returns, no one able to take a bike out), not open.

## Recommendation
**Keep the 336h rule as is.**
- Hour-level exposure is tiny: un-flagging only the 2,446 hours with arrivals changes 0.18% of flagged hours (0.011% of all hours) – immaterial for modeling.
- The proposed refined rule "flag only if departures AND arrivals are both zero for 336h" (**VERIFIED computation**): flags 1,123,338 hours in 1,350 runs; it **un-flags 249,654 hours (18.2% of current flags)**. That is far more than the 2,446 arrival hours, because a single stray arrival splits a long dead stretch into pieces shorter than 336h. Those reinstated hours are mostly zero-departure stretches of days/weeks (stations with no way to rent), which would bring back the exact false zeros the flag was designed to remove. So the refined rule is worse, not better.
- Optional (not needed): a tolerant variant – allow ≤ a few isolated arrivals inside a run – would keep flags on the dead stretches; not tested here.

## Caveats
- Arrivals ≠ proof of open service (ASSUMED, see above); this check can only show flags are *not* removing many hours with visible activity.
- Winter vs non-winter and tier shares are all tiny, so differences between them are noise-level (counts of ~1–2k hours).

## Files
`summary.json`, `arrivals_by_season.csv`, `arrivals_by_tier.csv`, `arrivals_by_tier_season.csv`, `tier_definitions.csv`, `top10_flagged_runs_with_arrivals.csv`, `run_arrival_distribution.csv`, `run.log`.

**VERDICT: GREEN – only 0.178% (2,446 / 1,372,992) of 336h-flagged hours had an arrival, so the flag rule holds.**
