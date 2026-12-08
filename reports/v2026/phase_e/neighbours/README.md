# Do a station's neighbours help forecast it? (2026-12-03)

**Yes.** Adding what the nearby stations did last hour, and how many bikes arrived at the station
last hour, cuts the one-hour departures forecast's mistakes by **4–5%**, in every season tested.

The idea comes from the York thesis on Toronto Bike Share: a station's demand moves with the
stations around it. We tested it cheaply: no new model type, just new inputs for the existing
v2026 GBM (`src/v2026/neighbours.py`).

## In plain words

The model used to forecast each station from its own past alone. Now it also sees:

- **The neighbourhood:** rides that left the stations within 500 m and 1 km last hour, how many of
  them were open, and whether the area was busier or quieter than usual.
- **Bikes that just arrived:** more bikes docked last hour means more bikes to take this hour.
- **Whether the station itself was busier than usual.**

One station alone is noisy; ten together show what is really happening in the area. The biggest
gain is in hours when the area has gone quiet (11% fewer mistakes there): the old model kept
expecting the usual crowd.

## How we know

- **Tested on months the model never saw.** Eight two-month windows from Jan 2025 to Sep 2026,
  each model trained only on the months before (as if built back then).
- **A fair fight.** Every version learns from the same rows with the locked Phase C settings;
  only the inputs differ.
- **Not luck.** Each gain has a 95% range from re-sampling whole test days 2,000 times; none
  crosses zero.
- **Leakage checks.** Every new input comes from the hour before the forecast; 20.8M arrival counts
  match the existing tables exactly, and neighbour sums match hand counts.
- **A control for location.** Neighbour counts also tell the model where a station is. Location
  alone gives about 1%; the neighbour and arrival inputs give 3–4% on top.

## Results

Mistakes = mean absolute error, bikes per station-hour. Lower is better. Train = 1 in 5 past
rows (memory), except the last table.

| Test window | Today's model | + neighbours | + arrivals | + both, own ratio | + all and location |
|---|---|---|---|---|---|
| Winter 2025 | 0.316 | -1.3% | -0.8% | -2.4% | **-2.7%** |
| Spring 2025 | 0.663 | -1.7% | -1.4% | -3.7% | **-4.2%** |
| Summer 2025 | 0.943 | -1.1% | -1.8% | -3.4% | **-3.9%** |
| Fall 2025 | 0.456 | -1.5% | -1.3% | -3.2% | **-3.5%** |
| Winter 2026 | 0.276 | -2.2% | -0.9% | -3.2% | **-3.3%** |
| Spring 2026 | 0.509 | -2.0% | -1.8% | -3.8% | **-4.4%** |
| Early summer 2026 | 0.961 | -1.5% | -2.1% | -3.8% | **-4.4%** |
| Late summer 2026 (clean) | 0.949 | -1.9% | -2.1% | -4.1% | **-4.6%** |

Late summer 2026 is the only window the Phase C settings were never tuned near.

**What each part is worth** (late summer 2026, all inputs = -4.2%): dropping the whole-city inputs
costs 0.2 points (left out from here on); dropping the neighbours or the station's own ratio costs
about 0.9 each. The model leans most on last hour's arrivals, then the number of open neighbours.

**With more training data** (1 in 2 rows, late summer 2026): today's model barely moves
(0.949 to 0.948), and the gain grows to **-5.0%**. The old model was short of information, not data.

| Version | Mistakes | vs today |
|---|---|---|
| Today's model | 0.948 | |
| Live-ready (neighbour rides and counts, arrivals, location) | 0.908 | -4.2% |
| Everything (adds "usual for this hour" ratios) | 0.901 | -5.0% |

## Shipping it live

- **Live-ready version now:** its inputs (neighbours' rides last hour, open neighbours, arrivals,
  location) come from the same bike-count estimates the live job already makes.
- **The ratios later:** "usual for this hour" needs 4 weeks of history; the live system has days.
- **Caveat:** live rides are estimated from bike counts, so the live gain may be smaller than the
  backtest's. Measure it on the live track record after deploying.
- **Limit:** stations removed before Dec 2026 have no known location (about 5% of rides); they
  get no neighbour inputs.

## Reproduce

```
python -m src.v2026.neighbours build
python -m src.v2026.neighbours sweep --folds 2026_augsep
python -m src.v2026.neighbours folds --folds 2025_janfeb,2025_aprmay,2025_augsep,2025_novdec,2026_janfeb,2026_marapr,2026_junjul --variants geo,nb500_1000,arrivals,all_no_city,all_no_city_geo --name folds
python -m src.v2026.neighbours folds --folds 2026_augsep --variants live_ready,all_no_city_geo --train-every 2 --tag sample2 --name fulldata
```

Raw numbers: `sweep.csv`, `folds.csv`, `fulldata.csv`, `importance_2026_augsep_all.csv`.

## Shipped (2026-12-07)

Since 2026-12-08 the live model is this recipe on short-notice weather (`../rain/README.md`);
retrain it with `python -m src.v2026.rain_experiment final`.

The live-ready version is the live departures model (`models/v2026/gbm_full_poisson.joblib`; the
previous one is kept as `gbm_full_poisson_noneighbours.joblib`). It is trained the way the previous
one was, with some history hidden so it copes with a short live history (`src/v2026/robust_retrain.py`),
on 1 in 4 rows through Sep 2026 (`python -m src.v2026.neighbours final --train-every 4`; laptop memory).

Before shipping, the same training with and without the new inputs, scored on Aug-Sep 2026
(`python -m src.v2026.neighbours eval --train-every 4`, `retrain_eval.json`):

| History the model sees | Previous inputs | With neighbours | Change |
|---|---|---|---|
| Full | 0.952 | 0.912 | -4.2% |
| No week-ago data (live, first week) | 0.971 | 0.923 | -5.0% |
| One day only (live, first day) | 0.984 | 0.933 | -5.2% |

Totals stay within about 1% of what happened. The live job builds the inputs from the hour before
with `src/live/neighbours.py` (the same function the training build uses) and the newest
`station_information` locations. Measured on the laptop, it adds about 23 MB to the job's peak.

Check after a week: the live track record (`recent_score` in `forecast/latest.json`) against the
weeks before 2026-12-07.

## Live check (2026-12-08)

Old and new departures models run on the same 229 live hours (Nov 22 to Dec 8, with gaps), same
history and weather. Neither model trained on any of them. Truth is the rides estimated from bike
counts; weather is Open-Meteo's past hours, not the forecast the job saw.

| Hours | Old model | With neighbours | Change |
|---|---|---|---|
| All | 0.542 | 0.512 | -5.4% (95% range -7.0% to -3.9%) |
| 7 AM to 10 PM | 0.734 | 0.691 | -5.9% |
| Night | 0.245 | 0.237 | -3.3% |

- Better in 199 of 229 hours and on 11 of 12 days (the exception, Nov 29, has only 6 hours).
- **Open problem, both models:** they forecast too high on rainy days. Dec 4 (6.9 mm) was 36% high
  with neighbours (45% without), Dec 6 (2.9 mm) 39% high (50% without).
  Cause: `../../phase_c/weather_source/FINDINGS.md`, "Rain hours only".
- The VM's own last 24 hours: 0.478, against 0.576 for "same hour last week".
