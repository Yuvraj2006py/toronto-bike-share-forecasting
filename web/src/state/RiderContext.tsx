import { createContext, use, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { ApiError, api } from '../api/client'
import type { OutlookResponse } from '../api/types'
import type { LatLon } from '../lib/rider'
import { usePolling } from '../lib/usePolling'

export type RiderMode = 'near' | 'dropoff'
export type LocStatus = 'idle' | 'asking' | 'ok' | 'denied' | 'unavailable'
/** gps: the phone's location; tap: a point the person chose on the map; station: "start from" a station */
export type HereSource = 'gps' | 'tap' | 'station'

export interface RiderState {
  outlook: OutlookResponse | null
  error: ApiError | null
  loading: boolean
  here: LatLon | null
  hereSource: HereSource | null
  locStatus: LocStatus
  dest: LatLon | null
  selected: number | null
  ebike: boolean
  pins: number[]
  /** bumps when the person asks to re-centre the map on themselves */
  recenter: number
}

export interface RiderActions {
  locate: () => void
  setHere: (at: LatLon, source: HereSource) => void
  setDest: (at: LatLon | null) => void
  select: (id: number | null) => void
  setEbike: (on: boolean) => void
  togglePin: (id: number) => void
  retry: () => void
}

interface RiderValue {
  mode: RiderMode
  state: RiderState
  actions: RiderActions
}

const RiderContext = createContext<RiderValue | null>(null)
const REFRESH_MS = 60_000
const PINS_KEY = 'tbs.pins'
const LAST_KEY = 'tbs.outlook'
const LAST_MAX_AGE_MS = 30 * 60_000

/** The last outlook seen on this device, so the map has stations the moment it opens (its live
 *  badge shows how old it is until the fresh one lands). Older than 30 minutes is no help. */
function readLast(): OutlookResponse | null {
  try {
    const raw = localStorage.getItem(LAST_KEY)
    if (!raw) return null
    const data = JSON.parse(raw) as OutlookResponse
    const polled = Date.parse(data.live?.polled_at_utc ?? '')
    return Number.isFinite(polled) && Date.now() - polled < LAST_MAX_AGE_MS ? data : null
  } catch {
    return null
  }
}

function writeLast(data: OutlookResponse) {
  try {
    localStorage.setItem(LAST_KEY, JSON.stringify(data))
  } catch {
    // full or private: the next visit just waits for the network
  }
}

function readPins(): number[] {
  try {
    const raw = JSON.parse(localStorage.getItem(PINS_KEY) ?? '[]') as unknown
    return Array.isArray(raw) ? raw.filter((v): v is number => typeof v === 'number').slice(0, 6) : []
  } catch {
    return []
  }
}

/** ?at=lat,lon sets the starting point and ?to=lat,lon the destination (a shared trip, or testing
 *  without GPS). Nothing is written back to the URL: a location only goes where the person puts it. */
function readAtParam(name: 'at' | 'to' = 'at'): LatLon | null {
  const raw = new URLSearchParams(window.location.search).get(name)
  if (!raw) return null
  const [lat, lon] = raw.split(',').map(Number)
  return Number.isFinite(lat) && Number.isFinite(lon) ? { lat: lat as number, lon: lon as number } : null
}

export function RiderProvider({ mode, children }: { mode: RiderMode; children: ReactNode }) {
  const [outlook, setOutlook] = useState<OutlookResponse | null>(readLast)
  const [error, setError] = useState<ApiError | null>(null)
  const [loading, setLoading] = useState(true)
  const [nonce, setNonce] = useState(0)
  const [here, setHereState] = useState<LatLon | null>(readAtParam)
  const [hereSource, setHereSource] = useState<HereSource | null>(() => (readAtParam() ? 'tap' : null))
  const [locStatus, setLocStatus] = useState<LocStatus>('idle')
  const [dest, setDest] = useState<LatLon | null>(() => readAtParam('to'))
  const [selected, setSelected] = useState<number | null>(null)
  const [ebike, setEbike] = useState(false)
  const [pins, setPins] = useState<number[]>(readPins)
  const [recenter, setRecenter] = useState(0)
  const watchRef = useRef<number | null>(null)

  // The outlook: now and every minute while the page is visible.
  usePolling((signal) => {
    setLoading(true)
    api
      .outlook(signal)
      .then((data) => {
        setOutlook(data)
        setError(null)
        writeLast(data)
      })
      .catch((e: unknown) => {
        if (e instanceof DOMException && e.name === 'AbortError') return
        setError(e instanceof ApiError ? e : new ApiError('server', String(e)))
      })
      .finally(() => setLoading(false))
  }, REFRESH_MS, true, nonce)

  useEffect(() => () => {
    if (watchRef.current !== null) navigator.geolocation?.clearWatch(watchRef.current)
  }, [])

  // a station sheet belongs to the view it was opened in
  const [prevMode, setPrevMode] = useState(mode)
  if (prevMode !== mode) {
    setPrevMode(mode)
    setSelected(null)
  }

  // Location never leaves the device: it is only compared with the station list in the browser.
  const locate = useCallback(() => {
    if (!('geolocation' in navigator)) {
      setLocStatus('unavailable')
      return
    }
    setLocStatus('asking')
    if (watchRef.current !== null) navigator.geolocation.clearWatch(watchRef.current)
    watchRef.current = navigator.geolocation.watchPosition(
      (pos) => {
        setHereState({ lat: pos.coords.latitude, lon: pos.coords.longitude })
        setHereSource('gps')
        setLocStatus('ok')
      },
      (err) => {
        setLocStatus(err.code === err.PERMISSION_DENIED ? 'denied' : 'unavailable')
        if (watchRef.current !== null) navigator.geolocation.clearWatch(watchRef.current)
        watchRef.current = null
      },
      { enableHighAccuracy: true, maximumAge: 30_000, timeout: 15_000 },
    )
    setRecenter((n) => n + 1)
  }, [])

  const setHere = useCallback((at: LatLon, source: HereSource) => {
    if (watchRef.current !== null) {
      navigator.geolocation.clearWatch(watchRef.current)
      watchRef.current = null
    }
    setHereState(at)
    setHereSource(source)
    setLocStatus('idle')
  }, [])

  const togglePin = useCallback((id: number) => {
    setPins((prev) => {
      const next = prev.includes(id) ? prev.filter((p) => p !== id) : [id, ...prev].slice(0, 6)
      try {
        localStorage.setItem(PINS_KEY, JSON.stringify(next))
      } catch {
        // private mode: pins last for this visit
      }
      return next
    })
  }, [])

  const retry = useCallback(() => setNonce((n) => n + 1), [])

  const value = useMemo<RiderValue>(() => ({
    mode,
    state: { outlook, error, loading, here, hereSource, locStatus, dest, selected, ebike, pins, recenter },
    actions: { locate, setHere, setDest, select: setSelected, setEbike, togglePin, retry },
  }), [mode, outlook, error, loading, here, hereSource, locStatus, dest, selected, ebike, pins, recenter,
    locate, setHere, togglePin, retry])

  return <RiderContext value={value}>{children}</RiderContext>
}

export function useRider(): RiderValue {
  const v = use(RiderContext)
  if (v === null) throw new Error('useRider must be used inside <RiderProvider>')
  return v
}
