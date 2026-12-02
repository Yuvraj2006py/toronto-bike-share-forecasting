# Availability check (poller history)

98,056 station-horizon cases over 31 hours (2026-11-30 06:00:00 to 2026-12-01 13:00:00).
Brier score: lower is better (0 = perfect, 0.25 = a coin flip on a 50/50 event).

## 15 minutes ahead

| Question | cases | happened | forecast | oracle rates | persistence | base rate |
|---|---|---|---|---|---|---|
| a bike (all) | 33,404 | 80.0% | 0.0254 | 0.0214 | 0.0314 | 0.1602 |
| a bike (starts with 1-3) | 10,014 | 94.8% | 0.0428 | 0.0389 | 0.0520 | 0.0713 |
| a free dock (all) | 33,404 | 94.3% | 0.0105 | 0.0087 | 0.0128 | 0.0542 |
| a dock (starts with 1-3 free) | 4,360 | 95.4% | 0.0393 | 0.0329 | 0.0456 | 0.0437 |

Calibration, chance of a bike (stations starting with 1-3 bikes):

| stated | happened | cases |
|---|---|---|
| 27% | 100% | 1 |
| 54% | 62% | 32 |
| 73% | 69% | 512 |
| 85% | 78% | 651 |
| 93% | 89% | 775 |
| 99% | 98% | 8,043 |

## 30 minutes ahead

| Question | cases | happened | forecast | oracle rates | persistence | base rate |
|---|---|---|---|---|---|---|
| a bike (all) | 33,403 | 80.1% | 0.0360 | 0.0250 | 0.0474 | 0.1593 |
| a bike (starts with 1-3) | 10,014 | 92.6% | 0.0587 | 0.0434 | 0.0736 | 0.0839 |
| a free dock (all) | 33,403 | 94.2% | 0.0150 | 0.0105 | 0.0187 | 0.0542 |
| a dock (starts with 1-3 free) | 4,360 | 93.6% | 0.0560 | 0.0399 | 0.0644 | 0.0603 |

Calibration, chance of a bike (stations starting with 1-3 bikes):

| stated | happened | cases |
|---|---|---|
| 15% | 100% | 1 |
| 35% | 67% | 6 |
| 53% | 62% | 114 |
| 72% | 68% | 899 |
| 86% | 81% | 937 |
| 93% | 90% | 857 |
| 99% | 98% | 7,200 |

## 60 minutes ahead

| Question | cases | happened | forecast | oracle rates | persistence | base rate |
|---|---|---|---|---|---|---|
| a bike (all) | 31,249 | 80.2% | 0.0508 | 0.0193 | 0.0689 | 0.1591 |
| a bike (starts with 1-3) | 9,364 | 89.6% | 0.0814 | 0.0320 | 0.1040 | 0.1021 |
| a free dock (all) | 31,249 | 94.3% | 0.0203 | 0.0086 | 0.0267 | 0.0536 |
| a dock (starts with 1-3 free) | 4,093 | 92.0% | 0.0702 | 0.0299 | 0.0801 | 0.0743 |

Calibration, chance of a bike (stations starting with 1-3 bikes):

| stated | happened | cases |
|---|---|---|
| 15% | 100% | 2 |
| 34% | 53% | 32 |
| 53% | 59% | 211 |
| 72% | 69% | 1,202 |
| 85% | 79% | 1,084 |
| 93% | 87% | 803 |
| 99% | 97% | 6,030 |

