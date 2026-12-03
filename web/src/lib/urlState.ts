/** Sync selected station with the address bar so Back closes the panel. */

export type StationHistoryState = { stationId: number | null }

export function readStationParam(search = window.location.search): number | null {
  const raw = new URLSearchParams(search).get('station')
  if (raw === null || raw === '') return null
  const id = Number(raw)
  return Number.isFinite(id) && id > 0 ? id : null
}

export function stationUrl(stationId: number | null): string {
  const url = new URL(window.location.href)
  if (stationId === null) url.searchParams.delete('station')
  else url.searchParams.set('station', String(stationId))
  return `${url.pathname}${url.search}${url.hash}`
}

export function pushStation(stationId: number): void {
  history.pushState({ stationId } satisfies StationHistoryState, '', stationUrl(stationId))
}

export function replaceStation(stationId: number | null): void {
  history.replaceState({ stationId } satisfies StationHistoryState, '', stationUrl(stationId))
}

export function historyHasStation(): boolean {
  const state = history.state
  return Boolean(state && typeof state === 'object' && 'stationId' in state && state.stationId != null)
}

export interface CameraView {
  center: [number, number]
  zoom: number
  pitch: number
  bearing: number
}

/** ?cam=lon,lat,zoom,pitch,bearing opens the map on that view instead of the fly-in (a shared view).
 *  Anything incomplete or outside the Toronto area is ignored. */
export function readCameraParam(search = window.location.search): CameraView | null {
  const raw = new URLSearchParams(search).get('cam')
  if (!raw) return null
  const v = raw.split(',').map(Number)
  if (v.length !== 5 || v.some((n) => !Number.isFinite(n))) return null
  const [lon, lat, zoom, pitch, bearing] = v as [number, number, number, number, number]
  if (lon < -79.8 || lon > -79.0 || lat < 43.5 || lat > 43.9) return null
  return { center: [lon, lat], zoom: Math.min(17.5, Math.max(9, zoom)), pitch: Math.min(78, Math.max(0, pitch)), bearing }
}

/** ?hour=2026-08-05T08:00 opens the replay on that hour (Toronto local; floored to the hour). */
export function readHourParam(search = window.location.search): string | null {
  const raw = new URLSearchParams(search).get('hour')
  const m = raw?.match(/^(\d{4})-(\d{2})-(\d{2})T(\d{2})(?::\d{2}){0,2}$/)
  if (!m) return null
  const [y, mo, d, h] = [Number(m[1]), Number(m[2]), Number(m[3]), Number(m[4])]
  const date = new Date(y, mo - 1, d)
  if (h > 23 || date.getMonth() !== mo - 1 || date.getDate() !== d) return null // 2026-13-45 is not a date
  return `${m[1]}-${m[2]}-${m[3]}T${m[4]}:00:00`
}
