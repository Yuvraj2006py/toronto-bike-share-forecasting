# Audit with the new skills (2026-12-01)

> **Status: fixed the same day** (except the film, which waits for an OK to install its tools):
> - **Map:** a 44px hit target under every dot (a tap 17px off a dot now opens it); the "likely"
>   dot is #4f8c63 (3.8:1) and the "closed" dot is a hollow grey ring.
> - **Camera:** the map no longer jumps on refresh (`web/src/lib/camera.ts`, test first in
>   `camera.test.ts`).
> - **Outlook:** rebuilt in a background thread, the previous one served meanwhile; warmed at API
>   startup (first request 0.14 s, was 2 s); test in `tests/test_live.py`.
> - **Phone sheet:** resizable with a grabber (28/58/90%); only the content under the grabber scrolls.
> - **Dark appearance** for the rider views and the top bar (map, marks and chance colours all at
>   3:1 or better; dark button 5.8:1). Explore stays light until its 3D ramp gets a dark version.
> - **Smaller fixes:** solid panels under Reduce Transparency; type in rem; "likely" text 4.8:1; tabs
>   5.7:1 and labelled "Explore"; the last outlook shown on open.
> - **Clean-ups:** `usePolling` shared by both views; descriptive names in `store.py`.
> - **Context:** a `CLAUDE.md`; memory split into one fact per file; the context-engineering
>   install trimmed to three sub-skills (13 MB → 204 KB).
>
> Gate on the new build: two new real FAILs found and fixed (the dark button's contrast, the
> grabber covering the list); 5 open, all the known marketing-structure rules.

Skills installed into `.claude/skills/` with the skills CLI, project-local and not committed:
Matt Pocock's engineering set (18 of ~40: `diagnosing-bugs`, `code-review`, `codebase-design`,
`improve-codebase-architecture`, `domain-modeling`, `grill-me`, `grill-with-docs`, `tdd`,
`to-spec`, `implement`, `prototype`, `research`, `retro`, `triage`, `handoff`, `wait-what`,
`writing-for-agents`, `setup-matt-pocock-skills`), `apple-design`, `lemo-opuscar`,
`context-engineering-collection`. Left out: the ones that install git or pre-commit hooks, plus the
course, docs-site and writing tools. None of the installed skills registers hooks.

Scope: the rider app and the live pipeline (`8ac3787..HEAD`, 32 files, +3,436 lines), with
`RIDER_USE_CASES.md` as the spec.

---

## 1. Design review: rider app (apple-design)

Applied as a web app: Apple's principles and foundations (accessibility, colour, type, layout,
writing), not the native iOS conventions. Contrast is computed from the real hex values against
the panel (#f0f0f0 worst case) and the map ground (#f8f8f8).

**Summary.** Good. Thesis: "tell a rider where to walk in five seconds". It's remembered by the
answer sentence ("Walk 2 min to Temperance St Station.") and by judging each station at your own
walking time. The issues below are reach and legibility on a phone, not direction.

### Critical
- **Map dots are hard to tap on a phone.** **What:** the dots are 5–8 px in radius at the zoom
  riders use, so the target is about 10–16 px against a 44 pt default. **Why:**
  `accessibility.md` sets 44x44 pt as the iOS default and 28x28 pt as the minimum. **Fix:** an
  invisible hit layer (a transparent circle of about 22 px radius) under the dots that takes the
  clicks.
- **Two chance colours on the map fall below 3:1 for graphics.** **What:** "likely" #6aa47e is
  2.74:1 and "closed" #b9b9b9 is 1.85:1 on the ground. **Why:** `accessibility.md` and `color.md`
  ask for colour that stays distinguishable; WCAG 1.4.11 sets 3:1 for graphics. **Fix:** "likely"
  #4f8c63 (about 3.6:1), "closed" as a hollow grey ring instead of a pale fill, so the shape carries it too.

### Improvements
- **High: the phone sheet can't be resized.** **What:** a fixed sheet at 56% of the screen hides
  half the map, with no way to pull it down. **Why:** `sheets.md` › "Include a grabber in a
  resizable sheet"; "consider supporting the medium detent to allow progressive disclosure".
  **Fix:** reuse `useFloatingPanel`'s sheet (grabber plus 28/58/90% snaps, already used by Explore)
  for the rider panel.
- **High: no dark appearance.** **What:** light only. Riders check at night. **Why:**
  `dark-mode.md`: support both appearances and avoid an app-specific switch. **Fix:**
  `prefers-color-scheme: dark` with the dealt `--p-inv-*` tokens and a dark basemap tint (this was
  D2 in the front-end plan).
- **Medium: small text is set in px, so a browser text-size setting doesn't reach it.** **What:**
  row details 13 px, footer 12 px, tabs 13 px; `accessibility.md` asks for text enlargeable to
  200%. **Fix:** rem units for type, and check the layout at 200%.
- **Medium: "likely" green text is 4.31:1** in the answer line, where it is 15 px semibold (small
  text needs 4.5:1). **Fix:** #3a7550 (about 4.7:1). The row figures are 20 px semibold, which counts as large
  text, so they pass.
- **Medium: inactive tab text is 4.46:1.** **Fix:** #5e5e5e.
- **Medium: tab labels.** **Why:** `tab-bars.md`: "Use single words whenever possible." The labels
  are "Get a bike", "Drop off", "Explore the city", and on a 375 px phone the third is tight.
  **Fix:** "Ride", "Dock", "Explore" (or keep the verbs and shorten only "Explore the city").
- **Medium: nothing to look at for the first ~2 s.** **What:** the map has no dots until the
  outlook arrives, and it's slow on the first call after each poll (see 2.1). **Why:**
  `loading.md`: "Show something as soon as possible." **Fix:** compute the outlook ahead of time
  (2.1), and show the stations' last known state until it lands.
- **Low: the frosted panels with Reduce Transparency on.** **Fix:**
  `@media (prefers-reduced-transparency: reduce)` makes the panels opaque.

### Craft notes
The boldness sits in one place, the answer sentence, and the map and list stay quiet. That's
right for a utility. Remove one accessory: the warm-up line could go once the forecast settles
(planned for about Dec 7).

### What works
- **Location permission is asked only when needed, with the reason in plain words** ("Your
  location stays on this phone"), matching `privacy.md`: "Request permission only when your app
  clearly needs access". The location really never leaves the device.
- **Never colour alone:** every chance is printed, and near-certain reads "99%+".
- **Plain wording:** errors that explain, buttons that say what they do, and one name per action.

---

## 2. Engineering review (code-review, diagnosing-bugs, codebase-design)

Run inline with the code-review method. The full skill expects an issue tracker set up by
`/setup-matt-pocock-skills`, which asks you about your tracker and labels, and parallel
sub-agents; neither has been set up yet.

### 2.1 Spec (RIDER_USE_CASES.md)
- **Met:** use cases 1–5; location on the device; best bet at ≥90%; drop-off at arrival time with
  a backup; pins; e-bike filter; "Done when" for use case 1.
- **Not met: "the first screen usable within 2 seconds".** **What:** each new poll (every
  minute) invalidates the outlook cache, and the next request rebuilds 1,076 station chains in
  about 2 s. Two requests arriving together both rebuild. **Fix:** rebuild in a background thread
  when a new poll lands, serve the last outlook meanwhile, and put a lock round the rebuild.
- **Use case 1, step 4 not built:** the alert when your best bet drops below 70% while you walk.
  The data refreshes, but nothing tells you.

### 2.2 Probable bug (found by reading the code; no feedback loop built yet)
- **The rider map can move while you're panning it.** `RiderMap.tsx` refits the camera whenever
  `plan.best?.station.id` changes. The outlook refreshes every minute, so if the best bet changes
  (a station drops under 90%), the map jumps back to frame it, even mid-pan. **Loop to confirm
  (diagnosing-bugs, Phase 1):** a test that rerenders the map with a changed outlook and checks
  that `fitBounds` isn't called after the person has moved the map. **Fix:** refit only when
  where you are or where you're going changes, or on "Use my location", plus once when the first
  best bet arrives.

### 2.3 Standards (smell baseline; no repo coding standards document exists)
- **Possible Duplicated Code:** polling every minute while the tab is visible is written twice
  (`MapAppContext.tsx` live effect, `RiderContext.tsx`). → one `usePolling(load, ms)` hook.
- **Possible Divergent Change:** `src/live/store.py` (410 lines) reads files, caches, and builds
  four different payloads; it changes for unrelated reasons. → split file access and caching from
  the payload builders.
- **Possible Mysterious Name:** `fc`, `frow`, `av`, `st` in `store.py`. → `forecast`, `row`,
  `outlook`, `status`.
- **Possible Data Clumps:** `(bikes, docks, dep_rate, arr_rate)` travels through every
  availability function. → a small `StationState` type.

### 2.4 Tests
Pure logic is covered (rider maths, chains, estimator, endpoints). Not covered: the React state
(`RiderContext`, `useRiderPlan`), the camera behaviour above, and any end-to-end path (open → set
location → answer). One Playwright-style test of that path would have caught the fixes made by
hand this week (the doubled full stop, the sheet staying open across tabs).

---

## 3. Context engineering (context-engineering-collection)

About how sessions on this project use context.

- **No project `CLAUDE.md`.** Every session re-derives the layout, the commands (port 8001, the
  pull script, Python one-liners on Windows), and the gotchas (PowerShell quoting, the taste gate,
  the skills staying uncommitted). `PROJECT_CONTEXT.md` is long and partly dated. **Fix:** a short
  `CLAUDE.md` (under about 80 lines) with the commands, the folder map, the conventions and
  the gotchas, pointing to the long documents rather than copying them (the filesystem-context
  skill's progressive disclosure).
- **The project memory is one ever-growing paragraph.** `project-state-2026-11.md` mixes results,
  pipeline state and user decisions in one line that is over 3,000 characters. **Fix:** split it
  into one fact per file (v2026 model results, live pipeline, rider app, user decisions), each with
  a one-line index entry.
- **The installed context-engineering skill pollutes context.** It copied the whole repository
  (522 files, its own `CLAUDE.md` and `AGENTS.md`); reading anything in that folder loaded its
  `CLAUDE.md`, written for working on *that* repo, into this session. That's the
  instruction-surface problem the collection itself warns about. **Fix:** keep only the sub-skills
  that are useful here (`context-optimization`, `memory-systems`, `filesystem-context`) and delete
  the repo's own `CLAUDE.md`, `AGENTS.md`, `researcher/` and `examples/` from the installed copy.
- **Large tool output.** Long command output (the skills installer's spinner, `--list` dumps)
  went straight into context. **Fix:** filter at the source (`grep`, `tail`), as most commands
  here already do.

---

## 4. Film (lemo-opuscar)

Not an audit tool: it makes short films in code. The fit here is a 30–45 s explainer of the app
(the time-lapse city and "walk 2 min to…"). The "Satellite Briefing" style suits a map product.
It would replace front-end plan item A5 (record a clip). Setup clones its library into
`~/lemo-opuscar` and installs Node, Python and headless-browser packages (a few minutes; ffmpeg
needed). Not run: it downloads and installs software, so it waits for your OK.

---

## Suggested order
1. The tap targets and map contrast (Critical, under an hour).
2. The camera bug, with its test.
3. The background outlook rebuild (meets the 2-second spec).
4. The resizable phone sheet, then dark mode.
5. `CLAUDE.md` and the split memory; slim down the installed context-engineering skill.
6. The smells (`usePolling`, the `store.py` split) when that code is next touched.
7. The explainer film, if you want one.

---

## 5. Second audit: Ponytail and Graphify (2026-12-01)

Ponytail's repo audit (with a local Graphify code graph: 1,766 nodes, 109 communities, no model
calls) found 11 issues; all are fixed.

| # | Finding | Fix |
|---|---|---|
| 1 | Availability cache ignored new forecasts (a rename typo) | the duplicate path that held it was deleted (5) |
| 2 | A half-written poll file could crash the live endpoints | atomic writes (temp file, then `os.replace`) in the poller and in all four forecast-job writes |
| 3 | "E-bikes only" showed the chance of any bike as if it were an e-bike forecast | the answer and list say "N e-bikes now"; the chance is labelled "any bike" |
| 4 | The forecast-history cache grew by a day forever | keeps only the day shown and its neighbours (thread-safe: a copy of the keys, `pop`) |
| 5 | Every poll computed the station chances twice, one copy unused | `availability()`/`outlook_table` and the unused API fields removed; first `/api/live` 0.38 s |
| 6 | The API image installed notebook and old POC packages | `requirements-api.txt` for the image; shap, matplotlib, seaborn, streamlit, statsmodels, jupyter, ipykernel removed |
| 7 | About 2,700 lines of 2024 POC code | deleted (git tag `poc-2024`); the station fetch moved into `src/v2026/app_prep.py` |
| 8 | No test caught finding 1 | `test_outlook_follows_a_new_forecast_not_only_a_new_poll` |
| 9 | The live `hourly_departures()` name collided with the trip table | renamed `hourly_flow()`, file `derived/hourly_flow.parquet` |
| 10 | The repeated 1 AM when clocks fall back | floored in UTC, and the hour is left out. Writing the test showed it was worse: flooring local time *raised* on that hour, so the job and the API would have crashed for it |
| 11 | `RiderPanel.tsx` held eight components | split into `RiderParts`, `StationSheet`, `DropPanel` and `lib/riderText.ts` |

Found while fixing: the forecast job crashed when no station had history (after a long outage); it
now writes an empty forecast instead. Ponytail's change review then found the cache-trim race (fixed).

Deployed: the forecast job (verified: no errors, `hourly_flow.parquet` written), and the poller's
atomic write. Checked 2026-12-02: the VM's poller code matches the repo file for file, the poller
restarted at 18:39:13 UTC on Dec 1, three seconds after the new `write.py` landed, so it runs the
atomic write; no temp files left behind; the old `derived/hourly_departures.parquet` is gone.
