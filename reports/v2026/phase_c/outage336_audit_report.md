# Outage audit at locked 336h (14 days)

Same table shape as the 168h audit. Flags come from current `hourly_departures.in_service` (rebuilt at 336h before Phase C).

Hours flagged: **1,372,992** / 22,219,177 (6.18%) — vs 168h **2,050,748** (67.0% of 168h hours).

## By month (outage fraction of station-hours)

| month   |   n_hours |   n_outage |   outage_frac |   departures_in_outage_rows | is_winter   |
|:--------|----------:|-----------:|--------------:|----------------------------:|:------------|
| 2024-01 |    548511 |      24604 |    0.044856   |                           0 | True        |
| 2024-02 |    547576 |      17061 |    0.0311573  |                           0 | True        |
| 2024-03 |    589432 |      12049 |    0.0204417  |                           0 | False       |
| 2024-04 |    573179 |       9607 |    0.0167609  |                           0 | False       |
| 2024-05 |    594816 |       5934 |    0.00997619 |                           0 | False       |
| 2024-06 |    580256 |       4125 |    0.00710893 |                           0 | False       |
| 2024-07 |    611029 |       5147 |    0.0084235  |                           0 | False       |
| 2024-08 |    622425 |       7973 |    0.0128096  |                           0 | False       |
| 2024-09 |    613969 |      10713 |    0.0174488  |                           0 | False       |
| 2024-10 |    638870 |      11068 |    0.0173243  |                           0 | False       |
| 2024-11 |    619863 |      23379 |    0.0377164  |                           0 | False       |
| 2024-12 |    645323 |      56100 |    0.0869332  |                           0 | True        |
| 2025-01 |    647139 |      74181 |    0.114629   |                           0 | True        |
| 2025-02 |    586789 |     114512 |    0.19515    |                           0 | True        |
| 2025-03 |    653531 |      42906 |    0.0656526  |                           0 | False       |
| 2025-04 |    638143 |      15403 |    0.0241372  |                           0 | False       |
| 2025-05 |    664865 |      16737 |    0.0251735  |                           0 | False       |
| 2025-06 |    658970 |      12462 |    0.0189113  |                           0 | False       |
| 2025-07 |    700111 |      12683 |    0.0181157  |                           0 | False       |
| 2025-08 |    722118 |      16404 |    0.0227165  |                           0 | False       |
| 2025-09 |    715824 |      16621 |    0.0232194  |                           0 | False       |
| 2025-10 |    742487 |      29075 |    0.0391589  |                           0 | False       |
| 2025-11 |    723854 |      68719 |    0.0949349  |                           0 | False       |
| 2025-12 |    752717 |     147908 |    0.196499   |                           0 | True        |
| 2026-01 |    754596 |     209125 |    0.277135   |                           0 | True        |
| 2026-02 |    683089 |     196503 |    0.287668   |                           0 | True        |
| 2026-03 |    762083 |     101492 |    0.133177   |                           0 | False       |
| 2026-04 |    749137 |      32631 |    0.0435581  |                           0 | False       |
| 2026-05 |    776260 |      19684 |    0.0253575  |                           0 | False       |
| 2026-06 |    755699 |      12068 |    0.0159693  |                           0 | False       |
| 2026-07 |    786008 |      18669 |    0.0237517  |                           0 | False       |
| 2026-08 |    790766 |      18793 |    0.0237656  |                           0 | False       |
| 2026-09 |    769742 |       8656 |    0.0112453  |                           0 | False       |

- Mean outage frac **winter** (Dec–Feb): **0.154** (was 0.213 at 168h)
- Mean outage frac **non-winter**: **0.030** (was 0.051 at 168h)
- Ratio winter/non-winter: **5.10** (was 4.16 at 168h)

## By volume quartile (station mean departures over full spine)

| volume_quartile   |   n_hours |   n_outage |   outage_frac |   n_stations |   n_stations_with_outage |
|:------------------|----------:|-----------:|--------------:|-------------:|-------------------------:|
| Q1_quiet          |   4309869 |     973348 |    0.225842   |          286 |                      254 |
| Q2                |   5908558 |     254367 |    0.0430506  |          286 |                      170 |
| Q3                |   6065720 |      89846 |    0.0148121  |          285 |                       44 |
| Q4_busy           |   5935030 |      55431 |    0.00933963 |          286 |                       17 |

- Q1 quiet outage frac: **0.226** (was 0.334)
- Q4 busy outage frac: **0.009** (was 0.010)
- Ratio Q1/Q4: **24.18** (was 32.50)

## Verdict

**Absolute** winter and Q1-quiet outage fractions both fell (0.213→0.154; 0.334→0.226), and Q1/Q4 ratio shrank (32.50→24.18).

The **winter/non-winter ratio** did **not** shrink (4.16→5.10) because non-winter hours fell even faster than winter — relative seasonality of remaining flags is still elevated, but fewer quiet-open hours are removed overall.

(Flags: winter_ratio_shrank=False, q1_q4_ratio_shrank=True.)
