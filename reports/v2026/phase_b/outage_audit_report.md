# Outage audit — month × volume quartile

## By month (outage fraction of station-hours)

| month   |   n_hours |   n_outage |   outage_frac |   departures_in_outage_rows | is_winter   |
|:--------|----------:|-----------:|--------------:|----------------------------:|:------------|
| 2024-01 |    548511 |      44903 |     0.0818634 |                           0 | True        |
| 2024-02 |    547576 |      38635 |     0.0705564 |                           0 | True        |
| 2024-03 |    589432 |      33290 |     0.0564781 |                           0 | False       |
| 2024-04 |    573179 |      16712 |     0.0291567 |                           0 | False       |
| 2024-05 |    594816 |       9157 |     0.0153947 |                           0 | False       |
| 2024-06 |    580256 |       8423 |     0.014516  |                           0 | False       |
| 2024-07 |    611029 |       7861 |     0.0128652 |                           0 | False       |
| 2024-08 |    622425 |      10810 |     0.0173676 |                           0 | False       |
| 2024-09 |    613969 |      15620 |     0.025441  |                           0 | False       |
| 2024-10 |    638870 |      21694 |     0.0339568 |                           0 | False       |
| 2024-11 |    619863 |      39141 |     0.0631446 |                           0 | False       |
| 2024-12 |    645323 |      93045 |     0.144184  |                           0 | True        |
| 2025-01 |    647139 |     107180 |     0.165621  |                           0 | True        |
| 2025-02 |    586789 |     164582 |     0.280479  |                           0 | True        |
| 2025-03 |    653531 |      66986 |     0.102499  |                           0 | False       |
| 2025-04 |    638143 |      31072 |     0.0486913 |                           0 | False       |
| 2025-05 |    664865 |      30954 |     0.0465568 |                           0 | False       |
| 2025-06 |    658970 |      16880 |     0.0256157 |                           0 | False       |
| 2025-07 |    700111 |      16908 |     0.0241505 |                           0 | False       |
| 2025-08 |    722118 |      21948 |     0.0303939 |                           0 | False       |
| 2025-09 |    715824 |      25101 |     0.0350659 |                           0 | False       |
| 2025-10 |    742487 |      47472 |     0.0639365 |                           0 | False       |
| 2025-11 |    723854 |      99134 |     0.136953  |                           0 | False       |
| 2025-12 |    752717 |     201770 |     0.268056  |                           0 | True        |
| 2026-01 |    754596 |     259450 |     0.343826  |                           0 | True        |
| 2026-02 |    683089 |     239683 |     0.350881  |                           0 | True        |
| 2026-03 |    762083 |     147761 |     0.193891  |                           0 | False       |
| 2026-04 |    749137 |      65820 |     0.0878611 |                           0 | False       |
| 2026-05 |    776260 |      39164 |     0.0504522 |                           0 | False       |
| 2026-06 |    755699 |      27690 |     0.0366416 |                           0 | False       |
| 2026-07 |    786008 |      36897 |     0.0469423 |                           0 | False       |
| 2026-08 |    790766 |      35876 |     0.0453687 |                           0 | False       |
| 2026-09 |    769742 |      29129 |     0.0378425 |                           0 | False       |

- Mean outage frac **winter** (Dec–Feb): **0.213**
- Mean outage frac **non-winter**: **0.051**
- Ratio winter/non-winter: **4.16**

## By volume quartile (station mean departures over full spine)

| volume_quartile   |   n_hours |   n_outage |   outage_frac |   n_stations |   n_stations_with_outage |
|:------------------|----------:|-----------:|--------------:|-------------:|-------------------------:|
| Q1_quiet          |   4309869 |    1438953 |     0.333874  |          286 |                      269 |
| Q2                |   5908558 |     433596 |     0.0733844 |          286 |                      239 |
| Q3                |   6065720 |     117230 |     0.0193266 |          285 |                       96 |
| Q4_busy           |   5935030 |      60969 |     0.0102727 |          286 |                       34 |

- Q1 quiet outage frac: **0.334**
- Q4 busy outage frac: **0.010**
- Ratio Q1/Q4: **32.50**

## Threshold sensitivity

|   threshold_hours |   n_runs |   n_stations |     n_hours |   hours_vs_168 |
|------------------:|---------:|-------------:|------------:|---------------:|
|               168 |     4557 |          638 | 2.05075e+06 |       1        |
|               240 |     2772 |          553 | 1.69446e+06 |       0.826263 |
|               336 |     1635 |          485 | 1.37299e+06 |       0.669508 |

## Verdict

**Yes — quiet/winter hours look disproportionately flagged.**
Propose tightening from 168h → **336h (14 days)** before Phase C scoring,
or keep 168h but treat the bias as a known limitation in findings.

## DST confirmation (`features_v2026`)

- `dst_ok=FALSE` rows: **1,861**
- of which also `score_ok=TRUE`: **0** (must be 0)
- Excluded as required: **True**
