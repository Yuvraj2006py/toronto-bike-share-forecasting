import { formatHourRange } from './hour'

/*
  A station in plain words, for someone who just walked in: what happens there this hour, then what
  that means for the station by the end of it. Whole bikes, never a false zero ("under 1 bike"), and
  a warning only when the chance-of-a-bike model says so (no assumed numbers).
*/

const WARN_BELOW = 0.7

const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1)

/** "about 5 bikes", "about 1 bike", "under 1 bike". */
export function bikes(expected: number): string {
  if (expected < 0.5) return 'under 1 bike'
  const n = Math.round(expected)
  return `about ${n} bike${n === 1 ? '' : 's'}`
}

const count = (expected: number) => (expected < 0.5 ? 'under 1' : String(Math.round(expected)))
const one = (expected: number) => expected < 1.5

/** "10–11 AM" for the hour starting at `iso`; "11 AM" for its end. */
const range = (iso: string) => formatHourRange(iso).slice(4)
const endOf = (iso: string) => {
  const r = range(iso)
  const end = r.split('–')[1]!
  return /AM|PM/.test(end) ? end : `${end} ${r.slice(-2)}`
}

export function flowHeadline(departures: number, arrivals: number | null, hourIso: string): string {
  if (arrivals === null) return `${cap(bikes(departures))} ${one(departures) ? 'is' : 'are'} expected to leave, ${range(hourIso)}.`
  return `${cap(bikes(departures))} ${one(departures) ? 'leaves' : 'leave'} and ${count(arrivals)} ${one(arrivals) ? 'arrives' : 'arrive'}, ${range(hourIso)}.`
}

export interface StockNowLite { bikes: number; docks: number; renting: boolean }
export interface HourAhead { p_bike_end: number | null; p_dock_end: number | null }

export function outlookLine(now: StockNowLite, departures: number, arrivals: number | null, chances: HourAhead | null,
  hourIso: string): { text: string; tone: 'ok' | 'warn' } {
  if (!now.renting) return { text: 'Not renting right now.', tone: 'warn' }
  const end = endOf(hourIso)
  const pct = (p: number) => `${Math.round(p * 100)}%`
  // already empty or full: say so, then the chance it changes within the hour
  if (now.bikes === 0) {
    const odds = chances?.p_bike_end != null ? `${pct(chances.p_bike_end)} chance a bike is back by ${end}.` : ''
    return { text: odds || 'No bikes right now.', tone: 'warn' }
  }
  if (now.docks === 0) {
    const odds = chances?.p_dock_end != null ? `${pct(chances.p_dock_end)} chance a dock is free by ${end}.` : ''
    return { text: odds || 'No free docks right now.', tone: 'warn' }
  }
  if (chances?.p_bike_end != null && chances.p_bike_end < WARN_BELOW) {
    return { text: `May run out of bikes before ${end}: ${pct(chances.p_bike_end)} chance a bike is there by then.`, tone: 'warn' }
  }
  if (chances?.p_dock_end != null && chances.p_dock_end < WARN_BELOW) {
    return { text: `May fill up before ${end}: ${pct(chances.p_dock_end)} chance a dock is free by then.`, tone: 'warn' }
  }
  // from the same rounded figures the headline shows, so what a reader sees adds up (37 + 6 - 5 = 38)
  const then = Math.max(0, Math.min(now.bikes + now.docks, now.bikes + Math.round(arrivals ?? 0) - Math.round(departures)))
  return { text: `About ${then} bike${then === 1 ? '' : 's'} by ${end}. Should have bikes and free docks all hour.`, tone: 'ok' }
}

/** Replay: how close the forecast came to what really happened. */
export function replayVerdict(predicted: number | null, actual: number | null): string | null {
  if (predicted === null || actual === null) return null
  const p = Math.round(predicted)
  if (Math.abs(actual - predicted) <= Math.max(1, 0.15 * actual)) return `Forecast ${p}, and ${actual} actually left. Close.`
  return actual < predicted
    ? `Forecast ${p}, but ${actual} actually left: ${p - actual} fewer than expected.`
    : `Forecast ${p}, but ${actual} actually left: ${actual - p} more than expected.`
}

export interface StationAccuracyLite {
  gbm_mae: number | null
  baseline_mae: number | null
  baseline: string
  actual_total: number | null
  predicted_total: number | null
}

/** How good the forecast has been at this station, in two plain sentences. */
export function trackRecordLines(acc: StationAccuracyLite): string[] {
  const guess = acc.baseline === 'station_how_4w' ? 'the average of the last 4 weeks' : 'copying last week'
  const lines: string[] = []
  if (acc.gbm_mae !== null) {
    const within = `Usually within about ${Math.max(1, Math.round(acc.gbm_mae))} bikes an hour of what really happened.`
    const vs = acc.baseline_mae === null ? ''
      : acc.gbm_mae <= acc.baseline_mae
        ? ` The simple guess, ${guess}, was within about ${Math.max(1, Math.round(acc.baseline_mae))}.`
        : ` The simple guess, ${guess}, did a little better here.`
    lines.push(within + vs)
  }
  if (acc.predicted_total !== null && acc.actual_total) {
    const off = Math.round(((acc.predicted_total - acc.actual_total) / acc.actual_total) * 100)
    const how = off === 0 ? 'spot on' : `${Math.abs(off)}% ${off < 0 ? 'low' : 'high'}`
    lines.push(`In total it expected ${acc.predicted_total.toLocaleString('en-CA')} rides and ${acc.actual_total.toLocaleString('en-CA')} happened: ${how}.`)
  }
  return lines
}
