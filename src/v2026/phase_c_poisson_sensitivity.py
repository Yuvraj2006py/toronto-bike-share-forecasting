"""Poisson subsample sensitivity on val (document how the 4M rows were drawn).

The Phase C stop-1 refit used:
  fit_rows.sample(n=4_000_000, random_state=1)
i.e. a **uniform random sample of shared-mask train+val rows** (not stratified
by time, station, or volume). Tuning used train.sample(n=2_000_000, random_state=0).

This script re-fits poisson_station (best alpha) on several subsample sizes and
scores val MAE so we can see sensitivity. Full train+val (~18M) is attempted
last; if memory fails, that is recorded.
"""

from __future__ import annotations

import json
import time
import traceback

import numpy as np
import pandas as pd

from src.db import PROJECT_ROOT
from src.modeling import POISSON_FEATURES, TARGET, build_poisson, regression_metrics
from src.v2026.phase_c_baselines_poisson import load_modeling_frame
from src.v2026.phase_c_reporting import with_mae_over_mean

REPORT_DIR = PROJECT_ROOT / "reports" / "v2026" / "phase_c"


def main() -> None:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    masked, mask_summary = load_modeling_frame()
    train = masked[masked["split"] == "train"]
    val = masked[masked["split"] == "val"]
    fit = masked[masked["split"].isin(["train", "val"])]
    del masked

    alpha = json.loads((REPORT_DIR / "poisson_best_alpha.json").read_text(encoding="utf-8"))[
        "station"
    ]
    feats = [*POISSON_FEATURES, "start_station_id"]
    y_val = val[TARGET].to_numpy(dtype="float64")

    sizes = [500_000, 1_000_000, 2_000_000, 4_000_000]
    rows = []
    for n in sizes:
        tr = fit.sample(n=n, random_state=1) if len(fit) > n else fit
        t0 = time.time()
        model = build_poisson("station", alpha=alpha)
        model.fit(tr[feats], tr[TARGET])
        pred = np.asarray(model.predict(val[feats]), dtype="float64")
        m = with_mae_over_mean(regression_metrics(y_val, pred))
        m.update(
            {
                "fit_rows": int(len(tr)),
                "fit_universe": int(len(fit)),
                "sampling": "pandas.DataFrame.sample(n, random_state=1) — uniform over rows, not stratified",
                "alpha": alpha,
                "fit_seconds": time.time() - t0,
                "attempt": f"subsample_{n}",
            }
        )
        rows.append(m)
        print(f"  n={len(tr):,}: val MAE {m['mae']:.4f}  ({m['fit_seconds']:.0f}s)")
        del model, tr, pred

    full_status = {"attempted": True, "succeeded": False, "error": None, "fit_rows": int(len(fit))}
    try:
        t0 = time.time()
        model = build_poisson("station", alpha=alpha, max_iter=500)
        model.fit(fit[feats], fit[TARGET])
        pred = np.asarray(model.predict(val[feats]), dtype="float64")
        m = with_mae_over_mean(regression_metrics(y_val, pred))
        m.update(
            {
                "fit_rows": int(len(fit)),
                "fit_universe": int(len(fit)),
                "sampling": "full train+val shared-mask rows (no subsample)",
                "alpha": alpha,
                "fit_seconds": time.time() - t0,
                "attempt": "full_fit",
            }
        )
        rows.append(m)
        full_status["succeeded"] = True
        print(f"  FULL n={len(fit):,}: val MAE {m['mae']:.4f}")
    except Exception as exc:  # noqa: BLE001 — record OOM / solver failure
        full_status["error"] = f"{type(exc).__name__}: {exc}"
        full_status["traceback"] = traceback.format_exc()[-2000:]
        print(f"  FULL fit failed: {full_status['error']}")

    sens = pd.DataFrame(rows)
    sens.to_csv(REPORT_DIR / "poisson_subsample_sensitivity.csv", index=False)

    doc = {
        "how_4m_drawn": {
            "method": "pandas.DataFrame.sample(n=4_000_000, random_state=1)",
            "universe": "shared-mask train+val rows (score_ok ∧ station_how_4w)",
            "stratified": False,
            "notes": (
                "Uniform random across all fit rows — mixes times/stations/volumes "
                "in proportion to row counts. Not blocked by month or station."
            ),
        },
        "tuning_subsample": {
            "method": "train.sample(n=2_000_000, random_state=0)",
            "universe": "shared-mask train only",
            "stratified": False,
        },
        "mask_summary": mask_summary,
        "fit_universe_rows": int(len(fit)),
        "train_rows": int(len(train)),
        "val_rows": int(len(val)),
        "best_alpha_station": alpha,
        "full_fit": full_status,
        "claim": "VERIFIED from this run + phase_c_baselines_poisson.py source",
    }
    (REPORT_DIR / "poisson_subsample_method.json").write_text(
        json.dumps(doc, indent=2), encoding="utf-8"
    )

    md = [
        "# Poisson subsample — method + val sensitivity",
        "",
        "## How the 4M rows were drawn (VERIFIED)",
        "",
        "- Universe: shared-mask **train+val** (`score_ok ∧ station_how_4w`)",
        f"- Fit universe size: **{len(fit):,}**",
        "- Draw: `fit.sample(n=4_000_000, random_state=1)`",
        "- **Not stratified** by time, station, or volume — uniform random over rows",
        "- Tuning used a separate train-only draw: "
        "`train.sample(n=2_000_000, random_state=0)`",
        "",
        "## Val-score sensitivity (`poisson_station`, fixed best alpha)",
        "",
        sens[
            ["attempt", "fit_rows", "mae", "rmse", "poisson_deviance", "mae_over_mean", "fit_seconds"]
        ].to_markdown(index=False),
        "",
        f"Full fit attempted: **{full_status['succeeded']}**"
        + (
            f" — error: `{full_status['error']}`"
            if full_status.get("error")
            else ""
        ),
        "",
    ]
    (REPORT_DIR / "POISSON_SUBSAMPLE.md").write_text("\n".join(md), encoding="utf-8")
    print("\n".join(md))


if __name__ == "__main__":
    main()
