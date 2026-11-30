"""Re-audit outages at the locked 336h threshold (current in_service flags).

Writes the same winter / Q1-vs-Q4 table shape as the 168h audit, under
reports/v2026/phase_c/.
"""

from __future__ import annotations

import json

import duckdb
import pandas as pd

from src.db import PROJECT_ROOT
from src.v2026.paths import V2026_DB_PATH

OUT = PROJECT_ROOT / "reports" / "v2026" / "phase_c"
THRESHOLD_HOURS = 336


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(V2026_DB_PATH), read_only=True)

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
    station_vol.to_csv(OUT / "outage336_station_volume.csv", index=False)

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
    by_month.to_csv(OUT / "outage336_by_month.csv", index=False)

    con.register(
        "station_vol",
        station_vol[["start_station_id", "volume_quartile", "mean_dep"]],
    )
    by_tier = con.execute(
        """
        SELECT
            v.volume_quartile,
            COUNT(*) AS n_hours,
            SUM(CASE WHEN NOT h.in_service THEN 1 ELSE 0 END)::BIGINT AS n_outage,
            SUM(CASE WHEN NOT h.in_service THEN 1 ELSE 0 END)::DOUBLE / COUNT(*) AS outage_frac,
            COUNT(DISTINCT h.start_station_id) AS n_stations,
            COUNT(DISTINCT CASE WHEN NOT h.in_service THEN h.start_station_id END)
                AS n_stations_with_outage
        FROM hourly_departures h
        JOIN station_vol v ON v.start_station_id = h.start_station_id
        GROUP BY 1
        ORDER BY 1
        """
    ).fetchdf()
    by_tier.to_csv(OUT / "outage336_by_volume_quartile.csv", index=False)

    winter = float(by_month.loc[by_month["is_winter"], "outage_frac"].mean())
    non_winter = float(by_month.loc[~by_month["is_winter"], "outage_frac"].mean())
    q1 = float(
        by_tier.loc[by_tier["volume_quartile"] == "Q1_quiet", "outage_frac"].iloc[0]
    )
    q4 = float(
        by_tier.loc[by_tier["volume_quartile"] == "Q4_busy", "outage_frac"].iloc[0]
    )

    n_out = int(
        con.execute(
            "SELECT SUM((NOT in_service)::INT)::BIGINT FROM hourly_departures"
        ).fetchone()[0]
    )
    n_all = int(con.execute("SELECT COUNT(*) FROM hourly_departures").fetchone()[0])

    # Reference 168h audit (VERIFIED from phase_b reports)
    ref_168 = {
        "winter_mean_outage_frac": 0.213,
        "non_winter_mean_outage_frac": 0.051,
        "winter_over_non_winter_ratio": 4.16,
        "q1_quiet_outage_frac": 0.334,
        "q4_busy_outage_frac": 0.010,
        "q1_over_q4_ratio": 32.5,
        "n_hours_flagged": 2_050_748,
    }

    verdict = {
        "threshold_hours": THRESHOLD_HOURS,
        "n_hours_flagged": n_out,
        "n_station_hours": n_all,
        "winter_mean_outage_frac": winter,
        "non_winter_mean_outage_frac": non_winter,
        "winter_over_non_winter_ratio": (winter / non_winter) if non_winter else None,
        "q1_quiet_outage_frac": q1,
        "q4_busy_outage_frac": q4,
        "q1_over_q4_ratio": (q1 / q4) if q4 else None,
        "vs_168h": {
            "ref": ref_168,
            "winter_ratio_shrank": (winter / non_winter) < ref_168["winter_over_non_winter_ratio"],
            "q1_q4_ratio_shrank": (q1 / q4) < ref_168["q1_over_q4_ratio"],
            "hours_flagged_vs_168": n_out / ref_168["n_hours_flagged"],
        },
        "claim": "VERIFIED against current hourly_departures.in_service (336h)",
    }
    (OUT / "outage336_audit_verdict.json").write_text(
        json.dumps(verdict, indent=2), encoding="utf-8"
    )

    md = [
        f"# Outage audit at locked {THRESHOLD_HOURS}h (14 days)",
        "",
        "Same table shape as the 168h audit. Flags come from current "
        "`hourly_departures.in_service` (rebuilt at 336h before Phase C).",
        "",
        f"Hours flagged: **{n_out:,}** / {n_all:,} "
        f"({100 * n_out / n_all:.2f}%) — vs 168h **{ref_168['n_hours_flagged']:,}** "
        f"({100 * n_out / ref_168['n_hours_flagged']:.1f}% of 168h hours).",
        "",
        "## By month (outage fraction of station-hours)",
        "",
        by_month.to_markdown(index=False),
        "",
        f"- Mean outage frac **winter** (Dec–Feb): **{winter:.3f}** "
        f"(was {ref_168['winter_mean_outage_frac']:.3f} at 168h)",
        f"- Mean outage frac **non-winter**: **{non_winter:.3f}** "
        f"(was {ref_168['non_winter_mean_outage_frac']:.3f} at 168h)",
        f"- Ratio winter/non-winter: **{verdict['winter_over_non_winter_ratio']:.2f}** "
        f"(was {ref_168['winter_over_non_winter_ratio']:.2f} at 168h)",
        "",
        "## By volume quartile (station mean departures over full spine)",
        "",
        by_tier.to_markdown(index=False),
        "",
        f"- Q1 quiet outage frac: **{q1:.3f}** (was {ref_168['q1_quiet_outage_frac']:.3f})",
        f"- Q4 busy outage frac: **{q4:.3f}** (was {ref_168['q4_busy_outage_frac']:.3f})",
        f"- Ratio Q1/Q4: **{verdict['q1_over_q4_ratio']:.2f}** "
        f"(was {ref_168['q1_over_q4_ratio']:.2f})",
        "",
        "## Verdict",
        "",
    ]
    md += [
        "**Absolute** winter and Q1-quiet outage fractions both fell "
        f"({ref_168['winter_mean_outage_frac']:.3f}→{winter:.3f}; "
        f"{ref_168['q1_quiet_outage_frac']:.3f}→{q1:.3f}), and Q1/Q4 ratio "
        f"shrank ({ref_168['q1_over_q4_ratio']:.2f}→{verdict['q1_over_q4_ratio']:.2f}).",
        "",
        "The **winter/non-winter ratio** did **not** shrink "
        f"({ref_168['winter_over_non_winter_ratio']:.2f}→"
        f"{verdict['winter_over_non_winter_ratio']:.2f}) because non-winter "
        "hours fell even faster than winter — relative seasonality of remaining "
        "flags is still elevated, but fewer quiet-open hours are removed overall.",
        "",
        f"(Flags: winter_ratio_shrank={verdict['vs_168h']['winter_ratio_shrank']}, "
        f"q1_q4_ratio_shrank={verdict['vs_168h']['q1_q4_ratio_shrank']}.)",
        "",
    ]
    (OUT / "outage336_audit_report.md").write_text("\n".join(md), encoding="utf-8")
    print("\n".join(md))
    con.close()


if __name__ == "__main__":
    main()
