import { useEffect, useMemo, useRef, useState } from 'react'
import { usePrefersDark } from '../lib/basemap'
import type { ReactNode, Ref, RefObject } from 'react'
import type { StationAccuracy, StationFeature, StationResponse } from '../api/types'
import { colorFor } from '../lib/colors'
import { fmt, fmtCount, precipLabel, tempLabel, windLabel } from '../lib/context'
import { formatHour } from '../lib/hour'
import type { FloatingPanel } from '../lib/useFloatingPanel'
import { useFloatingPanel } from '../lib/useFloatingPanel'
import { dataOf, useMapApp } from '../state/MapAppContext'
import { Grip } from './Grip'
import { Sparkline } from './Sparkline'

function errorPhrase(pred: number | null, actual: number | null): string {
  if (pred === null || actual === null) return 'n/a'
  const diff = pred - actual
  if (Math.abs(diff) < 0.5) return 'within half a ride'
  return `${Math.abs(diff).toFixed(1)} ${diff > 0 ? 'over' : 'under'}`
}

function pct(a: number, b: number): string {
  const d = ((a - b) / b) * 100
  return `${d > 0 ? '+' : ''}${d.toFixed(0)}%`
}

function Icon({ d }: { d: string }) {
  return (
    <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">
      <path d={d} fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}
const HIDE_ICON = 'M12.5 8h-9M12.5 8l-3-3M12.5 8l-3 3'
const CLOSE_ICON = 'M3.5 3.5l9 9m0-9l-9 9'

/** Shared frame for the list and the station panel: one floating card, one header bar. */
function SideFrame({ panelRef, panel, id, className, labelledBy, gripLabel, title, titleRef, meta, actions, loading, open, children }: {
  panelRef: RefObject<HTMLElement | null>
  panel: FloatingPanel
  id: string
  className: string
  labelledBy: string
  gripLabel: string
  title: ReactNode
  titleRef?: Ref<HTMLParagraphElement>
  meta?: ReactNode
  actions: ReactNode
  loading?: boolean
  open?: boolean
  children: ReactNode
}) {
  return (
    <section
      ref={panelRef}
      style={panel.style}
      className={`panel side ${className}`}
      id={id}
      aria-labelledby={labelledBy}
      data-loading={loading || undefined}
      data-open={open || undefined}
      data-moved={panel.moved || undefined}
      data-mode={panel.mode}
    >
      <header className="panel__bar side__bar">
        <Grip panel={panel} label={gripLabel} />
        <div className="side__heading">
          <p className="side__title" id={labelledBy} role="heading" aria-level={2} ref={titleRef} tabIndex={titleRef ? -1 : undefined}>
            {title}
          </p>
          {meta && <p className="side__meta">{meta}</p>}
        </div>
        <div className="side__actions">{actions}</div>
      </header>
      <div className="side__body">{children}</div>
    </section>
  )
}

function TrackRecord({ acc, windowLabel }: { acc: StationAccuracy; windowLabel: string }) {
  const baseName = acc.baseline === 'station_how_4w' ? 'the 4-week average' : 'copying last week'
  const better = acc.gbm_mae !== null && acc.baseline_mae !== null && acc.gbm_mae < acc.baseline_mae
  return (
    <section className="block" aria-labelledby="track-title">
      <h3 id="track-title">Track record, {windowLabel}</h3>
      <dl className="facts">
        <div><dt>Model is usually off by</dt><dd className="num">{fmt(acc.gbm_mae, 2)} rides/h</dd></div>
        <div><dt>{better ? 'Better than' : 'Compared with'} {baseName}</dt><dd className="num">{fmt(acc.baseline_mae, 2)} rides/h</dd></div>
        <div>
          <dt>Rides predicted / actual</dt>
          <dd className="num">
            {fmtCount(acc.predicted_total)} / {fmtCount(acc.actual_total)}
            {acc.predicted_total !== null && acc.actual_total ? <span className="facts__aside"> {pct(acc.predicted_total, acc.actual_total)}</span> : null}
          </dd>
        </div>
      </dl>
    </section>
  )
}

function StationRows({ rows, scaleMax, onSelect }: {
  rows: StationFeature[]
  scaleMax: number
  onSelect: (id: number) => void
}) {
  const top = rows[0]?.properties.gbm_pred ?? 0
  const dark = usePrefersDark()
  return (
    <ol className="busiest" id="station-list">
      {rows.map((f) => {
        const v = f.properties.gbm_pred ?? 0
        return (
          <li key={f.properties.station_id}>
            <button
              type="button"
              className="busiest__row"
              aria-label={`${f.properties.name}, ${fmt(f.properties.gbm_pred)} expected departures`}
              onClick={() => onSelect(f.properties.station_id)}
            >
              <span className="busiest__rank num" aria-hidden="true" />
              <span className="busiest__name">
                {f.properties.name}
                {f.properties.bikes != null && (
                  <span className="busiest__stock num" data-empty={f.properties.bikes === 0 || undefined}>
                    {f.properties.bikes} bike{f.properties.bikes === 1 ? '' : 's'} now
                  </span>
                )}
              </span>
              <span className="busiest__value num">{fmt(f.properties.gbm_pred)}</span>
              <span
                className="busiest__meter"
                aria-hidden="true"
                style={{ inlineSize: `${top > 0 ? Math.max(4, (v / top) * 100) : 0}%`, background: colorFor(v, scaleMax, dark) }}
              />
            </button>
          </li>
        )
      })}
    </ol>
  )
}

export function BusiestList() {
  const { state, actions, meta } = useMapApp()
  const [panelRef, panel] = useFloatingPanel<HTMLElement>('side', { sheet: true })
  const [query, setQuery] = useState('')
  const collapsed = state.sideCollapsed && !state.listOpen

  const rows = useMemo(() => {
    const needle = query.trim().toLowerCase()
    const features = meta.mapData?.features.features ?? []
    if (!needle) return meta.busiest
    return [...features]
      .filter((f) => f.properties.name.toLowerCase().includes(needle))
      .sort((a, b) => (b.properties.gbm_pred ?? 0) - (a.properties.gbm_pred ?? 0))
      .slice(0, 12)
  }, [meta.busiest, meta.mapData, query])

  if (collapsed) {
    return (
      <button
        type="button"
        id="busiest-panel"
        className="edge-tab edge-tab--right panel"
        onClick={() => actions.setSideCollapsed(false)}
        aria-expanded={false}
      >
        <span className="edge-tab__label">Busiest stations</span>
        <span className="edge-tab__meta num">{meta.busiest[0] ? fmt(meta.busiest[0].properties.gbm_pred) : '—'}</span>
      </button>
    )
  }

  return (
    <SideFrame
      panelRef={panelRef}
      panel={panel}
      id="busiest-panel"
      className="side--list"
      labelledBy="busiest-title"
      gripLabel="the station list"
      title="Busiest this hour"
      meta="Expected departures"
      open={state.listOpen}
      actions={
        <>
          <button type="button" className="btn btn--ghost btn--icon side__hide" onClick={() => actions.setSideCollapsed(true)} aria-label="Hide the station list" title="Hide to free the map">
            <Icon d={HIDE_ICON} />
          </button>
          <button type="button" className="btn btn--ghost btn--icon side__close" onClick={() => actions.setListOpen(false)} aria-label="Close the station list">
            <Icon d={CLOSE_ICON} />
          </button>
        </>
      }
    >
      <label className="side__search">
        <span className="visually-hidden">Search stations</span>
        <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true" className="side__search-icon">
          <circle cx="7" cy="7" r="4.5" fill="none" stroke="currentColor" strokeWidth="1.6" />
          <path d="M10.5 10.5 14 14" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
        </svg>
        <input
          type="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Find a station"
          autoComplete="off"
          enterKeyHint="search"
        />
      </label>

      {rows.length === 0 ? (
        <p className="side__hint">No station names match “{query.trim()}”.</p>
      ) : (
        <StationRows rows={rows} scaleMax={meta.scaleMax} onSelect={(id) => actions.select(id, 'list')} />
      )}
      <p className="side__hint">
        {query.trim()
          ? 'Ranked by expected departures.'
          : meta.isLive
            ? 'Select any column for its bikes right now, forecast and recent rides.'
            : 'Select any dot for its forecast, recent rides and track record.'}
      </p>
    </SideFrame>
  )
}

/** Live: what the station holds now and how full it is. */
function StockNow({ now, capacity }: { now: NonNullable<StationResponse['now']>; capacity: number | null }) {
  const total = capacity ?? now.bikes + now.docks
  const share = total > 0 ? now.bikes / total : 0
  const state = !now.renting ? 'closed' : now.bikes === 0 ? 'empty' : now.docks === 0 ? 'full' : 'ok'
  const label = { closed: 'Not renting right now', empty: 'No bikes right now', full: 'No free docks right now', ok: 'Right now' }[state]
  return (
    <div className="stock" data-state={state}>
      <p className="stock__label">{label}</p>
      <p className="stock__counts num">
        <strong>{now.bikes}</strong> bike{now.bikes === 1 ? '' : 's'} · <strong>{now.docks}</strong> free dock{now.docks === 1 ? '' : 's'}
      </p>
      <span className="stock__bar" aria-hidden="true">
        <span style={{ inlineSize: `${Math.round(share * 100)}%` }} />
      </span>
    </div>
  )
}

function LiveStationBody({ data }: { data: StationResponse }) {
  const { predictions: p, lags, context: ctx, station } = data
  return (
    <>
      {data.now && <StockNow now={data.now} capacity={station.capacity} />}
      <div className="forecast">
        <div className="figure">
          <span className="figure__value num">{fmt(p.gbm_pred)}</span>
          <span className="figure__label">bikes expected to leave, {formatHour(ctx.hour_ts)}</span>
          {p.gbm_median !== undefined && (
            <span className="figure__sub">
              Most likely exact count <strong className="num">{fmt(p.gbm_median ?? null, 0)}</strong>
            </span>
          )}
        </div>
      </div>
      <section className="block" aria-labelledby="spark-title">
        <h3 id="spark-title">Last 24 hours</h3>
        <Sparkline series={data.series} actualLabel="Estimated" />
        <p className="side__hint">Rides here are estimated from the feed's bike counts (the City publishes real trips months later).</p>
      </section>
      <section className="block" aria-labelledby="inputs-title">
        <h3 id="inputs-title">What the model looked at</h3>
        <dl className="facts">
          <div><dt>Previous hour</dt><dd className="num">{fmt(lags.lag_1h, 0)}</dd></div>
          <div><dt>Same hour yesterday</dt><dd className="num">{fmt(lags.lag_24h, 0)}</dd></div>
          <div><dt>Same hour last week</dt><dd className="num">{lags.lag_168h === null ? 'not yet' : fmt(lags.lag_168h, 0)}</dd></div>
          <div><dt>24-hour average</dt><dd className="num">{fmt(lags.roll_mean_24h, 2)}</dd></div>
          <div><dt>Weather forecast</dt><dd className="num">{tempLabel(ctx.temp_c)}, {precipLabel(ctx.precip_mm).toLowerCase()}, {windLabel(ctx.wind_speed_kmh)}</dd></div>
          <div><dt>Docks</dt><dd className="num">{station.capacity ?? 'n/a'}</dd></div>
        </dl>
      </section>
    </>
  )
}

function StationBody({ data, windowLabel }: { data: StationResponse; windowLabel: string }) {
  if (data.live) return <LiveStationBody data={data} />
  const { predictions: p, lags, context: ctx, station } = data
  const hasBaseline = p.station_how_4w !== undefined
  const basePred = hasBaseline ? (p.station_how_4w ?? null) : p.weekly_naive
  const baseLabel = hasBaseline ? 'the 4-week average' : 'copying last week'
  return (
    <>
      <div className="forecast">
        <div className="figure">
          <span className="figure__value num">{fmt(p.gbm_pred)}</span>
          <span className="figure__label">bikes expected to leave, {formatHour(ctx.hour_ts)}</span>
          {p.gbm_median !== undefined && (
            <span className="figure__sub">
              Most likely exact count <strong className="num">{fmt(p.gbm_median ?? null, 0)}</strong>
            </span>
          )}
        </div>

        <dl className="compare">
          <div>
            <dt>Actual</dt>
            <dd className="num">{fmt(p.actual, 0)}</dd>
          </div>
          {hasBaseline ? (
            <div>
              <dt>4-week average</dt>
              <dd className="num">{fmt(p.station_how_4w ?? null)}</dd>
            </div>
          ) : (
            <div>
              <dt>Poisson</dt>
              <dd className="num">{fmt(p.poisson_pred ?? null)}</dd>
            </div>
          )}
          <div>
            <dt>Last week</dt>
            <dd className="num">{fmt(p.weekly_naive, 0)}</dd>
          </div>
        </dl>
        <p className="verdict">
          The model was <strong>{errorPhrase(p.gbm_pred, p.actual)}</strong>; {baseLabel} was{' '}
          <strong>{errorPhrase(basePred, p.actual)}</strong>.
        </p>
      </div>

      <section className="block" aria-labelledby="spark-title">
        <h3 id="spark-title">Last 24 hours</h3>
        <Sparkline series={data.series} />
      </section>

      <section className="block" aria-labelledby="inputs-title">
        <h3 id="inputs-title">What the model looked at</h3>
        <dl className="facts">
          <div><dt>Previous hour</dt><dd className="num">{fmt(lags.lag_1h, 0)}</dd></div>
          <div><dt>Same hour yesterday</dt><dd className="num">{fmt(lags.lag_24h, 0)}</dd></div>
          <div><dt>Same hour last week</dt><dd className="num">{fmt(lags.lag_168h, 0)}</dd></div>
          <div><dt>24-hour average</dt><dd className="num">{fmt(lags.roll_mean_24h, 2)}</dd></div>
          <div><dt>Weather</dt><dd className="num">{tempLabel(ctx.temp_c)}, {precipLabel(ctx.precip_mm).toLowerCase()}, {windLabel(ctx.wind_speed_kmh)}</dd></div>
          <div><dt>Docks</dt><dd className="num">{station.capacity ?? 'n/a'}</dd></div>
        </dl>
      </section>
      {data.accuracy && <TrackRecord acc={data.accuracy} windowLabel={windowLabel} />}
      <p className="side__hint">
        One hour ahead: the forecast uses rides up to the previous hour, so it never sees this hour's count.
      </p>
    </>
  )
}

export function StationPanel() {
  const { state, actions } = useMapApp()
  const [panelRef, panel] = useFloatingPanel<HTMLElement>('side', { sheet: true })
  const windowLabel = state.meta?.window_label ?? 'the test window'
  const headingRef = useRef<HTMLParagraphElement>(null)
  const load = state.station
  const data = dataOf(load)
  const stationId = state.selection?.stationId
  const collapsed = state.sideCollapsed

  useEffect(() => {
    if (!collapsed) headingRef.current?.focus()
  }, [stationId, collapsed])

  const close = () => actions.select(null)

  if (collapsed) {
    const label = data?.station.name ?? (stationId != null ? `Station ${stationId}` : 'Station')
    return (
      <button
        type="button"
        className="edge-tab edge-tab--right panel"
        onClick={() => actions.setSideCollapsed(false)}
        aria-expanded={false}
        aria-controls="station-panel"
      >
        <span className="edge-tab__label">{label}</span>
        <span className="edge-tab__meta num">{data ? fmt(data.predictions.gbm_pred) : '…'}</span>
      </button>
    )
  }

  return (
    <SideFrame
      panelRef={panelRef}
      panel={panel}
      id="station-panel"
      className="side--station"
      labelledBy="station-title"
      gripLabel="the station details"
      title={data?.station.name ?? 'Loading station…'}
      titleRef={headingRef}
      meta={stationId != null ? `Station ${stationId}` : undefined}
      loading={load?.status === 'loading'}
      actions={
        <>
          <button type="button" className="btn btn--ghost btn--icon side__hide" onClick={() => actions.setSideCollapsed(true)} aria-label="Hide station details" title="Hide to free the map">
            <Icon d={HIDE_ICON} />
          </button>
          <button type="button" className="btn btn--ghost btn--icon side__close" onClick={close} aria-label="Close station details">
            <Icon d={CLOSE_ICON} />
          </button>
        </>
      }
    >
      {load?.status === 'error' ? (
        <p className="muted">{load.error.message}</p>
      ) : data ? (
        <StationBody data={data} windowLabel={windowLabel} />
      ) : (
        <div className="skeleton" aria-hidden="true" />
      )}
    </SideFrame>
  )
}
