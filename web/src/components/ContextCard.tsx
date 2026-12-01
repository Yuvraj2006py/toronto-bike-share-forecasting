import { useState } from 'react'
import { dayType, dayTypeLabel, fmt, fmtCount, precipLabel, tempLabel, windLabel } from '../lib/context'
import { formatClock, formatDay, formatHour } from '../lib/hour'
import { useFloatingPanel } from '../lib/useFloatingPanel'
import { useMapApp } from '../state/MapAppContext'
import { Grip } from './Grip'

function Chevron({ open }: { open: boolean }) {
  return (
    <svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true">
      <path
        d={open ? 'M4 10l4-4 4 4' : 'M4 6l4 4 4-4'}
        fill="none"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  )
}

export function ContextCard() {
  const { state, actions, meta } = useMapApp()
  const [detailsOpen, setDetailsOpen] = useState(false)
  const [panelRef, panel] = useFloatingPanel<HTMLElement>('context')
  const data = meta.mapData
  const ctx = data?.context ?? null
  const stats = data?.stats ?? null
  const collapsed = state.contextCollapsed

  const windowLabel = state.meta?.window_label ?? 'the test window'
  const origin =
    meta.isNow && state.clockLocal
      ? `Your clock reads ${formatClock(state.clockLocal)}, so the map shows the same weekday and hour from the ${windowLabel} test window.`
      : `You picked this hour from the ${windowLabel} test window.`

  if (collapsed) {
    return (
      <button
        type="button"
        className="edge-tab edge-tab--left panel"
        onClick={() => actions.setContextCollapsed(false)}
        aria-expanded={false}
        aria-controls="context-panel"
      >
        <span className="edge-tab__time num">{ctx ? formatHour(ctx.hour_ts) : '—'}</span>
        <span className="edge-tab__label">Hour and weather</span>
      </button>
    )
  }

  return (
    <section
      ref={panelRef}
      style={panel.style}
      className="hero panel context"
      id="context-panel"
      data-enter
      data-moved={panel.moved || undefined}
      aria-labelledby="hero-title"
    >
      <header className="panel__bar">
        <Grip panel={panel} label="the hour card" />
        <span className="panel__spacer" />
        <button
          type="button"
          className="btn btn--ghost btn--icon panel__hide"
          onClick={() => actions.setContextCollapsed(true)}
          aria-label="Hide the hour card"
          title="Hide to free the map"
        >
          <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">
            <path d="M3.5 8h9M3.5 8l3-3M3.5 8l3 3" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        </button>
      </header>

      <h1 id="hero-title" className="context__time" aria-live="polite">
        <span className="context__hour num">{ctx ? `${formatHour(ctx.hour_ts)}.` : '—'}</span>
        <span className="context__title">
          Next-hour departures at {stats ? stats.stations_on_map.toLocaleString('en-CA') : '1,000+'} Toronto stations.
        </span>
      </h1>
      <p className="context__day">{ctx ? formatDay(ctx.hour_ts) : 'Loading the city…'}</p>
      <p className="context__total num" aria-live="polite">
        {stats ? <><strong>{fmtCount(stats.predicted_total)}</strong> bikes expected to leave this hour.</> : ' '}
      </p>

      <p className="context__weather num" aria-label="Conditions the forecast used">
        {ctx ? (
          <>
            {tempLabel(ctx.temp_c)}, {precipLabel(ctx.precip_mm).toLowerCase()}, {windLabel(ctx.wind_speed_kmh)}.{' '}
            <span data-tone={dayType(ctx)}>{dayTypeLabel(dayType(ctx))}.</span>
          </>
        ) : '—'}
      </p>

      <button
        type="button"
        className="context__more"
        aria-expanded={detailsOpen}
        onClick={() => setDetailsOpen((v) => !v)}
      >
        <Chevron open={detailsOpen} />
        {detailsOpen ? 'Less about this hour' : 'About this hour'}
      </button>

      {detailsOpen && (
        <div className="context__details">
          <p className="context__origin">{origin}</p>
          <dl className="totals">
            <div>
              <dt>Predicted rides</dt>
              <dd className="num">{stats ? fmt(stats.predicted_total, 0) : '—'}</dd>
            </div>
            <div>
              <dt>Actual rides</dt>
              <dd className="num">{stats ? fmt(stats.actual_total, 0) : '—'}</dd>
            </div>
            <div>
              <dt>Stations</dt>
              <dd className="num">{stats ? stats.stations_on_map : '—'}</dd>
            </div>
          </dl>
        </div>
      )}
    </section>
  )
}
