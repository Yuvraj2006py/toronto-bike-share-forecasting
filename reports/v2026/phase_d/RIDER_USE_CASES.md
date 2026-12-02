> **Superseded (2026-12-02).** The project is a portfolio piece, desktop only: the rider views were built,
> simplified to one Ride screen, then removed (in git history, commit before the removal). The site is the
> 3D city plus `/ops`. Kept for the record.

# Rider app: use cases, end to end

Status: **built 2026-12-01** (use cases 1–5; decisions: a web app first, station names and map
taps for search with no geocoder, Explore as its own tab). The operator side gets its own dashboard
(`/ops`, planned separately). This document is only about riders.

As built: `web/src/components/rider/` (map, panel), `web/src/lib/rider.ts` (walking and riding
times, the chance at your arrival minute, best bet, drop-off plan; tested in `rider.test.ts`),
`web/src/state/RiderContext.tsx` (location kept on the device, pins in localStorage, `?at=` and
`?to=` for shared trips), `GET /api/live/outlook` (a 5-minute grid of chance of a bike and of a
dock, plus e-bike counts; 46 KB gzipped). Not built yet: notifications, street search,
an e-bike forecast, routing beyond straight line × 1.3.

## The one idea

A rider never asks "how many bikes will leave Bay & Dundas this hour?" They ask:

> **"Where's the nearest place I can get a bike, and will it still be there when I walk over?"**
> **"Where can I drop this bike near where I'm going?"**

So the app starts from **where you are** (like Google Maps). The forecast horizon is **your
walking time**, not a clock hour: a station 4 minutes away is judged on its chance of having a
bike **in 4 minutes**, one 11 minutes away **in 11 minutes**. That is what makes the forecast
useful rather than decorative, and it's something the official app can't tell you (it only shows
the count right now).

## Who and when

| Rider | Moment | What they need |
|---|---|---|
| Commuter, 8:10 AM, leaving home | "Get a bike now" | the closest station that will still have a bike when they arrive |
| Same commuter, nearing work | "Drop it off" | a dock near the office that will be free when they get there, plus a backup |
| Visitor on a casual ride | "Is it worth walking there?" | a plain yes/no with a chance, not a number to interpret |
| Evening rider | "I want an e-bike" | the nearest station with an e-bike now (forecast is for all bikes) |
| Regular | "My usual stations" | home and work pinned, one tap to check both |

## Use case 1: get a bike near me (the main screen)

1. **Open the app.** It asks once for location permission. Location stays **on the phone**:
   the server sends every station's outlook, and the phone picks the ones near you. No location
   is ever sent or stored. If you say no, you can tap the map or search a station or street name.
2. **"Near you" list**, sorted by walking time, five stations, each one line:

   ```
   ● Bay St / Dundas St W        3 min walk    94% chance of a bike   (6 now)
   ● Dundas St W / Yonge St      5 min walk    99%                    (14 now)
   ◐ Elizabeth St / Edward St    6 min walk    61%                    (1 now, emptying)
   ```

   - **Best bet** is highlighted: the closest station with at least a 90% chance. If the nearest
     is risky, it says so plainly: *"Bay & Dundas may be empty by the time you arrive. Dundas &
     Yonge is 2 minutes further and almost certain."*
   - The map behind it shows you, your walking circle (5 and 10 minutes), and station dots coloured
     by chance of a bike, not by demand.
3. **Tap a station** to open a sheet: bikes now (by type: classic, e-bike), chance of a bike when you
   arrive, the range ("likely 3–8 bikes in 15 minutes"), whether it's filling or emptying (net
   flow), last update time. Buttons: **Walk there** (opens Google or Apple Maps directions),
   **Pin**.
4. **On the way**, the screen refreshes every minute. If the chance drops below 70% while you're
   walking, the line turns amber with a suggestion of the next best station.

**Done when:** a rider can open the app and know where to walk within 5 seconds, without reading a number twice.

## Use case 2: drop off near where I'm going

1. **"Where to?"**: tap the map near your destination or pick a station or street.
2. The app estimates the ride (straight line × 1.3 for streets, at 15 km/h) and judges docks near the
   destination on their chance of a **free dock at your arrival time**:

   ```
   Ride ~12 min → arrive ~8:34
   ● King St W / Bay St       2 min walk from destination   91% chance of a free dock
   ● Wellington St / Bay St   4 min walk                     99%   ← backup
   ```

3. Combined with use case 1 it becomes one **trip card**: walk 3 min → pick up at Bay / Dundas
   (94%) → ride 12 min → dock at King / Bay (91%), backup Wellington / Bay → walk 2 min.

**Done when:** a rider never arrives at a full station without already knowing the backup.

## Use case 3: my stations (pinned)

Pin home and work (stored on the phone only). The home screen shows a small card for each pin:
"Home: 7 bikes, likely 5+ at 8:15". Later this could be a notification ("your home station is
emptying fast this morning"), but notifications need an account or push setup, so that comes later.

## Use case 4: e-bike

The feed counts e-bikes separately at each station (the poller already stores them). The list gets
an **e-bike** filter. The forecast is for all bikes, so the e-bike line shows the count right now
and says so: "2 e-bikes now (forecast covers all bikes)". An e-bike forecast is a later model.

## Use case 5: city view (what we have now)

The 3D city with the time-lapse stays as an **Explore** tab: how the city moves through a day,
where demand is. It's the showcase, not the first screen.

## How each screen gets its numbers

| Need | Source | Status |
|---|---|---|
| Bikes and docks now, e-bike count | poller, newest snapshot | have (e-bike column stored, not yet served) |
| Chance of a bike / dock at minute *m* | availability chain, departure + arrival forecasts | have at 15/30/60 min; **add a 5-minute grid (5–60)** so any walk time can be read off |
| Walking time | straight line × 1.3 at 80 m/min, on the phone | to build (no routing service; good to ~10%) |
| Ride time | straight line × 1.3 at 15 km/h | to build |
| Directions | hand off to Google / Apple Maps with a link | to build (no API key needed) |
| Your location | browser geolocation, used only on the phone | to build |
| Street search | a geocoder (e.g. OpenStreetMap Nominatim) | **later**: it would send what you type to a third party, so start with station-name search and map taps |

API change: `/api/live/outlook` returns every station's chance of a bike and a dock at 5, 10, …, 60
minutes (about 1,000 stations × 24 numbers, roughly 100 KB, cached per minute). The phone does the
rest. That keeps location private and the server simple.

## Ranking rule (near you)

For each station within a 15-minute walk: `walk` = walking minutes, `p` = chance of a bike at
minute `walk`. Sort by walking time. **Best bet** = the nearest station with `p ≥ 0.9`. If none
qualifies, the one with the highest `p`. Flag any station with `p < 0.7` as risky. The same
logic applies to docks at the destination.

## How we'll know it works

These are measured from the poller, with no user tracking:
- **Promise kept:** when the app said 90% or more, there really was a bike at that minute at
  least 90% of the time. The availability check already measures this; we would report it at walking
  horizons (5–15 min) and show it on the operator dashboard.
- **Better than looking at the count:** fewer "walked to an empty station" cases than picking the
  nearest station that shows a bike now (persistence). It's ahead by 19–26% today.
- **Speed:** the first screen is usable within 2 seconds of opening on a phone.

## Build order (rider)

1. **Outlook endpoint**: a 5-minute grid of the chance of a bike and a dock, plus the e-bike count. About half a day.
2. **"Near you" screen**: location, walking times, the list with best bet, the map with walking circles and chance colouring, the station sheet with "Walk there". 2 days.
3. **"Where to?"**: destination docks at arrival time, backup, the trip card. 1 day.
4. **Pins and e-bike filter**: half a day.
5. **Explore tab**: move the current 3D city and time-lapse behind a tab. Half a day.

About 4–5 days. The public launch still waits for the quality bar (the warm-up ends around Dec 7, then
two weeks of live track record).

## Open questions

1. Is the **app on a phone browser** enough for launch (a web app you can add to your home screen),
   or do you want an App Store app later? A web app is much faster to build and needs no review.
2. **Street search** now (sends search text to OpenStreetMap's geocoder), or station names and map
   taps only for launch?
3. Should the **Explore** 3D view stay prominent (portfolio value) or become a small link?
