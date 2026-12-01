import type { Option } from '../../lib/rider'
import { fmtMin, fmtPct, shortName, trendWord } from '../../lib/rider'
import { capitalize, stock } from '../../lib/riderText'
import { useFloatingPanel } from '../../lib/useFloatingPanel'
import { useRider } from '../../state/RiderContext'
import type { RiderPlan } from '../../state/useRiderPlan'
import { useRiderPlan } from '../../state/useRiderPlan'
import { Grip } from '../Grip'
import { DropPanel } from './DropPanel'
import { Answer, Chance, Footer, LocateIcon, Pins } from './RiderParts'
import { StationSheet } from './StationSheet'

// With the e-bike filter on, the list shows e-bike counts, but the chance is still for any bike:
// there is no e-bike forecast yet, and the wording says so rather than implying one.

function StationRow({ o, onSelect, best, ebike }: { o: Option; onSelect: (id: number) => void; best: boolean; ebike: boolean }) {
  const s = o.station
  const t = trendWord(s.trend)
  const what = ebike ? 'any bike' : 'a bike'
  return (
    <li>
      <button type="button" className="rider-row" data-best={best || undefined} onClick={() => onSelect(s.id)}
        aria-label={`${s.name}, ${fmtMin(o.walkMin)} walk, ${fmtPct(o.chance)} chance of ${what} when you arrive, ${stock(s, ebike)}`}>
        <span className="rider-row__name">{s.name}</span>
        <Chance p={o.chance} />
        <span className="rider-row__meta num">
          {fmtMin(o.walkMin)} walk, {stock(s, ebike)}
          {t && <span className="rider-row__trend" data-t={t}>, {t}</span>}
        </span>
      </button>
    </li>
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
  if (state.ebike) {
    return (
      <Answer title={`Walk ${fmtMin(best.walkMin)} to ${shortName(best.station.name)}.`}>
        <p className="rider-answer__fact">{capitalize(stock(best.station, true))}.</p>
        <p className="rider-answer__why">
          E-bikes go fast, and there's no e-bike forecast yet: the <Chance p={best.chance} /> is the chance of any bike when you arrive.
        </p>
      </Answer>
    )
  }
  const sure = (best.chance ?? 0) >= 0.9
  return (
    <Answer title={`Walk ${fmtMin(best.walkMin)} to ${shortName(best.station.name)}.`}>
      <p className="rider-answer__fact">
        <Chance p={best.chance} /> {sure ? 'chance a bike is there when you arrive.' : 'chance of a bike when you arrive, the best nearby.'}{' '}
        {capitalize(stock(best.station))}.
      </p>
      {nearestRisky && (
        <p className="rider-answer__why">
          {shortName(nearestRisky.station.name)} is closer, but only {fmtPct(nearestRisky.chance)} likely to have a bike by then.
        </p>
      )}
    </Answer>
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
          <h2 id="near-title" className="rider-h2">{state.ebike ? 'Stations with an e-bike now' : 'Stations near you'}</h2>
          <ol className="rider-list">
            {plan.options.slice(0, 8).map((o) => (
              <StationRow key={o.station.id} o={o} best={o.station.id === plan.best?.station.id} onSelect={actions.select} ebike={state.ebike} />
            ))}
          </ol>
          {state.ebike && <p className="rider-note">Chances are for any bike; e-bike counts are right now.</p>}
        </section>
      )}
    </>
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
