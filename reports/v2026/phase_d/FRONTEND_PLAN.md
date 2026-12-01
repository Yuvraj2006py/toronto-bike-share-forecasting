# Front-end plan: what comes after the time-lapse

Status on 2026-11-30: the map (`web/`) is a 3D daylight city on the v2026 model, with movable
panels, a fly-in, hour morphs and the **"Play the day" time-lapse** (camera orbit, day curve in
the hour strip, prefetched hours). Design record: `reports/phase6/DESIGN.md` (top box).

Each item says what it is, why it's worth it, and roughly how big it is (S under a day,
M a few days, L a week or more). They are grouped by goal and ordered within each group.

## A. Make it feel cinematic (polish on what's there)

| # | Feature | Why | Size |
|---|---|---|---|
| A1 | **Station fly-to and orbit.** Clicking a station swoops the camera down to it and slowly circles it; the panel's numbers and 24-hour chart draw in as it lands | The second "wow" moment, and it makes picking one station feel deliberate | S |
| A2 | **Numbers that count.** The citywide total, the station figure and the busiest list tween between hours instead of snapping | Ties the panels to the moving columns during the time-lapse | S |
| A3 | **Neighbourhood columns when zoomed out.** Stations merge into hex-bin columns at city zoom and split into stations as you zoom in | Downtown reads as a forest of needles today; this gives a clean skyline at the opening view | M |
| A4 | **A loading state that draws the city.** Columns start as flat footprints and rise once data arrives, instead of a pause | The first second is where "slow" is judged | S |
| A5 | **Record a clip.** One button records the time-lapse (canvas to WebM) to share | The time-lapse is the thing people will want to post | M |

## B. Make it more useful (the data tells more)

| # | Feature | Why | Size |
|---|---|---|---|
| B1 | **Forecast vs actual mode.** Show actual rides as a ghost outline beside each forecast column, and tint the stations where the model missed by a lot | Shows honestly where the model is good and bad, which is what the backtest work was about | M |
| B2 | **Week and season playback.** Play across days (a calendar strip of daily totals), not just within one day | Weekday vs weekend and summer vs fall patterns become visible | M |
| B3 | **Search that flies.** A command bar (Ctrl+K) to jump to a station, a neighbourhood or an hour | Faster than scrolling the busiest list; keyboard friendly | S |
| B4 | **Share links for the view.** The URL keeps the hour, the camera and the station | Lets you send someone exactly what you're looking at | S |

## C. Make it live (needs Phase D steps 2 and 3)

**Done 2026-12-01** (C1–C3, see `reports/v2026/phase_d/LIVE.md`): Live is the default mode. Columns
show this hour's live forecast, rings mark stations with no bikes or no docks, the station panel
shows bikes and docks right now, the hour card has "Live · updated N min ago" (amber after 10
quiet minutes) and a warm-up note, and the hour strip shows today's estimated rides.

| # | Feature | Why | Size |
|---|---|---|---|
| C1 | **Live bikes and docks.** A ring on each column shows bikes available right now (from the GBFS poller); empty and full stations stand out | What a rider actually needs, and it uses the pipeline that already runs on Azure | M |
| C2 | **A real "next hour".** Replace the Aug–Sep 2026 replay with the hourly live forecast once departures are estimated from the poller | Turns the demo into a product | L (backend first) |
| C3 | **Freshness badge.** "Updated 4 min ago"; amber when the feed is stale | Trust: people need to know the data is live | S |

## D. Quality and shipping

| # | Feature | Why | Size |
|---|---|---|---|
| D1 | **Load the map engine lazily.** Split MapLibre into its own chunk behind the first paint | The taste-skill perf check flags 1.3 MB of parsed JS | S |
| D2 | **Night mode.** The dealt palette has an inverted set (`--p-inv-*`); follow the phone's dark mode | Evening riders; screenshots for both looks | S |
| D3 | **Real-device check.** Mid-range Android and an older iPhone for frame rate during playback | The 3D scene is the heaviest part; headless checks run on the CPU | S |
| D4 | **Public deploy.** Static host for `web/`, the API on the Azure VM | Phase D step 4 | M |

## Suggested order

A1 → A2 → A3 (the visual story is complete), then B1 (honesty about the model), then the live
track C1–C3 alongside Phase D steps 2–3, and D1/D4 before sharing it publicly.
