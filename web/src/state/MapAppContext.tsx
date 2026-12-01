import { createContext, use, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { ApiError, api } from '../api/client'
import type { DayResponse, MapResponse, MetaResponse, StationFeature, StationResponse } from '../api/types'
import { canStep, nextInDay, stepHour } from '../lib/hour'
import {
  readContextCollapsed,
  readSideCollapsed,
  readSource,
  writeContextCollapsed,
  writeSideCollapsed,
  writeSource,
} from '../lib/panelPrefs'
import type { Source } from '../lib/panelPrefs'
import {
  historyHasStation,
  pushStation,
  readStationParam,
  replaceStation,
} from '../lib/urlState'

export type Load<T> =
  | { status: 'loading'; previous: T | null }
  | { status: 'ready'; data: T }
  | { status: 'error'; error: ApiError; previous: T | null }

export type Selection = { stationId: number; origin: 'map' | 'list' | 'url' } | null

export interface MapAppState {
  meta: MetaResponse | null
  /** 'live': this hour from the poller and the live forecast. 'replay': the Aug–Sep 2026 test window. */
  source: Source
  /** What the map shows now: the live snapshot or the replay hour. */
  map: Load<MapResponse>
  station: Load<StationResponse> | null
  selection: Selection
  clockHour: string | null
  clockLocal: string | null
  listOpen: boolean
  contextCollapsed: boolean
  sideCollapsed: boolean
  /** The time-lapse: the map steps through the day on its own. */
  playing: boolean
  /** Counts presses of Play, so a view can tell one time-lapse run from the next. */
  playSession: number
  /** Citywide expected rides for each hour of the shown day (the time strip's curve). */
  day: DayResponse | null
}

export interface MapAppActions {
  step: (delta: number) => void
  goToHour: (hour: string) => void
  goNow: () => void
  select: (stationId: number | null, origin?: 'map' | 'list' | 'url') => void
  retry: () => void
  setListOpen: (open: boolean) => void
  setContextCollapsed: (collapsed: boolean) => void
  setSideCollapsed: (collapsed: boolean) => void
  togglePlay: () => void
  setSource: (source: Source) => void
}

export interface MapAppMeta {
  hour: string | null
  mapData: MapResponse | null
  busiest: StationFeature[]
  canStepBack: boolean
  canStepForward: boolean
  isNow: boolean
  scaleMax: number
  isLive: boolean
}

interface MapAppValue {
  state: MapAppState
  actions: MapAppActions
  meta: MapAppMeta
}

const MapAppContext = createContext<MapAppValue | null>(null)

const BUSIEST_COUNT = 8
/** One hour of the time-lapse on screen; a day plays in about 40 seconds. */
export const PLAY_STEP_MS = 1700
const CACHE_LIMIT = 72
const FALLBACK_SCALE_MAX = 10
/** The poller writes every minute; the map refreshes this often while live. */
const LIVE_REFRESH_MS = 60_000
const LIVE_SCALE_FLOOR = 3

/** A live colour scale: the busiest 1% of stations reach the top (winter hours are far quieter than August). */
function liveScale(data: MapResponse | null): number {
  if (!data) return FALLBACK_SCALE_MAX
  const preds = data.features.features
    .map((f) => f.properties.gbm_pred)
    .filter((v): v is number => v !== null && v !== undefined)
    .sort((a, b) => a - b)
  if (!preds.length) return LIVE_SCALE_FLOOR
  return Math.max(LIVE_SCALE_FLOOR, Math.ceil(preds[Math.floor(preds.length * 0.99)] ?? 0))
}

function toApiError(error: unknown): ApiError {
  return error instanceof ApiError ? error : new ApiError('server', String(error))
}

function isAbort(error: unknown): boolean {
  return error instanceof DOMException && error.name === 'AbortError'
}

export function dataOf<T>(load: Load<T> | null): T | null {
  if (load === null) return null
  switch (load.status) {
    case 'ready':
      return load.data
    case 'loading':
    case 'error':
      return load.previous
    default: {
      const unreachable: never = load
      return unreachable
    }
  }
}

export function MapAppProvider({ children }: { children: ReactNode }) {
  const [meta, setMeta] = useState<MetaResponse | null>(null)
  // null asks the API to map the visitor's clock; a string is an explicit demo hour.
  const [request, setRequest] = useState<{ hour: string | null; nonce: number }>({ hour: null, nonce: 0 })
  const [map, setMap] = useState<Load<MapResponse>>({ status: 'loading', previous: null })
  const [source, setSourceState] = useState<Source>(readSource)
  const [live, setLive] = useState<Load<MapResponse>>({ status: 'loading', previous: null })
  const [liveDay, setLiveDay] = useState<DayResponse | null>(null)
  const liveRef = useRef<MapResponse | null>(null)
  const [selection, setSelection] = useState<Selection>(() => {
    const id = typeof window !== 'undefined' ? readStationParam() : null
    return id === null ? null : { stationId: id, origin: 'url' }
  })
  const [station, setStation] = useState<Load<StationResponse> | null>(null)
  const [clock, setClock] = useState<{ hour: string; local: string | null } | null>(null)
  const [listOpen, setListOpen] = useState(false)
  const [contextCollapsed, setContextCollapsedState] = useState(readContextCollapsed)
  const [sideCollapsed, setSideCollapsedState] = useState(readSideCollapsed)
  const mapRef = useRef<MapResponse | null>(null)
  const [playing, setPlaying] = useState(false)
  const [playSession, setPlaySession] = useState(0)
  const [day, setDay] = useState<DayResponse | null>(null)
  // Hours already fetched, so the time-lapse (and stepping back) never waits on the network.
  const cacheRef = useRef(new Map<string, MapResponse>())
  const inflightRef = useRef(new Map<string, Promise<MapResponse>>())
  const selectionRef = useRef(selection)
  const skippingUrlSync = useRef(false)
  selectionRef.current = selection

  useEffect(() => {
    const controller = new AbortController()
    api.meta(controller.signal).then(setMeta).catch(() => {
      // meta only tunes the scale and the window; the map request reports the real error
    })
    return () => controller.abort()
  }, [request.nonce])

  const remember = useCallback((data: MapResponse) => {
    const cache = cacheRef.current
    cache.set(data.context.hour_ts, data)
    if (cache.size > CACHE_LIMIT) cache.delete(cache.keys().next().value as string)
  }, [])

  const prefetch = useCallback(
    (hourTs: string) => {
      if (cacheRef.current.has(hourTs) || inflightRef.current.has(hourTs)) return
      const p = api.map(hourTs).then((data) => {
        remember(data)
        return data
      })
      inflightRef.current.set(hourTs, p)
      p.catch(() => undefined).finally(() => inflightRef.current.delete(hourTs))
    },
    [remember],
  )

  useEffect(() => {
    if (source !== 'replay') return
    const cached = request.hour ? cacheRef.current.get(request.hour) : undefined
    if (cached) {
      mapRef.current = cached
      setMap({ status: 'ready', data: cached })
      return
    }
    const controller = new AbortController()
    setMap({ status: 'loading', previous: mapRef.current })
    const pending = request.hour ? inflightRef.current.get(request.hour) : undefined
    ;(pending ?? api.map(request.hour, controller.signal))
      .then((data) => {
        if (controller.signal.aborted) return
        remember(data)
        mapRef.current = data
        setMap({ status: 'ready', data })
        if (data.demo.from_clock) setClock({ hour: data.context.hour_ts, local: data.demo.clock_local })
      })
      .catch((error: unknown) => {
        if (isAbort(error)) return
        setMap({ status: 'error', error: toApiError(error), previous: mapRef.current })
      })
    return () => controller.abort()
  }, [request, remember, source])

  // Live: the newest snapshot and forecast now and every minute, plus today's curve.
  useEffect(() => {
    if (source !== 'live') return
    let controller = new AbortController()
    const load = () => {
      controller.abort()
      controller = new AbortController()
      const signal = controller.signal
      setLive({ status: 'loading', previous: liveRef.current })
      api
        .live(signal)
        .then((data) => {
          liveRef.current = data
          setLive({ status: 'ready', data })
        })
        .catch((error: unknown) => {
          if (isAbort(error)) return
          const err = toApiError(error)
          // no poller data behind this API (e.g. a replay-only deploy): show the replay instead
          if (err.kind === 'not-prepared' && liveRef.current === null) {
            setSourceState('replay')
            return
          }
          setLive({ status: 'error', error: err, previous: liveRef.current })
        })
      api.liveDay(signal).then(setLiveDay).catch(() => undefined)
    }
    load()
    const timer = window.setInterval(() => {
      if (document.visibilityState === 'visible') load()
    }, LIVE_REFRESH_MS)
    const onVisible = () => {
      if (document.visibilityState === 'visible') load()
    }
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      controller.abort()
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [source, request.nonce])

  const isLive = source === 'live'
  const view = isLive ? live : map
  const mapData = dataOf(view)
  const liveStamp = isLive ? (mapData?.live?.polled_at_utc ?? null) : null
  const hour = mapData?.context.hour_ts ?? null
  const selectedId = selection?.stationId ?? null
  const dayKey = hour?.slice(0, 10) ?? null

  useEffect(() => {
    if (hour === null || isLive) return
    const controller = new AbortController()
    api.day(hour, controller.signal).then(setDay).catch(() => {
      // the curve is decoration on the time strip; the map carries on without it
    })
    return () => controller.abort()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [dayKey, isLive])

  // The time-lapse: once an hour is on screen, fetch the next two and move on after PLAY_STEP_MS.
  useEffect(() => {
    if (!playing || isLive || map.status !== 'ready' || hour === null || !meta) return
    const next = nextInDay(hour, meta.hour_min, meta.hour_max)
    if (next === null) {
      setPlaying(false)
      return
    }
    prefetch(next)
    const after = nextInDay(next, meta.hour_min, meta.hour_max)
    if (after) prefetch(after)
    const timer = window.setTimeout(() => setRequest((r) => ({ hour: next, nonce: r.nonce + 1 })), PLAY_STEP_MS)
    return () => window.clearTimeout(timer)
  }, [playing, isLive, map.status, hour, meta, prefetch])

  useEffect(() => {
    if (selectedId === null || hour === null) {
      setStation(null)
      return
    }
    const controller = new AbortController()
    setStation((prev) => ({ status: 'loading', previous: dataOf(prev) }))
    ;(isLive ? api.liveStation(selectedId, controller.signal) : api.station(selectedId, hour, controller.signal))
      .then((data) => setStation({ status: 'ready', data }))
      .catch((error: unknown) => {
        if (isAbort(error)) return
        setStation({ status: 'error', error: toApiError(error), previous: null })
      })
    return () => controller.abort()
  }, [selectedId, hour, isLive, liveStamp])

  useEffect(() => {
    const onPop = () => {
      skippingUrlSync.current = true
      const id = readStationParam()
      setSelection(id === null ? null : { stationId: id, origin: 'url' })
      if (id !== null) {
        setListOpen(false)
        setSideCollapsedState(false)
        writeSideCollapsed(false)
      }
      Promise.resolve().then(() => {
        skippingUrlSync.current = false
      })
    }
    window.addEventListener('popstate', onPop)
    if (selection?.origin === 'url' && selection.stationId !== null) {
      replaceStation(selection.stationId)
    }
    return () => window.removeEventListener('popstate', onPop)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const bounds = useMemo(() => (meta ? { min: meta.hour_min, max: meta.hour_max } : null), [meta])

  // Any hour the person picks stops the time-lapse.
  const setSource = useCallback((next: Source) => {
    setPlaying(false)
    setSourceState(next)
    writeSource(next)
  }, [])

  // Any hour the person picks is a replay hour, and stops the time-lapse.
  const goToHour = useCallback((next: string) => {
    setPlaying(false)
    setSource('replay')
    setRequest((r) => ({ hour: next, nonce: r.nonce + 1 }))
  }, [setSource])

  const togglePlay = useCallback(() => {
    setSource('replay')
    setPlaying((p) => {
      if (!p) setPlaySession((n) => n + 1)
      return !p
    })
  }, [setSource])

  const step = useCallback(
    (delta: number) => {
      if (hour === null || isLive) return
      if (bounds && !canStep(hour, delta, bounds.min, bounds.max)) return
      goToHour(stepHour(hour, delta))
    },
    [hour, bounds, goToHour, isLive],
  )

  const goNow = useCallback(() => {
    setPlaying(false)
    setRequest((r) => ({ hour: null, nonce: r.nonce + 1 }))
  }, [])

  const setContextCollapsed = useCallback((collapsed: boolean) => {
    setContextCollapsedState(collapsed)
    writeContextCollapsed(collapsed)
  }, [])

  const setSideCollapsed = useCallback((collapsed: boolean) => {
    setSideCollapsedState(collapsed)
    writeSideCollapsed(collapsed)
  }, [])

  const select = useCallback((stationId: number | null, origin: 'map' | 'list' | 'url' = 'map') => {
    const previous = selectionRef.current?.stationId ?? null
    setSelection(stationId === null ? null : { stationId, origin })
    if (stationId !== null) {
      setListOpen(false)
      setSideCollapsedState(false)
      writeSideCollapsed(false)
    }

    if (skippingUrlSync.current || origin === 'url') return

    if (previous === null && stationId !== null) {
      pushStation(stationId)
    } else if (previous !== null && stationId === null) {
      if (historyHasStation()) history.back()
      else replaceStation(null)
    } else {
      replaceStation(stationId)
    }
  }, [])

  const retry = useCallback(() => {
    setRequest((r) => ({ ...r, nonce: r.nonce + 1 }))
  }, [])

  const busiest = useMemo(() => {
    if (!mapData) return []
    return [...mapData.features.features]
      .sort((a, b) => (b.properties.gbm_pred ?? 0) - (a.properties.gbm_pred ?? 0))
      .slice(0, BUSIEST_COUNT)
  }, [mapData])

  const value = useMemo<MapAppValue>(
    () => ({
      state: {
        meta,
        source,
        map: view,
        station,
        selection,
        clockHour: clock?.hour ?? null,
        clockLocal: clock?.local ?? null,
        listOpen,
        contextCollapsed,
        sideCollapsed,
        playing,
        playSession,
        day: isLive ? liveDay : day,
      },
      actions: {
        step,
        goToHour,
        goNow,
        select,
        retry,
        setListOpen,
        setContextCollapsed,
        setSideCollapsed,
        togglePlay,
        setSource,
      },
      meta: {
        hour,
        mapData,
        busiest,
        canStepBack: !isLive && hour !== null && (!bounds || canStep(hour, -1, bounds.min, bounds.max)),
        canStepForward: !isLive && hour !== null && (!bounds || canStep(hour, 1, bounds.min, bounds.max)),
        isNow: isLive || (hour !== null && hour === clock?.hour),
        scaleMax: isLive ? liveScale(mapData) : (meta?.pred_scale_max ?? FALLBACK_SCALE_MAX),
        isLive,
      },
    }),
    [
      meta,
      view,
      source,
      isLive,
      liveDay,
      setSource,
      station,
      selection,
      clock,
      listOpen,
      contextCollapsed,
      sideCollapsed,
      step,
      goToHour,
      goNow,
      select,
      retry,
      setContextCollapsed,
      setSideCollapsed,
      togglePlay,
      playing,
      playSession,
      day,
      hour,
      mapData,
      busiest,
      bounds,
    ],
  )

  return <MapAppContext value={value}>{children}</MapAppContext>
}

export function useMapApp(): MapAppValue {
  const value = use(MapAppContext)
  if (value === null) throw new Error('useMapApp must be used inside <MapAppProvider>')
  return value
}
