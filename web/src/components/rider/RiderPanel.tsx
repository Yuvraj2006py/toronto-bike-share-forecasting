import type { ReactNode } from 'react'
import { warmup } from '../../lib/live'
import type { Option, OutlookStation } from '../../lib/rider'
import { chanceAt, confidence, fmtMin, fmtPct, shortName, trendWord, walkMinutes } from '../../lib/rider'
import { useRider } from '../../state/RiderContext'
import type { RiderPlan } from '../../state/useRiderPlan'
import { useRiderPlan } from '../../state/useRiderPlan'
import { useFloatingPanel } from '../../lib/useFloatingPanel'
import { Grip } from '../Grip'
import { LiveBadge } from '../LiveBadge'

const clockIn = (minutes: number) =>
  new Date(Date.now() + minutes * 60_000).toLocaleTimeString('en-CA', { hour: 'numeric', minute: '2-digit' })

/** "12:29 p.m." already ends a sentence; anything else gets its full stop. */
const endSentence = (text: string) => (text.endsWith('.') ? text : `${text}.`)

function plural(n: number, word: string) {
  return `${n} ${word}${n === 1 ? '' : 's'}`
}

function stock(s: OutlookStation) {
  const e = s.ebikes > 0 ? `, ${plural(s.ebikes, 'e-bike')}` : ''
  return `${plural(s.bikes, 'bike')}${e} now`
}

function Chance({ p }: { p: number | null }) {
  return <span className="chance num" data-c={confidence(p)}>{fmtPct(p)}</span>
}

function LocateIcon() {
  return (
    <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">
      <circle cx="8" cy="8" r="3" fill="currentColor" />
      <circle cx="8" cy="8" r="5.5" fill="none" stroke="currentColor" strokeWidth="1.4" />
      <path d="M8 0.8v2M8 13.2v2M0.8 8h2M13.2 8h2" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
    </svg>
  )
}

function StationRow({ o, onSelect, best }: { o: Option; onSelect: (id: number) => void; best: boolean }) {
  const s = o.station
  const t = trendWord(s.trend)
  return (
    <li>
      <button type="button" className="rider-row" data-best={best || undefined} onClick={() => onSelect(s.id)}
        aria-label={`${s.name}, ${fmtMin(o.walkMin)} walk, ${fmtPct(o.chance)} chance of a bike when you arrive, ${stock(s)}`}>
        <span className="rider-row__name">{s.name}</span>
        <Chance p={o.chance} />
        <span className="rider-row__meta num">
          {fmtMin(o.walkMin)} walk, {stock(s)}
          {t && <span className="rider-row__trend" data-t={t}>, {t}</span>}
        </span>
      </button>
    </li>
  )
}

function Footer() {
  const { state } = useRider()
  const live = state.outlook?.live
  const warm = warmup(live)
  return (
    <footer className="rider-foot">
      {live && <LiveBadge live={live} />}
      {warm.warming && (
        <p>Forecasts are still learning this week, so chances may run a little high.</p>
      )}
      <p className="rider-foot__credit">
        <a className="link" href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">© OpenStreetMap</a>,{' '}
        <a className="link" href="https://openfreemap.org/" target="_blank" rel="noreferrer">OpenFreeMap</a>, data{' '}
        <a className="link" href="https://bikesharetoronto.com/" target="_blank" rel="noreferrer">Bike Share Toronto</a>
      </p>
    </footer>
  )
}

function Pins({ plan }: { plan: RiderPlan }) {
  const { state, actions } = useRider()
  const pinned = state.pins.map((id) => plan.byId.get(id)).filter((s): s is OutlookStation => !!s)
  if (!pinned.length) return null
  return (
    <section className="rider-pins" aria-labelledby="pins-title">
      <h2 id="pins-title" className="rider-h2">Your stations</h2>
      <ul>
        {pinned.map((s) => {
          const walk = state.here ? walkMinutes(state.here, s) : 15
          const p = chanceAt(s.p_bike, s.bikes > 0, walk, plan.step)
          return (
            <li key={s.id}>
              <button type="button" className="rider-pin" onClick={() => actions.select(s.id)}>
                <span className="rider-row__name">{shortName(s.name)}</span>
                <span className="num">{stock(s)}</span>
                <Chance p={p} />
              </button>
            </li>
          )
        })}
      </ul>
    </section>
  )
}

/** The answer sentence: where to walk, said once, plainly. */
function NearAnswer({ plan }: { plan: RiderPlan }) {
  const { state, actions } = useRider()
  if (state.error && !state.outlook) {
    return (
      <Answer title="Live station data isn't reachable right now.">
        <p>{state.error.message}</p>
        <button type="button" className="btn btn--primary" onClick={actions.retry}>Try again</button>
      </Answer>
    )
  }
  if (!state.here) {
    const denied = state.locStatus === 'denied' || state.locStatus === 'unavailable'
    return (
      <Answer title="Find a bike near you.">
        <p>
          {denied
            ? 'Location is off for this site. Tap the map where you are instead.'
            : 'Share your location, or tap the map where you are. Your location stays on this phone.'}
        </p>
        {!denied && (
          <button type="button" className="btn btn--primary rider-locate" onClick={actions.locate} disabled={state.locStatus === 'asking'}>
            <LocateIcon />
            {state.locStatus === 'asking' ? 'Finding you' : 'Use my location'}
          </button>
        )}
      </Answer>
    )
  }
  if (!state.outlook) return <Answer title="Checking stations near you." />
  const { best, nearestRisky } = plan
  if (!best) {
    return (
      <Answer title={state.ebike ? 'No e-bikes within a 15-minute walk.' : 'No stations within a 15-minute walk.'}>
        <p>{state.ebike ? 'Turn off the e-bike filter to see every bike.' : 'Tap the map closer to a station.'}</p>
      </Answer>
    )
  }
  const sure = (best.chance ?? 0) >= 0.9
  return (
    <Answer title={`Walk ${fmtMin(best.walkMin)} to ${shortName(best.station.name)}.`}>
      <p className="rider-answer__fact">
        <Chance p={best.chance} /> {sure ? 'chance a bike is there when you arrive.' : 'chance of a bike when you arrive, the best nearby.'}{' '}
        {stock(best.station)[0]?.toUpperCase()}{stock(best.station).slice(1)}.
      </p>
      {nearestRisky && (
        <p className="rider-answer__why">
          {shortName(nearestRisky.station.name)} is closer, but only {fmtPct(nearestRisky.chance)} likely to have a bike by then.
        </p>
      )}
    </Answer>
  )
}

function Answer({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="rider-answer">
      <h1 id="rider-answer" aria-live="polite" data-enter-whole>{title}</h1>
      {children}
    </div>
  )
}

function NearPanel({ plan }: { plan: RiderPlan }) {
  const { state, actions } = useRider()
  return (
    <>
      <NearAnswer plan={plan} />
      {state.here && (
        <div className="rider-tools">
          {state.hereSource !== 'gps' && (
            <button type="button" className="btn btn--secondary" onClick={actions.locate}>
              <LocateIcon /> Use my location
            </button>
          )}
          <label className="rider-toggle">
            <input type="checkbox" checked={state.ebike} onChange={(e) => actions.setEbike(e.target.checked)} />
            <span>E-bikes only</span>
          </label>
        </div>
      )}
      <Pins plan={plan} />
      {plan.options.length > 0 && (
        <section aria-labelledby="near-title">
          <h2 id="near-title" className="rider-h2">Stations near you</h2>
          <ol className="rider-list">
            {plan.options.slice(0, 8).map((o) => (
              <StationRow key={o.station.id} o={o} best={o.station.id === plan.best?.station.id} onSelect={actions.select} />
            ))}
          </ol>
        </section>
      )}
    </>
  )
}

function DropPanel({ plan }: { plan: RiderPlan }) {
  const { state, actions } = useRider()
  if (!state.dest) {
    return (
      <>
        <Answer title="Where are you riding to?">
          <p>Tap the map near where you're going. You'll see the docks most likely to have space when you get there.</p>
        </Answer>
        <Pins plan={plan} />
      </>
    )
  }
  const { main, backup } = plan.dock
  if (!main) {
    return (
      <Answer title="No docks within an 8-minute walk of that spot.">
        <p>Tap the map closer to a station.</p>
      </Answer>
    )
  }
  const pick = plan.best
  const rideMin = main.arriveMin - (pick ? pick.walkMin + 1 : 0)
  return (
    <>
      <Answer title={`Dock at ${shortName(main.station.name)}.`}>
        <p className="rider-answer__fact">
          <Chance p={main.chance} /> chance of a free dock when you arrive, around {endSentence(clockIn(main.arriveMin))}{' '}
          It's a {fmtMin(main.walkFromMin)} walk from where you're going.
        </p>
        {backup && (
          <p className="rider-answer__why">If it's full: {shortName(backup.station.name)}, {fmtPct(backup.chance)}.</p>
        )}
      </Answer>
      <section aria-labelledby="trip-title">
        <h2 id="trip-title" className="rider-h2">Your trip</h2>
        <ol className="rider-trip">
          {pick && state.here && (
            <li><span>Walk {fmtMin(pick.walkMin)} to {shortName(pick.station.name)}</span><Chance p={pick.chance} /></li>
          )}
          {!state.here && <li><span>Start from a bike near you</span><button type="button" className="link-btn" onClick={actions.locate}>Use my location</button></li>}
          <li><span>Ride about {fmtMin(rideMin)}</span></li>
          <li><span>Dock at {shortName(main.station.name)}</span><Chance p={main.chance} /></li>
          <li><span>Walk {fmtMin(main.walkFromMin)} to where you're going</span></li>
        </ol>
      </section>
      <section aria-labelledby="docks-title">
        <h2 id="docks-title" className="rider-h2">Docks near where you're going</h2>
        <ol className="rider-list">
          {plan.docks.slice(0, 6).map((d) => (
            <li key={d.station.id}>
              <button type="button" className="rider-row" data-best={d === main || undefined} onClick={() => actions.select(d.station.id)}
                aria-label={`${d.station.name}, ${fmtPct(d.chance)} chance of a free dock when you arrive`}>
                <span className="rider-row__name">{d.station.name}</span>
                <Chance p={d.chance} />
                <span className="rider-row__meta num">{fmtMin(d.walkFromMin)} from your stop, {plural(d.station.docks, 'free dock')} now</span>
              </button>
            </li>
          ))}
        </ol>
      </section>
    </>
  )
}

function StationSheet({ s, plan }: { s: OutlookStation; plan: RiderPlan }) {
  const { mode, state, actions } = useRider()
  const pinned = state.pins.includes(s.id)
  const walk = state.here ? walkMinutes(state.here, s) : null
  const t = trendWord(s.trend)
  const at = (grid: number[] | null, has: boolean, m: number) => chanceAt(grid, has, m, plan.step)
  const directions = `https://www.google.com/maps/dir/?api=1&destination=${s.lat},${s.lon}&travelmode=walking`
  return (
    <div className="rider-sheet">
      <button type="button" className="btn btn--ghost rider-back" onClick={() => actions.select(null)}>
        <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true"><path d="M10 3.5 5.5 8l4.5 4.5" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" /></svg>
        Back to the list
      </button>
      <h1 id="rider-answer" className="rider-sheet__title" data-enter-whole>{s.name}</h1>
      {!s.renting ? (
        <p>This station isn't renting right now.</p>
      ) : (
        <>
          <p className="rider-sheet__stock num">
            <strong>{s.bikes}</strong> {s.bikes === 1 ? 'bike' : 'bikes'}
            {s.ebikes > 0 && <> ({s.ebikes} electric)</>} and <strong>{s.docks}</strong> free {s.docks === 1 ? 'dock' : 'docks'} now{t ? `, ${t}` : ''}.
          </p>
          {walk !== null && mode === 'near' && (
            <p className="rider-answer__fact">
              {fmtMin(walk)} walk. <Chance p={at(s.p_bike, s.bikes > 0, walk)} /> chance a bike is there when you arrive.
            </p>
          )}
          <table className="rider-odds">
            <caption className="visually-hidden">Chance of a bike and of a free dock over the next hour</caption>
            <thead><tr><th scope="col">In</th><th scope="col">A bike</th><th scope="col">A free dock</th></tr></thead>
            <tbody>
              {[15, 30, 60].map((m) => (
                <tr key={m}>
                  <th scope="row" className="num">{m} min</th>
                  <td><Chance p={at(s.p_bike, s.bikes > 0, m)} /></td>
                  <td><Chance p={at(s.p_dock, s.docks > 0, m)} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
      <div className="rider-tools">
        <a className="btn btn--primary" href={directions} target="_blank" rel="noreferrer">Walk there</a>
        <button type="button" className="btn btn--secondary" aria-pressed={pinned} onClick={() => actions.togglePin(s.id)}>
          {pinned ? 'Unpin station' : 'Pin station'}
        </button>
      </div>
    </div>
  )
}

export function RiderPanel() {
  const { mode, state } = useRider()
  const plan = useRiderPlan()
  const selected = state.selected !== null ? plan.byId.get(state.selected) ?? null : null
  // phone: a bottom sheet with a grabber and three heights (pull it down to see more map)
  const [panelRef, panel] = useFloatingPanel<HTMLElement>('rider', { sheet: true, desktopQuery: '(min-width: 900px)', float: false })
  return (
    <section ref={panelRef} style={panel.style} data-mode={panel.mode} className="hero rider-panel panel" data-enter
      aria-labelledby="rider-answer" data-loading={(state.loading && !state.outlook) || undefined}>
      {panel.mode === 'sheet' && <div className="rider-grab"><Grip panel={panel} label="the station list" /></div>}
      <div className="rider-panel__scroll">
        <div className="rider-panel__body">
          {selected ? <StationSheet s={selected} plan={plan} /> : mode === 'dropoff' ? <DropPanel plan={plan} /> : <NearPanel plan={plan} />}
        </div>
        <Footer />
      </div>
    </section>
  )
}
