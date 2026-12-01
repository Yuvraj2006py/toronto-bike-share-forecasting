import type { ReactNode } from 'react'
import { warmup } from '../../lib/live'
import type { OutlookStation } from '../../lib/rider'
import { chanceAt, confidence, fmtPct, shortName, walkMinutes } from '../../lib/rider'
import { stock } from '../../lib/riderText'
import { useRider } from '../../state/RiderContext'
import type { RiderPlan } from '../../state/useRiderPlan'
import { LiveBadge } from '../LiveBadge'

/** Pieces every rider view shares: the chance figure, the answer sentence, pins and the foot. */

export function Chance({ p }: { p: number | null }) {
  return <span className="chance num" data-c={confidence(p)}>{fmtPct(p)}</span>
}

export function Answer({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="rider-answer">
      <h1 id="rider-answer" aria-live="polite" data-enter-whole>{title}</h1>
      {children}
    </div>
  )
}

export function LocateIcon() {
  return (
    <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">
      <circle cx="8" cy="8" r="3" fill="currentColor" />
      <circle cx="8" cy="8" r="5.5" fill="none" stroke="currentColor" strokeWidth="1.4" />
      <path d="M8 0.8v2M8 13.2v2M0.8 8h2M13.2 8h2" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
    </svg>
  )
}

export function Pins({ plan }: { plan: RiderPlan }) {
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

export function Footer() {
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
