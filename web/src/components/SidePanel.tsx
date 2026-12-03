import { useEffect, useMemo, useRef, useState } from 'react'
import { usePrefersDark } from '../lib/basemap'
import type { ReactNode, Ref, RefObject } from 'react'
import type { StationAccuracy, StationFeature, StationResponse } from '../api/types'
import { colorFor } from '../lib/colors'
import { fmt, precipLabel, tempLabel, windLabel } from '../lib/context'
import { formatHourRange } from '../lib/hour'
import { flowHeadline, outlookLine, replayVerdict, trackRecordLines } from '../lib/stationText'
import type { FloatingPanel } from '../lib/useFloatingPanel'
import { useFloatingPanel } from '../lib/useFloatingPanel'
import { dataOf, useMapApp } from '../state/MapAppContext'
import { Grip } from './Grip'
import { Sparkline } from './Sparkline'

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
  return (
    <section className="block" aria-labelledby="track-title">
      <h3 id="track-title">How good is the forecast here?</h3>
      {trackRecordLines(acc).map((line) => <p key={line} className="track__line">{line}</p>)}
      <p className="side__hint">Over {windowLabel}, {acc.hours.toLocaleString('en-CA')} hours.</p>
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
      title={meta.hour ? `Busiest, ${formatHourRange(meta.hour).slice(4)}` : 'Busiest stations'}
      meta="Bikes expected to leave"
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

/** The model's inputs, for whoever wants them: closed by default so the answer reads first. */
function HowMade({ data, live }: { data: StationResponse; live: boolean }) {
  const { lags, context: ctx, station } = data
  return (
    <details className="how">
      <summary>How this forecast was made</summary>
      <p className="side__hint">
        A model trained on years of City trip records looks at this station&rsquo;s recent hours, the time,
        the day and the weather forecast.{live ? ' Live rides are counted from the feed&rsquo;s bike counts; the City publishes real trips months later.' : ''}
      </p>
      <dl className="facts">
        <div><dt>Bikes that left last hour</dt><dd className="num">{fmt(lags.lag_1h, 0)}</dd></div>
        <div><dt>Same hour yesterday</dt><dd className="num">{fmt(lags.lag_24h, 0)}</dd></div>
        <div><dt>Same hour last week</dt><dd className="num">{lags.lag_168h === null ? 'not yet' : fmt(lags.lag_168h, 0)}</dd></div>
        <div><dt>Average over the last day</dt><dd className="num">{fmt(lags.roll_mean_24h, 1)} an hour</dd></div>
        <div><dt>Weather</dt><dd className="num">{tempLabel(ctx.temp_c)}, {precipLabel(ctx.precip_mm).toLowerCase()}, {windLabel(ctx.wind_speed_kmh)}</dd></div>
        <div><dt>Docks at this station</dt><dd className="num">{station.capacity ?? 'n/a'}</dd></div>
      </dl>
    </details>
  )
}

function LiveStationBody({ data }: { data: StationResponse }) {
  const { predictions: p, context: ctx } = data
  const dep = p.gbm_pred ?? 0
  const arr = p.arr_pred ?? null
  const outlook = data.now ? outlookLine(data.now, dep, arr, data.outlook ?? null, ctx.hour_ts) : null
  return (
    <>
      {data.now && <StockNow now={data.now} capacity={data.station.capacity} />}
      <div className="answer">
        <p className="answer__headline">{flowHeadline(dep, arr, ctx.hour_ts)}</p>
        {outlook && <p className="answer__outlook" data-tone={outlook.tone}>{outlook.text}</p>}
      </div>
      <section className="block" aria-labelledby="spark-title">
        <h3 id="spark-title">Bikes leaving each hour</h3>
        <Sparkline key={data.station.station_id} series={data.series} actualLabel="Counted" />
      </section>
      <HowMade data={data} live />
    </>
  )
}

function StationBody({ data, windowLabel }: { data: StationResponse; windowLabel: string }) {
  if (data.live) return <LiveStationBody data={data} />
  const { predictions: p, context: ctx } = data
  const verdict = replayVerdict(p.gbm_pred, p.actual)
  return (
    <>
      <div className="answer">
        <p className="answer__headline">{flowHeadline(p.gbm_pred ?? 0, null, ctx.hour_ts)}</p>
        {verdict && <p className="answer__outlook" data-tone="ok">{verdict}</p>}
      </div>

      <section className="block" aria-labelledby="spark-title">
        <h3 id="spark-title">Bikes leaving each hour</h3>
        <Sparkline key={data.station.station_id} series={data.series} />
      </section>

      <HowMade data={data} live={false} />
      {data.accuracy && <TrackRecord acc={data.accuracy} windowLabel={windowLabel} />}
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
