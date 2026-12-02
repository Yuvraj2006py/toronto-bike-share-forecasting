import { useCallback, useEffect, useState } from 'react'
import { ApiError, api } from '../../api/client'
import type { OpsResponse } from '../../api/types'
import type { Side } from '../../lib/opsText'
import { dispatchSentence, stakesSentence, staleForecastNote } from '../../lib/opsText'
import { usePolling } from '../../lib/usePolling'
import { LiveBadge } from '../LiveBadge'
import { OpsList } from './OpsList'
import { OpsMap } from './OpsMap'
import { TrackRecord } from './TrackRecord'
import './ops.css'

/**
 * /ops: for the people moving bikes. The answer as a sentence, the stations that need bikes (warm,
 * left) and space (cool, right) either side of the map, then how far to trust it.
 */
export default function OpsApp() {
  const [data, setData] = useState<OpsResponse | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [side, setSide] = useState<Side>('bikes') // phone: one list at a time
  const [selected, setSelected] = useState<number | null>(null)

  useEffect(() => {
    document.documentElement.dataset.view = 'ops'
    document.title = 'Rebalancing, next hour: Toronto Bike Share'
  }, [])

  const load = useCallback((signal: AbortSignal) => {
    api.ops(signal).then(
      (d) => { setData(d); setError(null) },
      (e: unknown) => {
        if (e instanceof DOMException && e.name === 'AbortError') return
        setError(e instanceof ApiError && e.kind === 'not-prepared'
          ? 'No live data yet. The poller and the hourly forecast have to run first.'
          : 'The forecast service could not be reached. This page retries every minute.')
      },
    )
  }, [])
  usePolling(load, 60_000)

  // on a phone only one list shows: picking a station switches to the list that has it
  const select = useCallback((id: number | null) => {
    setSelected(id)
    if (id === null || !data) return
    if (data.needs_bikes.stations.some((s) => s.id === id)) setSide('bikes')
    else if (data.needs_space.stations.some((s) => s.id === id)) setSide('space')
  }, [data])

  return (
    <div className="ops">
      <header className="ops__bar">
        <a className="ops__brand" href="/">Toronto bikes</a>
        <span className="ops__where">Rebalancing</span>
        {data && <LiveBadge live={data.live} />}
      </header>

      <section className="ops__hero" data-enter aria-live="polite">
        {data ? (
          <>
            <h1 className="ops__answer" data-enter-whole>{dispatchSentence(data.needs_bikes, data.needs_space, data.have_forecast)}</h1>
            {data.have_forecast && <p className="ops__stakes">{stakesSentence(data.needs_bikes, data.needs_space, data.as_of_utc)}</p>}
            {staleForecastNote(data.live.forecast_hour, data.live.forecast_is_current) && (
              <p className="ops__error" role="status">{staleForecastNote(data.live.forecast_hour, data.live.forecast_is_current)}</p>
            )}
          </>
        ) : (
          <h1 className="ops__answer" data-enter-whole>{error ?? 'Reading the stations…'}</h1>
        )}
        {data && error && <p className="ops__error" role="status">{error} Showing the last answer.</p>}
      </section>

      <div className="ops__switch" role="tablist" aria-label="Which list">
        {(['bikes', 'space'] as const).map((s) => (
          <button key={s} type="button" role="tab" aria-selected={side === s} data-side={s} onClick={() => setSide(s)}>
            {s === 'bikes' ? 'Needs bikes' : 'Needs space'}
            {data && <span className="num"> {s === 'bikes' ? data.needs_bikes.count : data.needs_space.count}</span>}
          </button>
        ))}
      </div>

      <main className="ops__board" data-side={side}>
        <OpsList side="bikes" list={data?.needs_bikes} asOf={data?.as_of_utc} selected={selected} onSelect={select} />
        <OpsMap data={data} selected={selected} onSelect={select} />
        <OpsList side="space" list={data?.needs_space} asOf={data?.as_of_utc} selected={selected} onSelect={select} />
      </main>

      {data && <TrackRecord record={data.record} />}

      <footer className="ops__foot">
        <p>
          Bike counts from the Bike Share Toronto feed, every minute. Forecasts by the hourly model; riders turned
          away and the bikes to move come from the same chance-of-a-bike maths as the rider app, aiming for 90% all hour.
          Map <a className="link" href="https://openfreemap.org/" target="_blank" rel="noreferrer">OpenFreeMap</a>,{' '}
          <a className="link" href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">© OpenStreetMap contributors</a>.
        </p>
      </footer>
    </div>
  )
}
