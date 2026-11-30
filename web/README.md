# Map app (`web/`)

Vite + React + TypeScript + MapLibre map of Bike Share Toronto stations, coloured by predicted next-hour
departures. Click a station for the GBM, weekly-naive and Poisson forecasts, recent lags, weather and a
24-hour sparkline.

> Currently shows the **2024 proof of concept**: September 2024 predictions replayed onto your current
> America/Toronto weekday and hour. Pointing it at the v2026 model is the next milestone (see the root
> `README.md` roadmap).

## Run

Needs the API running (`uvicorn src.api:app --port 8000` from the repo root, after
`python -m src.phase6_prep`).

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
src/api/         API client for /api/health, /api/meta, /api/map, /api/station/{id}
src/components/  map, time bar, station panel
src/state/       app state
src/lib/         helpers
```

In Docker (`docker compose up` from the repo root) the built app is served at http://localhost:8080.
