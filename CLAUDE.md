# Toronto Bike Share forecasting

Hourly departures and arrivals per station (v2026 GBM, Poisson), a live pipeline from the GBFS
poller, and a rider web app. Windows laptop; the poller and the hourly forecast job run on an
Azure VM.

## Map
- `src/v2026/` trip-data pipeline and models (departures `phase_c_gbm.py`, arrivals `arrivals.py`)
- `src/live/` live track: `departures.py` (estimates from bike counts), `forecast.py` (hourly job),
  `availability.py` (chance of a bike / dock), `ops.py` (operator needs, track record), `store.py` (API reads)
- `src/api.py` FastAPI; replay `/api/map|day|station`, live `/api/live*`
- `web/` React + MapLibre: the desktop 3D city (`MapView.tsx`, `state/MapAppContext.tsx`) and
  `components/ops/` (`/ops`, rebalancing). The rider views were removed 2026-12-02 (portfolio: desktop only)
- `live_poller/` poller package, systemd units, `deploy_forecast.ps1`, `pull_live_data.ps1`
- `models/`, `data/` are gitignored; `data/live/` is the pulled poller data

## Commands
- Tests: `python -m pytest -q tests` and, separately, `cd live_poller && python -m pytest -q`
  (one combined run clashes on test module names); web `npx vitest run`, `npx tsc -b`, `npx oxlint src`
- Dev: preview servers `api` (port 8001; 8000 is held) and `web` from `.claude/launch.json`
- Fresh live data: `powershell -ExecutionPolicy Bypass -File live_poller\pull_live_data.ps1`,
  then `python -m src.live.forecast`
- Public site (VM, HTTPS): `powershell -ExecutionPolicy Bypass -File live_poller\deploy_api.ps1`;
  the forecast job: `live_poller\deploy_forecast.ps1`
- Retrain arrivals: `python -m src.v2026.arrivals` (~25 min, needs the v2026 DuckDB)

## Conventions
- Domain terms (riders turned away, bring, clear, track record): `GLOSSARY.md`
- Plain, specific copy; never print a forecast as certain ("99%+", not "100%")
- Rider location stays in the browser; never send it to the API
- Design: tasteskill gate (`web/.taste-skill/`, 5 waivers max) and the frontend-design skill;
  record design decisions in `reports/phase6/DESIGN.md`
- Commit and push only when asked; never commit `.claude/skills/`, `.agents/`, `.superpowers/`,
  `skills-lock.json`, `live_poller/poller_host.txt` (server address), `live_poller/site_host.txt`

## Gotchas
- Bash heredocs mangle backslashes and quotes inside Python: write patch scripts to the scratchpad
- Windows console is cp1252: no ellipsis or non-ASCII in printed output
- The VM has under 1 GB RAM: the forecast job peaked ~580 MB on a manual run (2026-12-07); keep live reads incremental
- Vite HMR leaves stale console errors: check a fresh tab before calling something broken

## Read when
- **Model results**: `README.md`, `reports/v2026/phase_c/`
- **Live method and warm-up**: `reports/v2026/phase_d/LIVE.md`
- **Rider app scope**: `reports/v2026/phase_d/RIDER_USE_CASES.md`
- **Open audit items**: `reports/v2026/phase_d/SKILLS_AUDIT.md`

## graphify

This project has a knowledge graph at graphify-out/ with god nodes, community structure, and cross-file relationships.

Rules:
- When graphify-out/graph.json exists, run `graphify query "<question>"` before your first grep, search or source-file read for a codebase question, and put this rule in every subagent prompt that explores code. Read raw files only for lines the graph or an earlier read already located. Use `graphify path "<A>" "<B>"` for relationships and `graphify explain "<concept>"` for focused concepts. When the answer is under a Markdown heading, `graphify section "<heading>"` prints that section's text, so the .md need not be opened. These return a scoped subgraph, usually much smaller than GRAPH_REPORT.md or raw grep output.
- If graphify-out/wiki/index.md exists, use it for broad navigation instead of raw source browsing.
- Read graphify-out/GRAPH_REPORT.md only for broad architecture review or when query/path/explain do not surface enough context.
- After modifying code, run `graphify update .` to keep the graph current (AST-only, no API cost).
- A committed graphify-out/graph.json is rewritten whole on every build, so a large diff to it in a pull request is expected. Do not flag it as churn or suggest skipping the graph rebuild or its hooks.
