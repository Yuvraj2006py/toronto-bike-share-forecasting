"""Outage hours by month + volume tier; stricter-threshold sensitivity."""

from __future__ import annotations

import json

import duckdb
import pandas as pd

from src.db import PROJECT_ROOT
from src.v2026.paths import V2026_DB_PATH

OUT = PROJECT_ROOT / "reports" / "v2026" / "phase_b"


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(V2026_DB_PATH), read_only=True)

    # Station mean departures (full spine) → quartile tiers
    station_vol = con.execute(
        """
        SELECT
            start_station_id,
            AVG(departures)::DOUBLE AS mean_dep,
            SUM(departures)::BIGINT AS sum_dep,
            COUNT(*) AS n_hours,
            SUM(CASE WHEN NOT in_service THEN 1 ELSE 0 END)::BIGINT AS n_outage_hours,
            SUM(CASE WHEN NOT in_service THEN 1 ELSE 0 END)::DOUBLE / COUNT(*) AS outage_frac
        FROM hourly_departures
        GROUP BY 1
        """
    ).fetchdf()
    qs = station_vol["mean_dep"].quantile([0.25, 0.5, 0.75])
    station_vol["volume_quartile"] = pd.cut(
        station_vol["mean_dep"],
        bins=[-0.01, qs[0.25], qs[0.5], qs[0.75], station_vol["mean_dep"].max() + 1],
        labels=["Q1_quiet", "Q2", "Q3", "Q4_busy"],
        include_lowest=True,
    )
    station_vol.to_csv(OUT / "station_volume_for_outage_audit.csv", index=False)

    # By month
    by_month = con.execute(
        """
        SELECT
            strftime(date_trunc('month', hour_ts), '%Y-%m') AS month,
            COUNT(*) AS n_hours,
            SUM(CASE WHEN NOT in_service THEN 1 ELSE 0 END)::BIGINT AS n_outage,
            SUM(CASE WHEN NOT in_service THEN 1 ELSE 0 END)::DOUBLE / COUNT(*) AS outage_frac,
            SUM(CASE WHEN NOT in_service THEN departures ELSE 0 END)::BIGINT AS departures_in_outage_rows
        FROM hourly_departures
        GROUP BY 1
        ORDER BY 1
        """
    ).fetchdf()
    by_month["is_winter"] = by_month["month"].str.endswith(("-12", "-01", "-02"))
    by_month.to_csv(OUT / "outage_by_month.csv", index=False)

    # Join tiers in DuckDB via register
    con.register("station_vol", station_vol[["start_station_id", "volume_quartile", "mean_dep"]])
    by_tier = con.execute(
        """
        SELECT
            v.volume_quartile,
            COUNT(*) AS n_hours,
            SUM(CASE WHEN NOT h.in_service THEN 1 ELSE 0 END)::BIGINT AS n_outage,
            SUM(CASE WHEN NOT h.in_service THEN 1 ELSE 0 END)::DOUBLE / COUNT(*) AS outage_frac,
            COUNT(DISTINCT h.start_station_id) AS n_stations,
            COUNT(DISTINCT CASE WHEN NOT h.in_service THEN h.start_station_id END) AS n_stations_with_outage
        FROM hourly_departures h
        JOIN station_vol v ON v.start_station_id = h.start_station_id
        GROUP BY 1
        ORDER BY 1
        """
    ).fetchdf()
    by_tier.to_csv(OUT / "outage_by_volume_quartile.csv", index=False)

    by_month_tier = con.execute(
        """
        SELECT
            strftime(date_trunc('month', h.hour_ts), '%Y-%m') AS month,
            v.volume_quartile,
            COUNT(*) AS n_hours,
            SUM(CASE WHEN NOT h.in_service THEN 1 ELSE 0 END)::BIGINT AS n_outage,
            SUM(CASE WHEN NOT h.in_service THEN 1 ELSE 0 END)::DOUBLE / COUNT(*) AS outage_frac
        FROM hourly_departures h
        JOIN station_vol v ON v.start_station_id = h.start_station_id
        GROUP BY 1, 2
        ORDER BY 1, 2
        """
    ).fetchdf()
    by_month_tier.to_csv(OUT / "outage_by_month_tier.csv", index=False)

    winter = by_month.loc[by_month["is_winter"], "outage_frac"].mean()
    non_winter = by_month.loc[~by_month["is_winter"], "outage_frac"].mean()
    q1 = float(by_tier.loc[by_tier["volume_quartile"] == "Q1_quiet", "outage_frac"].iloc[0])
    q4 = float(by_tier.loc[by_tier["volume_quartile"] == "Q4_busy", "outage_frac"].iloc[0])

    # Stricter threshold sensitivity: recompute run lengths and compare 168 vs 240/336
    print("Scanning stricter thresholds…")
    sens = con.execute(
        """
        WITH ordered AS (
            SELECT
                start_station_id, hour_ts, departures,
                CASE WHEN departures = 0 THEN 1 ELSE 0 END AS is_zero,
                LAG(CASE WHEN departures = 0 THEN 1 ELSE 0 END) OVER (
                    PARTITION BY start_station_id ORDER BY hour_ts
                ) AS prev_is_zero
            FROM hourly_departures
        ),
        marked AS (
            SELECT *, CASE WHEN is_zero=1 AND (prev_is_zero IS NULL OR prev_is_zero=0)
                THEN 1 ELSE 0 END AS run_start
            FROM ordered
        ),
        run_ids AS (
            SELECT *, SUM(run_start) OVER (
                PARTITION BY start_station_id ORDER BY hour_ts ROWS UNBOUNDED PRECEDING
            ) AS run_id
            FROM marked WHERE is_zero = 1
        ),
        runs AS (
            SELECT start_station_id, run_id, COUNT(*) AS run_hours
            FROM run_ids GROUP BY 1, 2
        )
        SELECT
            168 AS threshold_hours, COUNT(*) AS n_runs,
            COUNT(DISTINCT start_station_id) AS n_stations,
            SUM(run_hours) AS n_hours
        FROM runs WHERE run_hours >= 168
        UNION ALL
        SELECT 240, COUNT(*), COUNT(DISTINCT start_station_id), SUM(run_hours)
        FROM runs WHERE run_hours >= 240
        UNION ALL
        SELECT 336, COUNT(*), COUNT(DISTINCT start_station_id), SUM(run_hours)
        FROM runs WHERE run_hours >= 336
        ORDER BY 1
        """
    ).fetchdf()
    sens["hours_vs_168"] = sens["n_hours"] / sens.loc[sens["threshold_hours"] == 168, "n_hours"].iloc[0]
    sens.to_csv(OUT / "outage_threshold_sensitivity.csv", index=False)

    # dst_ok vs score_ok confirmation
    dst = con.execute(
        """
        SELECT
            SUM(CASE WHEN NOT dst_ok THEN 1 ELSE 0 END)::BIGINT AS n_dst_false,
            SUM(CASE WHEN NOT dst_ok AND score_ok THEN 1 ELSE 0 END)::BIGINT AS n_dst_false_but_score_ok,
            SUM(CASE WHEN NOT dst_ok AND NOT score_ok THEN 1 ELSE 0 END)::BIGINT AS n_dst_false_and_excluded,
            SUM(CASE WHEN score_ok THEN 1 ELSE 0 END)::BIGINT AS n_score_ok
        FROM features_v2026
        """
    ).fetchdf().iloc[0].to_dict()

    verdict = {
        "winter_mean_outage_frac": float(winter),
        "non_winter_mean_outage_frac": float(non_winter),
        "winter_over_non_winter_ratio": float(winter / non_winter) if non_winter else None,
        "q1_quiet_outage_frac": q1,
        "q4_busy_outage_frac": q4,
        "q1_over_q4_ratio": float(q1 / q4) if q4 else None,
        "looks_like_quiet_open_over_removal": bool(q1 > 2 * q4 or winter > 1.5 * non_winter),
        "proposed_stricter_hours_if_needed": 336,
        "dst_check": {k: int(v) for k, v in dst.items()},
        "dst_ok_false_excluded_from_score_ok": int(dst["n_dst_false_but_score_ok"]) == 0,
    }
    (OUT / "outage_audit_verdict.json").write_text(json.dumps(verdict, indent=2), encoding="utf-8")

    md = [
        "# Outage audit — month × volume quartile",
        "",
        "## By month (outage fraction of station-hours)",
        "",
        by_month.to_markdown(index=False),
        "",
        f"- Mean outage frac **winter** (Dec–Feb): **{winter:.3f}**",
        f"- Mean outage frac **non-winter**: **{non_winter:.3f}**",
        f"- Ratio winter/non-winter: **{verdict['winter_over_non_winter_ratio']:.2f}**",
        "",
        "## By volume quartile (station mean departures over full spine)",
        "",
        by_tier.to_markdown(index=False),
        "",
        f"- Q1 quiet outage frac: **{q1:.3f}**",
        f"- Q4 busy outage frac: **{q4:.3f}**",
        f"- Ratio Q1/Q4: **{verdict['q1_over_q4_ratio']:.2f}**",
        "",
        "## Threshold sensitivity",
        "",
        sens.to_markdown(index=False),
        "",
        "## Verdict",
        "",
    ]
    if verdict["looks_like_quiet_open_over_removal"]:
        md += [
            "**Yes — quiet/winter hours look disproportionately flagged.**",
            "Propose tightening from 168h → **336h (14 days)** before Phase C scoring,",
            "or keep 168h but treat the bias as a known limitation in findings.",
            "",
        ]
    else:
        md += [
            "Winter and quiet quartiles are elevated but the 168h rule still mainly hits",
            "extreme multi-week zero runs rather than ordinary quiet nights.",
            "",
        ]
    md += [
        "## DST confirmation (`features_v2026`)",
        "",
        f"- `dst_ok=FALSE` rows: **{int(dst['n_dst_false']):,}**",
        f"- of which also `score_ok=TRUE`: **{int(dst['n_dst_false_but_score_ok']):,}** "
        f"(must be 0)",
        f"- Excluded as required: **{verdict['dst_ok_false_excluded_from_score_ok']}**",
        "",
    ]
    (OUT / "outage_audit_report.md").write_text("\n".join(md), encoding="utf-8")
    print("\n".join(md))
    con.close()


if __name__ == "__main__":
    main()
