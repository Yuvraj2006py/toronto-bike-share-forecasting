import type { OutlookStation } from '../../lib/rider'
import { chanceAt, fmtMin, trendWord, walkMinutes } from '../../lib/rider'
import { useRider } from '../../state/RiderContext'
import type { RiderPlan } from '../../state/useRiderPlan'
import { Chance } from './RiderParts'

/** One station: what it holds now, its chances over the hour, directions and pin. */
export function StationSheet({ s, plan }: { s: OutlookStation; plan: RiderPlan }) {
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
