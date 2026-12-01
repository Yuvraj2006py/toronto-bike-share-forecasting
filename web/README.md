# Map app (`web/`)

Vite + React + TypeScript + MapLibre map of Bike Share Toronto stations, coloured by predicted next-hour
departures. Click a station for the expected departures (GBM mean), the most likely single number (Poisson
median), the 4-week-average baseline, last week's count, what the model looked at, a 24-hour sparkline and
the station's track record over the window.

> Shows the **v2026 model** on the Aug–Sep 2026 test window, replayed onto your current America/Toronto
> weekday and hour. It is not a live forecast yet (see the root `README.md` roadmap). Pointing the API at
> `data/processed` (`APP_DATA_DIR`) brings back the 2024 POC, and the UI adapts to either.

## Run

Needs the API running (`uvicorn src.api:app --port 8000` from the repo root, after
`python -m src.phase6_prep` once for station locations and `python -m src.v2026.app_prep`).

```bash
npm install
npm run dev        # http://localhost:5173 — proxies /api to http://127.0.0.1:8000
```

Point the proxy elsewhere with `VITE_API_PROXY=http://host:port npm run dev`.

## Scripts

| command | does |
|---|---|
| `npm run dev` | dev server with hot reload |
| `npm run build` | type-check (`tsc -b`) and production build to `dist/` |
| `npm run preview` | serve the production build |
| `npm test` | unit tests (Vitest) |
| `npm run lint` | lint (Oxlint) |

## Layout

```text
src/api/         API client for /api/health, /api/meta, /api/map, /api/day, /api/station/{id}
src/components/  map, time bar, station panel
src/state/       app state
src/lib/         helpers
```

In Docker (`docker compose up` from the repo root) the built app is served at http://localhost:8080.
