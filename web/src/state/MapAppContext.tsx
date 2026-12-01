import { createContext, use, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { ApiError, api } from '../api/client'
import type { DayResponse, MapResponse, MetaResponse, StationFeature, StationResponse } from '../api/types'
import { canStep, nextInDay, stepHour } from '../lib/hour'
import {
  readContextCollapsed,
  readSideCollapsed,
  writeContextCollapsed,
  writeSideCollapsed,
} from '../lib/panelPrefs'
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
}

export interface MapAppMeta {
  hour: string | null
  mapData: MapResponse | null
  busiest: StationFeature[]
  canStepBack: boolean
  canStepForward: boolean
  isNow: boolean
  scaleMax: number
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
  }, [request, remember])

  const mapData = dataOf(map)
  const hour = mapData?.context.hour_ts ?? null
  const selectedId = selection?.stationId ?? null
  const dayKey = hour?.slice(0, 10) ?? null

  useEffect(() => {
    if (hour === null) return
    const controller = new AbortController()
    api.day(hour, controller.signal).then(setDay).catch(() => {
      // the curve is decoration on the time strip; the map carries on without it
    })
    return () => controller.abort()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [dayKey])

  // The time-lapse: once an hour is on screen, fetch the next two and move on after PLAY_STEP_MS.
  useEffect(() => {
    if (!playing || map.status !== 'ready' || hour === null || !meta) return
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
  }, [playing, map.status, hour, meta, prefetch])

  useEffect(() => {
    if (selectedId === null || hour === null) {
      setStation(null)
      return
    }
    const controller = new AbortController()
    setStation((prev) => ({ status: 'loading', previous: dataOf(prev) }))
    api
      .station(selectedId, hour, controller.signal)
      .then((data) => setStation({ status: 'ready', data }))
      .catch((error: unknown) => {
        if (isAbort(error)) return
        setStation({ status: 'error', error: toApiError(error), previous: null })
      })
    return () => controller.abort()
  }, [selectedId, hour])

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
  const goToHour = useCallback((next: string) => {
    setPlaying(false)
    setRequest((r) => ({ hour: next, nonce: r.nonce + 1 }))
  }, [])

  const togglePlay = useCallback(() => {
    setPlaying((p) => {
      if (!p) setPlaySession((n) => n + 1)
      return !p
    })
  }, [])

  const step = useCallback(
    (delta: number) => {
      if (hour === null) return
      if (bounds && !canStep(hour, delta, bounds.min, bounds.max)) return
      goToHour(stepHour(hour, delta))
    },
    [hour, bounds, goToHour],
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
        map,
        station,
        selection,
        clockHour: clock?.hour ?? null,
        clockLocal: clock?.local ?? null,
        listOpen,
        contextCollapsed,
        sideCollapsed,
        playing,
        playSession,
        day,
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
      },
      meta: {
        hour,
        mapData,
        busiest,
        canStepBack: hour !== null && (!bounds || canStep(hour, -1, bounds.min, bounds.max)),
        canStepForward: hour !== null && (!bounds || canStep(hour, 1, bounds.min, bounds.max)),
        isNow: hour !== null && hour === clock?.hour,
        scaleMax: meta?.pred_scale_max ?? FALLBACK_SCALE_MAX,
      },
    }),
    [
      meta,
      map,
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
