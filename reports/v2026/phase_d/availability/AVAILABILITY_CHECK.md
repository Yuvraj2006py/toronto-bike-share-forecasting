# Availability check (poller history)

91,600 station-horizon cases over 29 hours (2026-11-30 06:00:00 to 2026-12-01 11:00:00).
Brier score: lower is better (0 = perfect, 0.25 = a coin flip on a 50/50 event).

## 15 minutes ahead

| Question | cases | happened | forecast | oracle rates | persistence | base rate |
|---|---|---|---|---|---|---|
| a bike (all) | 31,252 | 80.3% | 0.0244 | 0.0207 | 0.0301 | 0.1582 |
| a bike (starts with 1-3) | 9,373 | 94.9% | 0.0422 | 0.0376 | 0.0513 | 0.0699 |
| a free dock (all) | 31,252 | 94.2% | 0.0100 | 0.0084 | 0.0120 | 0.0542 |
| a dock (starts with 1-3 free) | 4,086 | 95.9% | 0.0355 | 0.0311 | 0.0406 | 0.0393 |

Calibration, chance of a bike (stations starting with 1-3 bikes):

| stated | happened | cases |
|---|---|---|
| 27% | 100% | 1 |
| 54% | 60% | 30 |
| 73% | 68% | 458 |
| 85% | 78% | 584 |
| 93% | 89% | 701 |
| 99% | 98% | 7,599 |

## 30 minutes ahead

| Question | cases | happened | forecast | oracle rates | persistence | base rate |
|---|---|---|---|---|---|---|
| a bike (all) | 31,251 | 80.4% | 0.0347 | 0.0242 | 0.0453 | 0.1575 |
| a bike (starts with 1-3) | 9,373 | 92.8% | 0.0575 | 0.0423 | 0.0720 | 0.0822 |
| a free dock (all) | 31,251 | 94.2% | 0.0146 | 0.0102 | 0.0182 | 0.0543 |
| a dock (starts with 1-3 free) | 4,086 | 94.0% | 0.0530 | 0.0379 | 0.0602 | 0.0566 |

Calibration, chance of a bike (stations starting with 1-3 bikes):

| stated | happened | cases |
|---|---|---|
| 15% | 100% | 1 |
| 35% | 67% | 6 |
| 53% | 62% | 109 |
| 72% | 68% | 802 |
| 86% | 81% | 842 |
| 93% | 90% | 795 |
| 99% | 98% | 6,818 |

## 60 minutes ahead

| Question | cases | happened | forecast | oracle rates | persistence | base rate |
|---|---|---|---|---|---|---|
| a bike (all) | 29,097 | 80.6% | 0.0497 | 0.0187 | 0.0673 | 0.1563 |
| a bike (starts with 1-3) | 8,739 | 89.9% | 0.0799 | 0.0311 | 0.1014 | 0.0997 |
| a free dock (all) | 29,097 | 94.3% | 0.0204 | 0.0086 | 0.0264 | 0.0541 |
| a dock (starts with 1-3 free) | 3,837 | 92.1% | 0.0699 | 0.0296 | 0.0790 | 0.0732 |

Calibration, chance of a bike (stations starting with 1-3 bikes):

| stated | happened | cases |
|---|---|---|
| 15% | 100% | 2 |
| 34% | 53% | 32 |
| 53% | 59% | 199 |
| 72% | 70% | 1,060 |
| 85% | 79% | 990 |
| 93% | 86% | 735 |
| 99% | 97% | 5,721 |

## What this says

Method: `src/live/availability.py`. Each station's bike count is a birth–death chain on
0..(bikes + free docks): departures and arrivals arrive as Poisson streams at this hour's
forecast rates, and the count can't go below 0 or above the free docks. The chance of a bike
(or a dock) at 15/30/60 minutes is exact for that chain (matrix exponential).

- **It beats "it'll look like it does now"** at every horizon, by 19–26% on Brier score
  (60 min, a bike: 0.0497 vs 0.0673). Against the base rate it's 3× better. For stations
  starting with 1–3 bikes, the hard cases, it's 0.080 vs 0.101 at 60 minutes.
- **The chain itself is sound; the rates are the weak part.** With that hour's own estimated
  departures and arrivals as rates ("oracle"), Brier at 60 min drops to 0.0187. Most of the gap
  is station-level rate error from the warm-up (no `lag_168h` yet). A citywide rescaling of the
  rates by the last 24 h's shortfall (×1.49 departures, ×1.45 arrivals) changed Brier by under
  0.0003, so it isn't used: the error is about which stations are busy, not the overall level.
- **Calibration:** good in the 70–99% range (stated 72% → 70% happened; 99% → 97%), slightly
  optimistic in between (85% → 79%). Low stated chances come true more often than stated
  (34% → 53%), probably because rebalancing trucks refill nearly empty stations; the chain has no
  trucks.
- **Caveats:** only ~29 hours of history, all in the warm-up week, all at winter volumes; cases
  overlap (the same station every hour), so the numbers are indicative, not final.
  Rerun weekly: `python -m src.live.availability_check`.

Next: show it to riders (station panel and map colouring), then the operator view.
