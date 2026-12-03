import { useEffect, useRef } from 'react'
import { usePrefersDark } from '../lib/basemap'
import { useSkyline } from '../lib/skyline'
import { STOCK_EMPTY, STOCK_FULL, rampGradientCss } from '../lib/colors'
import { dayHours, formatHour, formatHourRange, formatHourShort, isWithin } from '../lib/hour'
import { useMapApp } from '../state/MapAppContext'

function Chevron({ dir }: { dir: 'left' | 'right' }) {
  return (
    <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">
      <path d={dir === 'left' ? 'M10 3.5 5.5 8l4.5 4.5' : 'M6 3.5 10.5 8 6 12.5'} fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

export function Legend() {
  const { meta } = useMapApp()
  const dark = usePrefersDark()
  // zoomed out, the map shows blocks (sums of their stations) on their own scale: the legend follows
  const skyline = useSkyline()
  const scaleMax = skyline.on ? skyline.scale : meta.scaleMax
  return (
    <div className="legend" aria-label={`Colour scale: predicted departures in the next hour${skyline.on ? ' per block of about 400 metres' : ''}, from 0 to ${scaleMax.toFixed(0)} or more`}>
      <span className="legend__title">{skyline.on ? 'Expected departures per block' : 'Expected departures'}</span>
      <span className="legend__ramp" style={{ background: rampGradientCss(dark) }} aria-hidden="true" />
      <span className="legend__ticks num" aria-hidden="true">
        <span>0</span>
        <span>{(scaleMax / 2).toFixed(0)}</span>
        <span>{scaleMax.toFixed(0)}+</span>
      </span>
      {meta.isLive && !skyline.on && (
        <span className="legend__stock">
          <span><i style={{ borderColor: STOCK_EMPTY }} aria-hidden="true" />No bikes</span>
          <span><i style={{ borderColor: STOCK_FULL }} aria-hidden="true" />No docks</span>
        </span>
      )}
    </div>
  )
}

function PlayIcon({ playing }: { playing: boolean }) {
  return (
    <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">
      {playing ? (
        <path d="M5 3.5v9M11 3.5v9" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
      ) : (
        <path d="M5 3.2v9.6a.6.6 0 0 0 .9.5l7.4-4.8a.6.6 0 0 0 0-1L5.9 2.7a.6.6 0 0 0-.9.5Z" fill="currentColor" />
      )}
    </svg>
  )
}

/** Live now, or the Aug–Sep 2026 replay with its time-lapse. */
function SourceSwitch() {
  const { state, actions } = useMapApp()
  const windowLabel = state.meta?.window_label ?? 'Aug–Sep 2026'
  return (
    <div className="source-switch" role="group" aria-label="What the map shows">
      <button type="button" aria-pressed={state.source === 'live'} onClick={() => actions.setSource('live')}>
        <span className="source-switch__dot" aria-hidden="true" />
        Live
      </button>
      <button type="button" aria-pressed={state.source === 'replay'} onClick={() => actions.setSource('replay')} title={`Replay the ${windowLabel} test window`}>
        Replay
      </button>
    </div>
  )
}

export function TimeBar() {
  const { state, actions, meta } = useMapApp()
  const hour = meta.hour
  const hours = hour ? dayHours(hour) : []
  const bounds = state.meta
  const live = meta.isLive
  const currentRef = useRef<HTMLButtonElement>(null)
  // the day's curve: each hour's bar is as tall as its citywide rides. Replay: expected rides.
  // Live: rides estimated from the feed for past hours, the forecast for this hour.
  const totals = new Map(
    (state.day?.hours ?? []).map((h) => [
      h.hour_ts,
      (live && h.hour_ts !== hour ? h.actual_total : h.predicted_total) ?? 0,
    ]),
  )
  const peak = Math.max(1, ...totals.values())

  useEffect(() => {
    currentRef.current?.scrollIntoView({ inline: 'center', block: 'nearest', behavior: 'smooth' })
  }, [hour])

  return (
    <nav className="panel timebar" aria-label="Choose the hour. Arrow keys change the hour while this bar is focused.">
      <div className="timebar__controls">
        <SourceSwitch />
        {live ? (
          <span className="timebar__label timebar__label--live num" aria-live="polite" tabIndex={0}>{hour ? `Today, ${formatHourRange(hour).slice(4)}` : '—'}</span>
        ) : (
          <>
            <button type="button" className="btn btn--secondary btn--icon timebar__prev" onClick={() => actions.step(-1)} disabled={!meta.canStepBack} aria-label="Previous hour">
              <Chevron dir="left" />
            </button>
            <span className="timebar__label num" aria-live="polite" tabIndex={0}>{hour ? formatHourRange(hour) : '—'}</span>
            <button type="button" className="btn btn--secondary btn--icon timebar__next" onClick={() => actions.step(1)} disabled={!meta.canStepForward} aria-label="Next hour">
              <Chevron dir="right" />
            </button>
          </>
        )}
        <button
          type="button"
          className="btn btn--primary timebar__play"
          onClick={actions.togglePlay}
          aria-pressed={state.playing}
          title={state.playing ? 'Pause the time-lapse' : live ? 'Replay a day from the test window, hour by hour' : 'Play this day hour by hour'}
        >
          <PlayIcon playing={state.playing} />
          {state.playing ? 'Pause' : live ? 'Replay a day' : 'Play the day'}
        </button>
        {!live && (
          <button type="button" className="btn btn--secondary timebar__now" onClick={actions.goNow} disabled={meta.isNow} aria-pressed={meta.isNow}>
            Show my hour
          </button>
        )}
        <button
          type="button"
          className="btn btn--secondary list-toggle"
          onClick={() => {
            actions.setSideCollapsed(false)
            actions.setListOpen(true)
          }}
          aria-controls="station-list"
        >
          Busiest
        </button>
      </div>
      <ol className="hours" aria-label={live ? 'Today: rides so far each hour, and the forecast for this hour' : 'Hours of this day'}>
        {hours.map((h) => {
          const available = !live && (!bounds || isWithin(h, bounds.hour_min, bounds.hour_max))
          const current = h === hour
          return (
            <li key={h}>
              <button
                ref={current ? currentRef : undefined}
                type="button"
                className="hours__tick"
                data-current={current || undefined}
                data-now={(!live && h === state.clockHour) || undefined}
                data-live={live || undefined}
                data-future={(live && hour !== null && h > hour) || undefined}
                disabled={!available}
                aria-current={current ? 'time' : undefined}
                aria-label={formatHour(h)}
                onClick={() => actions.goToHour(h)}
              >
                <span
                  className="hours__bar"
                  style={totals.size ? { blockSize: `${4 + Math.round(((totals.get(h) ?? 0) / peak) * 24)}px` } : undefined}
                />
                <span className="hours__text num">{formatHourShort(h)}</span>
              </button>
            </li>
          )
        })}
      </ol>
      <Legend />
    </nav>
  )
}
