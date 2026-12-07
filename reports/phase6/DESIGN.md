# DESIGN.md — Toronto bike demand map

The design system for the Phase 6 map app (`web/`). It covers what the references showed,
what the taste-skill dealt, and how both were adapted for a full-screen map tool rather than
a scrolling marketing page.

> **Current design (2026-11-30, Phase D).** Sections 1–7 below record the first (Phase 6) deal.
> The map was rebuilt as a 3D city and re-dealt; this box is what ships now.
>
> - **Deal** (tasteskill 2.5.1, `start.mjs deal --page software --trade saas`, history kept in
>   `web/.taste-skill/`): palette **mint-pink-accounts** (`#f8f8f8` ground, `#eeeeee` surface,
>   `#0a0a0a` ink, `#1f6b3a` forest-green accent), type **Geist + Geist Mono**, radius soft. The
>   `:root` block sits at the top of `web/src/styles.css` as printed. Why it fits: a daylight model
>   of the city where only the data carries colour.
> - **Scene (the tech page's one effect):** a MapLibre 3D city: OpenFreeMap positron retinted to the
>   ground, extruded buildings, every station a hexagon column whose height (capped square-root
>   scale, `web/src/lib/columns.ts`) and colour (`web/src/lib/colors.ts`, darker = busier) both show
>   expected departures, a contact shadow under each column, daylight sky and fog. The camera is
>   turned −17° to Toronto's street grid. One fly-in on load while the columns rise; heights morph
>   between hours; 2D/3D switch; hover label; selection in ink.
> - **Time-lapse (the page's moment):** "Play the day" steps through the shown day every 1.7 s
>   (looping at midnight, prefetching the next two hours), columns morph for 70% of each step, and
>   the camera orbits downtown at about 3°/s until the person touches the map. The hour strip is a
>   day curve (bar height = citywide expected rides, from `/api/day`). Any picked hour pauses it.
>   Further front-end ideas: `reports/v2026/phase_d/FRONTEND_PLAN.md`.
> - **Motion:** the kit's motion layer is back in `web/public/assets/motion/` (copied from the kit,
>   unedited); the hour card is the `.hero[data-enter]`. Panels drag on desktop, the station panel is
>   a resizable sheet on phones (`web/src/lib/useFloatingPanel.ts`). Reduced motion: no fly-in, no morphs.
> - **Cartography skill:** station layers under the labels; light-map labels (`#4a4a4a`, white 80%
>   halo, 1.2px); never colour alone (height + colour); the busiest list is the accessible alternative.
> - **Gate:** `GATE: OPEN 3` after three rounds. Open FAILs, all panel padding against the page's
>   edge line (13px): `container-edges` on the credits line, `row-lines` on the hour strip,
>   `off-grid` on the credits line at 390. Waivers (5): `map-link` (OSM attribution),
>   `moment-none`, `container` (page), `container-edges` on `div#root` and on the map canvas.
>   Perf on the production build: transfer 484 KiB PASS; JS parsed 1.3 MiB FAIL (MapLibre's
>   WebGL engine); "broken requests" only because the static check runs without the API.

> **Rider views (2026-12-01).** The app now opens on **Get a bike**; **Drop off** and **Explore the
> city** (the 3D view above) are tabs in a top bar. Use cases: `reports/v2026/phase_d/RIDER_USE_CASES.md`.
>
> - **The one bold thing:** the answer as a sentence, set large ("Walk 2 min to Temperance St
>   Station."), not a stat tile. The map stays quiet: flat positron, no 3D, walking rings at 5 and
>   10 minutes, the person as an ink dot, the best bet ringed.
> - **Colour:** a chance scale of its own, apart from the demand greens: sure `#1f6b3a`, likely
>   `#6aa47e`, risky `#c27c12`, unlikely `#c8442a`, closed or unknown `#b9b9b9`
>   (`CHANCE_COLORS`). The percentage is always printed, never colour alone; near-certain is
>   "99%+", never "100%".
> - **Layout:** desktop like a maps app (full map, 408px panel on the left); phone: the map above,
>   the answer and list in a sheet that scrolls as one. Tabs are 44px tall.
> - **Motion:** the rider panel is the hero (`data-enter`); its h1 rises whole
>   (`data-enter-whole`) because React rewrites the sentence when data lands.
> - **Audit fixes (same day, `SKILLS_AUDIT.md`):** 44px map hit targets, contrast-checked chance
>   colours, a resizable phone sheet, dark appearance (rider views; Explore stays light), rem type,
>   Reduce Transparency. A later gate run caught and fixed two FAILs (the dark button's contrast, a
>   sticky grabber covering the list); the same 5 structure FAILs stay open.
> - **Gate** (new build, `--primary "Use my location"`): `GATE: OPEN 5` after three rounds.
>   Fixed: credit wall (one short credit line), off-grid badge. Open: `section-height` and four
>   `container-edges` (64–120px page margins, `.wrap` sections, `#root` outside header/main/footer):
>   marketing-page structure that a full-screen map app with a floating panel doesn't have.
>   Waivers (5): `map-link`, `moment-none`, `container` (page), `container-edges` `#root`,
>   `hero-screen` (the panel floats over a full-height map). An attempt to make the panel a
>   `div role=region` removed every section from the checker's view; reverted as checker-gaming.

> **The city rises, the count rolls (2026-12-06).** On load the towers rise in a wave rolling out
> from King and Bay over about 3 seconds (downtown first, Scarborough last) instead of all at once,
> so the opening shows where the city's rides are before any number is read
> (`riseExpression` in `web/src/lib/columns.ts`, tested with MapLibre's own evaluator). The hour
> card's figures (bikes expected, stations empty and full) count up from zero on load and roll
> from the old value to the new when the hour changes (`web/src/lib/useCountUp.ts`, tested);
> screen readers get the final figure once, not every frame. Reduce Motion: towers stand and
> figures appear at once.

> **Station panel for a newcomer, and the hour ahead (2026-12-03).** Someone who walks in should
> read the answer, not decode a dashboard. The panel now leads with one sentence ("About 4 bikes
> leave and 7 arrive, 10-11 AM."), then what it means by the end of the hour ("About 51 bikes by
> 11 AM. Should have bikes and free docks all hour."), amber only when the chance-of-a-bike chain
> says under 70% (`web/src/lib/stationText.ts`, tested). The chance is read at the grid step
> nearest the end of the forecast hour, so "by 11 AM" means 11 AM. Model inputs sit behind "How this
> forecast was made"; the track record is two plain sentences. Rejected: the compare grid and
> "most likely exact count", which read as jargon. Every hour shows as a range ("Thu 10-11 AM"),
> and a second forecast run at :50 forecasts the next hour, so the map looks ahead instead of
> describing an hour that is nearly over (`src/live/forecast.py` target_hour, timer at :03 and :50).

> **Fly to a station (2026-12-02).** Picking a station (map, list or a `?station=` link) swoops the
> camera down and lands at street level (zoom 15.6, pitch 64), turned to look along the street grid
> from the nearest side plus 20 degrees, so the street reads as a canyon; then it drifts round the
> station at 4 degrees a second until the map is touched (`web/src/lib/camera.ts`, tested). The
> station's chart lines draw in as it lands. Once per pick (it used to re-fly every hour during
> "Play the day"); the downtown time-lapse orbit steps aside while a station is picked; Reduce Motion
> jumps there with no orbit and no draw-in. Rejected first pass: the stock map fly-to.

> **Skyline and ride flows (2026-12-02).** Two additions to the desktop 3D city:
>
> - **Skyline at city zoom** (`web/src/lib/blocks.ts`, tested): stations summed into ~420 m blocks on
>   Toronto's own street grid (the camera's -17 degrees), each a tower; they sink into the station
>   columns as you zoom in (12.5 to 13.0). Rejected first idea: hexagon bins (the stock deck.gl look).
>   Blocks have their own colour scale and the legend says "per block"; they add up to the city total.
> - **Ride flows** (`src/v2026/flows.py`, `web/src/components/flowLayer.ts`, `web/src/lib/arcs.ts`,
>   tested): in Replay, "Ride flows" draws the hour's busiest area-to-area connections (~1.2 km areas;
>   station pairs were almost all single rides) as arcs rising over the city, in a MapLibre custom 3D
>   layer with depth (no new library). Width carries the rides (square root); a pulse runs start to
>   end (none under Reduce Motion); colour is a neutral light, apart from the green of demand and the
>   red/blue stock rings; the skyline dims to a backdrop while flows are on. The caption states the
>   share shown ("the 60 busiest connections between areas, 54% of 3,387 rides"). Replay only: the live
>   feed says a bike left, not where it went.
> - **Share links:** `?cam=lon,lat,zoom,pitch,bearing`, `?hour=2026-08-05T08:00`, `?source=replay`,
>   `?flows=1` (also what the screenshots use).

> **Desktop only (2026-12-02, later the same day).** The user decided the project is a portfolio piece:
> the rider views below were removed, the site opens full screen on the 3D city (no top bar), and
> `/ops` stays. Next: hackathon-level polish of the city (`reports/v2026/phase_d/FRONTEND_PLAN.md`).

> **One Ride screen (2026-12-02, after the user got lost on their own phone).** "Get a bike" and
> "Drop off" were two modes for one journey, the same map tap meant different things in each, and
> the sheets scrolled. Now one screen after Uber and Google Maps (their patterns, not their look):
>
> - **Stages, not modes** (`web/src/lib/ride.ts`, tested): find you, the best bike near you with
>   "Where to?" on top, the trip once a stop is set, "Find a dock near me" for a ride with no stop.
>   A stop without a start is not a trip, so a ride is always timed from somewhere real.
> - **One meaning per map tap:** where you are until that's known (or "Change where I am"), then
>   your stop; the screen says which.
> - **The trip as a route card:** a green dot for pick-up, a dotted line, a square for drop-off, both
>   chances; a dashed straight line on the map (not a routed path). One full-width action per state.
> - **Quiet by default:** the station list, pins and "E-bikes only" sit behind "Other stations"; a
>   floating "find me" button on the map. Tabs: Ride and 3D city (old `?view=dropoff` links open Ride).
> - **Station search** in "Where to?" (`matchStations`: every word, whole words first).
> - Next (agreed with the user): perfect this on the web, then make it installable to the home screen
>   for personal use. No App Store.

> **Explore follows the device too (2026-12-02, after a real-phone review).** The user found Explore
> white while the other views were dark, the hour hidden under Pause on a phone, and Pause not pausing.
>
> - **One appearance everywhere:** Explore now has a night city. Its own validated ramp
>   (`RAMP_DARK`, `#2b5038 → #c2f0d1`, lighter = busier on the dark ground; dataviz
>   `validate_palette.js --ordinal --mode dark`), night sky and fog, dark buildings, light selection
>   ink, route shields hidden at night. The dark token block is `:root` (an `html` selector lost to
>   the `:root` tokens). The light ramp's quiet end was 1.35:1 against the ground (validator FAIL);
>   now `#93b89f` (2:1).
> - **Phone time bar:** a grid of three rows: the Live/Replay switch and Play; the hour centred
>   between its arrows; "Show my hour" and the list. Nothing can cover the hour.
> - **Pause:** `togglePlay` went through `setSource`, which queued "stop" before the flip, so every
>   Pause turned straight back into Play. Fixed, with a test that pressed it twice and failed first.
> - **Drop off states only what it knows:** with no start, it used to time a "ride" from the tapped
>   spot to the dock beside it ("Ride about 1 min") and judge docks at that made-up arrival. Now, with
>   no start: no ride step and no clock time; the person picks when they'll arrive (10 / 15 / 30 / 45
>   min) and docks are judged then ("if you get there in about 15 min"). With a start, the ride is
>   timed from it, "at an easy pace". "Where you're going" became "the spot you tapped", and the ring
>   on the map is labelled "Your stop". Test: `docksNear` with no start, in `rider.test.ts`.
> - **Copy:** the warm-up note no longer says the forecast reads low (the retrain fixed that); it says
>   the track record is short, as plain muted text instead of a warning box.

> **Operator view, `/ops` (2026-12-02).** For the person sending rebalancing trucks: where to move
> bikes in the next hour, and how far to trust it. Terms in `GLOSSARY.md`; code in
> `web/src/components/ops/`, `src/live/ops.py`, `GET /api/live/ops`.
>
> - **Plan and critique (frontend-design, two passes).** First pass: a KPI-tile row over two lists and
>   a map. Rejected as the template default (dataviz and frontend-design both name the tile row).
>   Revised: the answer as a sentence, the same identity as the rider app: "Bring bikes to 81
>   stations and clear space at 63.", then the stakes in plain words ("If nothing moves, about 102
>   riders find no bike and 73 find no dock by 8:48 p.m."). That sentence is the one bold thing.
> - **Layout as the job:** needs bikes on the left (warm), needs space on the right (cool), the map
>   between: trucks carry bikes from the cool side to the warm side. Lists are numbered because they
>   are a dispatch order. Each row: name, the instruction as a pill ("Bring 9", "Clear 6", "Fill
>   it: 10"), stock, when it runs out ("Empty by 8:18 p.m."), riders turned away. 1100px and below:
>   the map on top, both lists under it; phone: a switch between the lists, picking a map station
>   switches to its list.
> - **Colour (dataviz):** a diverging pair, validated with `validate_palette.js` (all pairs, CVD,
>   contrast): light `#c8442a` / `#2f6aa8`, dark `#e0553a` / `#4b8bd6` (`web/src/lib/opsColors.ts`).
>   Needs bikes reuses the rider app's "unlikely" red, so "no bike" looks the same in both views. Marks
>   only; text stays in ink. Fine stations are small grey points (`#8a8a8a`, 3.3:1). Size carries the
>   riders at stake (square root), so colour is never alone.
> - **Map (cartography):** flat positron tinted to the ground, data under the labels, route shields
>   hidden (white plates shouting over the data), 44px hit targets, framed once, never on a refresh.
> - **Track record:** the three launch checks as sentences with an icon, a word (Met, Not met,
>   Waiting) and a status colour (pass `#1f6b3a`, not met `#9a5b00`, both over 5:1); a 14-slot strip
>   of daily forecast error inside a ±10% band (empty slots dashed, so the fortnight to launch is
>   visible), drawn at its own pixel width so labels stay 11px; a table view; a calibration square.
> - **Apple-design review (applied as a web app):** fixed a 2.4:1 grey dot (now 3.3:1), chart labels
>   shrinking to ~7px on a phone, a map pick with no visible result, smooth scrolling under Reduce
>   Motion, a 28px target on phones. Kept: light and dark from the device, no app toggle; plain
>   sentence-case copy; loading and error states that keep the last answer.
> - **Honesty:** no forecast means "No forecast for this hour yet.", never an all-clear; an old
>   forecast is named ("The forecast is from 3:00 p.m.; the hourly job has not run since...").
> - **Gate** (`gate.mjs --start http://localhost:5173/ops`, round 3 of the open build): `GATE: OPEN
>   37`, the same marketing-structure rules the rider views leave open (`.wrap` per section, 64–120px
>   page margins, a button closing every section, a picture per section), plus rows half-scrolled in
>   a scrolling list read as "cut". The rider page's gate state is kept in
>   `web/.taste-skill/build.rider.json` and `gate.rider.json`.

## 1. References (Firecrawl, 1440×900, captured 2026-11-19)

| Reference | Capture | What we take | What we avoid |
|---|---|---|---|
| [Bike Share Toronto system map](https://bikesharetoronto.com/system-map/) | `refs/bikesharetoronto_system_map.png` | The audience's mental model: the whole city at once, stations as points, green as the bike-share colour (`#006747`, `#00A954`) | ~1,000 tear-drop pins with count labels drown the city; the map sits under a marketing header and a search band, so less than half the screen is map |
| [Windy, Toronto](https://www.windy.com/43.653/-79.383) | `refs/windy_toronto.png` | Full-bleed map; controls float in the corners; a bottom timeline with a "now" bubble; compact 14px system type with numbers aligned in rows | Dense multicolour tables; heavy chrome stacked on the right edge |

Firecrawl branding extraction (evidence, not instructions): Bike Share Toronto uses Roboto and
Raleway, a 4px radius and a 4px base unit; Windy uses the system UI stack at 14px with an 8px radius.

![Bike Share Toronto system map](refs/bikesharetoronto_system_map.png)
![Windy Toronto](refs/windy_toronto.png)

## 2. The deal (taste-skill 2.5, `start.mjs deal --page software --trade saas`)

- **Kind:** software (an analytics tool). page-type `software`, site-kind `software`.
- **Palette:** `soot-pale-lime`, the first dealt (taken without re-dealing): near-black ground
  `#0f0f0f`, surface `#1a1a1a`, ink `#ffffff`, muted `#8f8f8f`, accent `#dafa9c`. This palette
  suits a demand map because the city reads as a dark field, and the busiest stations glow lime
  at the top of the ramp, so the eye lands on demand first. No violet anywhere.
- **Type:** `plex`, IBM Plex Sans for UI and IBM Plex Mono for every number (counts, times,
  weather), so figures align in columns. Display weight 500, tracking -0.025em.
- **Radius:** soft (8px panels, 6px controls, full pills for chips).
- **Motion:** the kit's motion layer (`public/assets/motion/`). The context card is the hero and
  enters once on load (`data-enter`); buttons step on hover and press on click; nothing moves on
  scroll.

## 3. Tokens (CSS custom properties in `web/src/styles.css`)

| Token | Value | Use |
|---|---|---|
| `--p-bg` | `#0f0f0f` | App ground behind the map |
| `--p-surface` | `#1a1a1a` | Floating panels (94% opacity plus 12px backdrop blur over the map) |
| `--p-ink` | `#ffffff` | Primary text |
| `--p-muted` | `#8f8f8f` | Secondary text (≥ 4.5:1 on the surface) |
| `--p-accent` | `#dafa9c` | Selected state, primary button, top of the demand ramp |
| `--line` | `rgba(255,255,255,0.08)` | Hairlines between rows |
| `--space-*` | 4 / 8 / 12 / 16 / 24 / 32px | 4px base, matching both references |

### Demand ramp (the one data colour scale)

A single-hue-family sequential ramp whose lightness increases monotonically, so it stays
ordered under deuteranopia, protanopia and tritanopia (lightness carries the order, not hue).
It also avoids viridis' violet end, which the house rules ban.

| Stop | Share of `pred_scale_max` | Colour |
|---|---|---|
| 0 | 0.00 | `#35505a` (slate; visible on the dark basemap) |
| 1 | 0.15 | `#2f7a78` |
| 2 | 0.35 | `#3fa57d` |
| 3 | 0.60 | `#8fcf6f` |
| 4 | 1.00 | `#dafa9c` (accent lime) |

- `pred_scale_max` is fixed by the API (99th percentile of GBM predictions over all of
  September, currently 11.16), so stepping through hours shows real change, not a re-stretched
  scale. Values above it clamp to the top colour.
- **Not colour alone:** circle radius also grows with predicted departures (3px to 11px at
  zoom 12, scaled by zoom), as the cartography skill requires.

## 4. Layout (one screen, no scrolling)

```
┌───────────────────────────────────────────────────────────────┐
│ [Context card: hero]                         [Station panel /  │
│  title · mapped time · weather chips          busiest list]    │
│  · citywide total                                               │
│                                                                 │
│                       full-bleed map                            │
│                                                                 │
│ [Legend]                                                        │
│ [Time bar: ◀  hour strip for the mapped day  ▶  · Now]          │
│ credits line (one line)                                         │
└───────────────────────────────────────────────────────────────┘
```

- **Equal edges:** every floating element sits 16px from the viewport edge (24px at ≥1024px).
- **390px:** the context card collapses to a compact strip at the top. The station panel becomes
  a bottom sheet (up to 70% of the height). The time bar stays docked at the bottom, with the
  legend inside it. Tap targets are at least 44px.
- **Station layer order:** inserted before the basemap's first symbol layer, so street and
  neighbourhood labels stay on top of the dots.

## 5. Components

| Component | Content | Behaviour |
|---|---|---|
| Context card (hero) | "Bike departures across Toronto, next hour"; the mapped time in mono ("Mon 8:00 AM"); "Mapped from your clock (Thu 10:32 PM) to the same weekday and hour in the September 2024 holdout"; weather chips (temperature, rain, wind), plus a day-type chip (weekday, weekend or holiday); citywide predicted total vs actual | Enters once on load. Every value comes from the same `/api/map` response as the dots, so the card can never disagree with the map |
| Map | OpenFreeMap `dark` style (keyless); a GeoJSON source of about 815 station circles | Hover shows the cursor and enlarges the circle; click selects (accent ring) and opens the panel |
| Station panel | Name, capacity; GBM prediction (large), actual, weekly naive, Poisson; error vs actual; recent-history inputs (lag 1h, 24h, 168h, 24h mean); 24h sparkline (actual vs GBM vs weekly naive); the hour's weather; a 1-hour-ahead note | Escape or the close button closes it; focus moves into the panel on open and back to the map on close |
| Busiest list | The top 8 stations by predicted departures this hour | The accessible text alternative to the canvas; clicking a row selects the station and flies to it |
| Time bar | ◀ / ▶ step one hour, a strip of the mapped day's 24 hours, and a "Now" button that returns to the clock-mapped hour | ← and → keys step; requests are atomic per hour (an aborted request never paints stale data) |
| Legend | The ramp, labelled from 0 to `pred_scale_max`, "predicted departures in the next hour" | Static |
| Credits | One line: City of Toronto OGL · Open-Meteo · GBFS · OpenFreeMap © OpenStreetMap | It also carries the weather disclaimer: observed 2024 weather for the mapped hour, not today's forecast |
| Error screen | 503: "Predictions aren't prepared yet" plus the command; network failure: a retry button | It replaces the map instead of showing a blank one |

## 6. Rulings where the taste-skill's marketing rules don't fit a map tool

These are recorded as gate waivers in `web/.taste-skill/waivers.json`:

- **One section per screen / section heights:** the app is a single fixed screen with no
  sections, so the map is the hero.
- **Photographs and real icons:** the subject is the city map itself (the software's "own UI at
  true size"), so no photographs are used.
- **Dealt moments and effects:** the moving part is the data (stepping through time
  recolours the city). A shader or scene would compete with the data layer.
- **Nav, footer and close patterns:** a tool has no marketing nav or closing section; the
  footer is the one credits line.

## 7. Unresolved / verified later

- Mobile hover states don't apply; tap selects.
- The Firecrawl captures are desktop only, so the mobile layout is our own design and is
  verified in the local screenshots (`reports/phase6/shots/`).
