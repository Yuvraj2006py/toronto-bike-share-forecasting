# Outage threshold decision (before Phase C)

## Finding (VERIFIED)

At **168h (7 days)**:

| Slice | Outage fraction of station-hours |
|-------|----------------------------------:|
| Winter (Dec–Feb) mean | **0.213** |
| Non-winter mean | **0.051** |
| Ratio | **4.16×** |
| Q1 quiet stations | **0.334** |
| Q4 busy stations | **0.010** |
| Ratio Q1/Q4 | **32.5×** |

Departures inside flagged outage rows were **0** by construction (zero-run detector). The pattern still indicates the 7-day rule is removing long **quiet-but-likely-open** winter stretches at low-volume stations, not only true multi-week closures.

## Sensitivity (VERIFIED)

| Threshold | Runs | Stations | Hours flagged | vs 168h hours |
|----------:|-----:|---------:|--------------:|--------------:|
| 168h (7d) | 4,557 | 638 | 2,050,748 | 100% |
| 240h (10d) | 2,772 | 553 | 1,694,460 | 83% |
| **336h (14d)** | **1,635** | **485** | **1,372,990** | **67%** |

## Decision for Phase C

**Tighten to 336 hours (14 days).** Re-flag `in_service`, rebuild `features_v2026` / `score_ok`, then train. Keeps the closed-station philosophy while cutting ~⅓ of the hours the 7-day rule removed—mostly the winter/quiet over-removal band.
