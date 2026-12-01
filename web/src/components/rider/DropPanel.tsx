import { fmtMin, fmtPct, shortName } from '../../lib/rider'
import { clockIn, endSentence, plural } from '../../lib/riderText'
import { useRider } from '../../state/RiderContext'
import type { RiderPlan } from '../../state/useRiderPlan'
import { Answer, Chance, Pins } from './RiderParts'

/** "Drop off": the dock most likely to have space when you arrive, a backup, and the trip. */
export function DropPanel({ plan }: { plan: RiderPlan }) {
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
