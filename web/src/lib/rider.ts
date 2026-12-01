/** Rider logic: everything that needs the person's location runs here, on the device. */

export interface OutlookStation {
  id: number
  name: string
  lat: number
  lon: number
  bikes: number
  ebikes: number
  docks: number
  renting: boolean
  /** chance of at least one bike at step, 2*step, ... minutes from the newest poll */
  p_bike: number[] | null
  /** chance of at least one free dock, same grid */
  p_dock: number[] | null
  /** expected arrivals minus departures per hour: + filling, - emptying */
  trend: number | null
}

export interface LatLon {
  lat: number
  lon: number
}

/** Streets add about 30% to a straight line in Toronto's grid. */
export const DETOUR = 1.3
/** Walking pace, metres a minute (about 4.8 km/h). */
export const WALK_M_PER_MIN = 80
/** Riding pace, metres a minute (15 km/h, a relaxed city ride). */
export const RIDE_M_PER_MIN = 250
/** Stations farther than this walk are left out of "near you". */
export const MAX_WALK_MIN = 15
export const SURE = 0.9
export const RISKY = 0.7

export function distanceM(a: LatLon, b: LatLon): number {
  const R = 6_371_000
  const toRad = (d: number) => (d * Math.PI) / 180
  const dLat = toRad(b.lat - a.lat)
  const dLon = toRad(b.lon - a.lon)
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(toRad(a.lat)) * Math.cos(toRad(b.lat)) * Math.sin(dLon / 2) ** 2
  return 2 * R * Math.asin(Math.min(1, Math.sqrt(h)))
}

export const walkMinutes = (a: LatLon, b: LatLon) => (distanceM(a, b) * DETOUR) / WALK_M_PER_MIN
export const rideMinutes = (a: LatLon, b: LatLon) => (distanceM(a, b) * DETOUR) / RIDE_M_PER_MIN

/**
 * Chance at `minutes` from now, read off the 5-minute grid. Minute 0 is what the station shows
 * now (1 or 0); between grid points the chance is interpolated; past the last point it holds.
 */
export function chanceAt(grid: number[] | null, nowHas: boolean, minutes: number, stepMin = 5): number | null {
  if (!grid || grid.length === 0) return null
  const m = Math.max(0, minutes)
  const pos = m / stepMin
  if (pos >= grid.length) return grid[grid.length - 1] ?? null
  const lo = Math.floor(pos)
  const before = lo === 0 ? (nowHas ? 1 : 0) : (grid[lo - 1] ?? 0)
  const after = grid[lo] ?? before
  return before + (after - before) * (pos - lo)
}

export type Confidence = 'sure' | 'likely' | 'risky' | 'unknown'

export function confidence(p: number | null): Confidence {
  if (p === null) return 'unknown'
  if (p >= SURE) return 'sure'
  if (p >= RISKY) return 'likely'
  return 'risky'
}

export interface Option {
  station: OutlookStation
  walkMin: number
  /** chance at the minute the person would get there */
  chance: number | null
}

export interface Filters {
  ebike?: boolean
}

/** Stations within a 15-minute walk, nearest first, judged at each one's own walking time. */
export function nearbyBikes(stations: OutlookStation[], at: LatLon, stepMin = 5, filters: Filters = {}): Option[] {
  return stations
    .filter((s) => s.renting && (!filters.ebike || s.ebikes > 0))
    .map((s) => {
      const walkMin = walkMinutes(at, s)
      return { station: s, walkMin, chance: chanceAt(s.p_bike, s.bikes > 0, walkMin, stepMin) }
    })
    .filter((o) => o.walkMin <= MAX_WALK_MIN)
    .sort((a, b) => a.walkMin - b.walkMin)
}

/** The nearest option the person can count on (90%+); failing that, the best chance on offer. */
export function bestBet(options: Option[]): Option | null {
  const sure = options.find((o) => o.chance !== null && o.chance >= SURE)
  if (sure) return sure
  let best: Option | null = null
  for (const o of options) if (o.chance !== null && (best === null || o.chance > (best.chance ?? 0))) best = o
  return best
}

export interface DockOption extends Option {
  /** walk from the dock to where the person is going */
  walkFromMin: number
  /** minutes from now until they reach the dock */
  arriveMin: number
}

/**
 * Docks near a destination, judged at the minute the rider gets there: the walk to the pick-up,
 * then the ride from the pick-up to each dock.
 */
export function docksNear(stations: OutlookStation[], destination: LatLon, from: LatLon, startMin: number,
  stepMin = 5, maxWalkMin = 8): DockOption[] {
  return stations
    .filter((s) => s.renting)
    .map((s) => {
      const walkFromMin = walkMinutes(s, destination)
      const arriveMin = startMin + rideMinutes(from, s)
      return {
        station: s, walkMin: walkFromMin, walkFromMin, arriveMin,
        chance: chanceAt(s.p_dock, s.docks > 0, arriveMin, stepMin),
      }
    })
    .filter((o) => o.walkFromMin <= maxWalkMin)
    .sort((a, b) => a.walkFromMin - b.walkFromMin)
}

/** The nearest dock to the destination the rider can count on, and a backup after it. */
export function dockPlan(options: DockOption[]): { main: DockOption | null; backup: DockOption | null } {
  const ranked = options.filter((o) => o.chance !== null)
  const main = ranked.find((o) => (o.chance ?? 0) >= SURE) ?? [...ranked].sort((a, b) => (b.chance ?? 0) - (a.chance ?? 0))[0] ?? null
  const backup = ranked.find((o) => o !== main && (o.chance ?? 0) >= SURE) ?? null
  return { main, backup }
}

export const fmtMin = (m: number) => `${Math.max(1, Math.round(m))} min`
/** Never "100%" or "0%": a forecast is never certain. */
export function fmtPct(p: number | null): string {
  if (p === null) return '—'
  if (p >= 0.995) return '99%+'
  if (p < 0.005) return 'under 1%'
  return `${Math.round(p * 100)}%`
}

/** How a station is moving this hour, in words. */
export function trendWord(trend: number | null): string | null {
  if (trend === null) return null
  if (trend <= -1.5) return 'emptying'
  if (trend >= 1.5) return 'filling up'
  return null
}

/** Short street names for sentences: "Bay St / Dundas St W" -> "Bay & Dundas". */
export function shortName(name: string): string {
  const parts = name.split('/').map((p) => p.trim()).filter(Boolean)
  if (parts.length !== 2) return name
  const strip = (p: string) => p.replace(/\s+(St|Ave|Rd|Blvd|Dr|Cres|Pl|Ct|Ln|Way|Pkwy|Terr|Sq|Gate)\b\.?.*$/i, '').trim()
  const a = strip(parts[0] ?? '')
  const b = strip(parts[1] ?? '')
  return a && b ? `${a} & ${b}` : name
}
