"""TASK 1: do 336h in_service=FALSE flags remove hours when stations received arrivals?
Read-only DuckDB. Writes only into this folder. Uses SQL aggregation (no full pandas load)."""
import json
from pathlib import Path
import duckdb

OUT = Path(__file__).parent
DB = 'data/processed/v2026/bikeshare_v2026.duckdb'
c = duckdb.connect(DB, read_only=True)
c.execute("SET threads=4")

# 1) Station tier (quartiles of mean departures over full spine)
c.execute("""
CREATE TEMP TABLE st AS
SELECT start_station_id sid, avg(departures) mean_dep,
       ntile(4) OVER (ORDER BY avg(departures)) q
FROM hourly_departures GROUP BY 1
""")

# 2) Hourly arrivals per station (end_station_id), from trips_clean
c.execute("""
CREATE TEMP TABLE arr AS
SELECT end_station_id sid, date_trunc('hour', end_time) hour_ts, count(*) arrivals
FROM trips_clean WHERE end_station_id IS NOT NULL GROUP BY 1,2
""")

# 3) Flagged hours with arrivals; runs = consecutive in_service=FALSE rows per station
c.execute("""
CREATE TEMP TABLE fh AS
SELECT h.start_station_id sid, h.hour_ts, h.departures, h.dst_ok,
       row_number() OVER (PARTITION BY h.start_station_id ORDER BY h.hour_ts) rn,
       coalesce(a.arrivals,0) arrivals
FROM hourly_departures h
LEFT JOIN arr a ON a.sid=h.start_station_id AND a.hour_ts=h.hour_ts
""")
c.execute("""
CREATE TEMP TABLE flagged AS
SELECT f.*, f.rn - row_number() OVER (PARTITION BY f.sid ORDER BY f.hour_ts) AS grp
FROM (SELECT f.*, h.in_service FROM fh f JOIN hourly_departures h
      ON h.start_station_id=f.sid AND h.hour_ts=f.hour_ts) f
WHERE NOT in_service
""")

sanity = c.execute("""
SELECT count(*) n_flagged, sum(departures) dep_in_flagged, sum(arrivals) arr_in_flagged,
       sum((arrivals>0)::INT) hrs_with_arr FROM flagged""").fetchone()
tot_hours = c.execute("select count(*) from hourly_departures").fetchone()[0]
n_inserv_false_is_null = c.execute("select count(*) from hourly_departures where in_service is null").fetchone()[0]

# Run table
c.execute("""
CREATE TEMP TABLE runs AS
SELECT sid, grp, min(hour_ts) run_start, max(hour_ts) run_end, count(*) run_hours,
       sum(arrivals) arrivals, sum((arrivals>0)::INT) hours_with_arr,
       sum(departures) departures
FROM flagged GROUP BY 1,2
""")
run_summary = c.execute("""
SELECT count(*) n_runs, min(run_hours) min_len, sum((arrivals>0)::INT) runs_with_arr,
       sum(run_hours) hrs, sum(departures) deps
FROM runs""").fetchone()

def q(sql):
    return c.execute(sql).df()

# Winter vs non-winter (hour-level share)
by_season = q("""
SELECT CASE WHEN month(hour_ts) IN (12,1,2) THEN 'winter(Dec-Feb)' ELSE 'non-winter' END season,
       count(*) flagged_hours, sum((arrivals>0)::INT) hours_with_arrival,
       round(100.0*sum((arrivals>0)::INT)/count(*),3) pct_hours_with_arrival,
       sum(arrivals) total_arrivals
FROM flagged GROUP BY 1 ORDER BY 1""")
by_tier = q("""
SELECT 'Q'||s.q tier, count(*) flagged_hours, sum((arrivals>0)::INT) hours_with_arrival,
       round(100.0*sum((arrivals>0)::INT)/count(*),3) pct_hours_with_arrival,
       sum(arrivals) total_arrivals, count(DISTINCT f.sid) n_stations
FROM flagged f JOIN st s ON s.sid=f.sid GROUP BY 1 ORDER BY 1""")
by_tier_season = q("""
SELECT 'Q'||s.q tier, CASE WHEN month(hour_ts) IN (12,1,2) THEN 'winter' ELSE 'non-winter' END season,
       count(*) flagged_hours, sum((arrivals>0)::INT) hours_with_arrival,
       round(100.0*sum((arrivals>0)::INT)/count(*),3) pct
FROM flagged f JOIN st s ON s.sid=f.sid GROUP BY 1,2 ORDER BY 1,2""")
tier_def = q("select 'Q'||q tier, count(*) n_st, round(min(mean_dep),4) min_mean, round(max(mean_dep),4) max_mean from st group by 1 order by 1")

top_runs = q("""
SELECT r.sid station_id, r.run_start, r.run_end, r.run_hours, r.arrivals arrivals_in_run,
       r.hours_with_arr, round(100.0*r.hours_with_arr/r.run_hours,2) pct_hours_with_arr,
       'Q'||s.q tier
FROM runs r JOIN st s ON s.sid=r.sid
ORDER BY r.arrivals DESC LIMIT 10""")

# run-level distribution
run_dist = q("""
SELECT CASE WHEN arrivals=0 THEN '0 arrivals' WHEN arrivals<=5 THEN '1-5'
            WHEN arrivals<=50 THEN '6-50' ELSE '>50' END bucket,
       count(*) n_runs, sum(run_hours) n_hours
FROM runs GROUP BY 1 ORDER BY min(arrivals)""")

# 4) Refined rule: flag only runs of >=336 consecutive hours with departures=0 AND arrivals=0.
c.execute("""
CREATE TEMP TABLE zz AS
SELECT sid, hour_ts, arrivals, departures, in_service,
       row_number() OVER (PARTITION BY sid ORDER BY hour_ts) rn,
       (departures=0 AND arrivals=0) both0
FROM fh f JOIN (SELECT start_station_id s2, hour_ts h2, in_service FROM hourly_departures) x
  ON x.s2=f.sid AND x.h2=f.hour_ts
""")
c.execute("""
CREATE TEMP TABLE zr AS
SELECT sid, count(*) len, min(hour_ts) s, max(hour_ts) e FROM (
  SELECT *, rn - row_number() OVER (PARTITION BY sid ORDER BY hour_ts) g FROM zz WHERE both0)
GROUP BY sid, g HAVING count(*)>=336
""")
refined = c.execute("""
SELECT (SELECT coalesce(sum(len),0) FROM zr) refined_flag_hours,
       (SELECT count(*) FROM zr) refined_runs
""").fetchone()
# Overlap check: hours flagged by refined rule vs current
overlap = c.execute("""
SELECT count(*) FROM zz z JOIN zr r ON r.sid=z.sid AND z.hour_ts BETWEEN r.s AND r.e
WHERE NOT z.in_service""").fetchone()[0]
refined_not_in_current = c.execute("""
SELECT count(*) FROM zz z JOIN zr r ON r.sid=z.sid AND z.hour_ts BETWEEN r.s AND r.e
WHERE z.in_service""").fetchone()[0]

# Also a conservative 'trim' variant: keep flag only in hours without arrivals (hour-level un-flag)
unflag_hours = sanity[3]

by_season.to_csv(OUT / 'arrivals_by_season.csv', index=False)
by_tier.to_csv(OUT / 'arrivals_by_tier.csv', index=False)
by_tier_season.to_csv(OUT / 'arrivals_by_tier_season.csv', index=False)
tier_def.to_csv(OUT / 'tier_definitions.csv', index=False)
top_runs.to_csv(OUT / 'top10_flagged_runs_with_arrivals.csv', index=False)
run_dist.to_csv(OUT / 'run_arrival_distribution.csv', index=False)
summary = dict(
    total_station_hours=tot_hours, in_service_null_rows=n_inserv_false_is_null,
    flagged_hours=sanity[0], departures_in_flagged=int(sanity[1]),
    arrivals_in_flagged=int(sanity[2]), flagged_hours_with_arrival=int(sanity[3]),
    pct_flagged_hours_with_arrival=round(100 * sanity[3] / sanity[0], 4),
    n_runs=run_summary[0], min_run_len=run_summary[1], runs_with_any_arrival=int(run_summary[2]),
    refined_both_zero_flag_hours=int(refined[0]), refined_runs=int(refined[1]),
    refined_hours_overlapping_current_flag=int(overlap),
    refined_hours_not_currently_flagged=int(refined_not_in_current),
    hours_reinstated_by_refined_rule=int(sanity[0] - overlap),
    hours_reinstated_by_hour_level_unflag=int(unflag_hours))
(OUT / 'summary.json').write_text(json.dumps(summary, indent=2, default=str))
for n, d in [('season', by_season), ('tier', by_tier), ('tier_season', by_tier_season),
             ('tier_def', tier_def), ('top10', top_runs), ('run_dist', run_dist)]:
    print('==', n); print(d.to_string())
print(json.dumps(summary, indent=2, default=str))
