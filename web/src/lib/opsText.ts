import type { OpsList, OpsStation, RecordCheck, RecordDay } from '../api/types'
import { plural } from './riderText'

/** Wording for the operator view. Terms (bring, clear, riders turned away) are in GLOSSARY.md. */

export type Side = 'bikes' | 'space'

const TZ = 'America/Toronto'

/** The Toronto clock time `minutes` after `isoUtc`: "2:10 p.m.". */
export function clockAfter(isoUtc: string, minutes: number): string {
  const t = new Date(Date.parse(isoUtc) + minutes * 60_000)
  return t.toLocaleTimeString('en-CA', { hour: 'numeric', minute: '2-digit', timeZone: TZ })
}

/** Expected riders, in whole people: "under 1 rider", "1 rider", "73 riders". */
export function riders(expected: number): string {
  if (expected < 0.5) return 'under 1 rider'
  return plural(Math.round(expected), 'rider')
}

export function dispatchSentence(bikes: OpsList, space: OpsList, haveForecast = true): string {
  if (!haveForecast) return 'No forecast for this hour yet.'
  if (!bikes.count && !space.count) return 'Nothing needs moving in the next hour.'
  if (!space.count) return `Bring bikes to ${plural(bikes.count, 'station')}. None needs space.`
  if (!bikes.count) return `Clear space at ${plural(space.count, 'station')}. None needs bikes.`
  return `Bring bikes to ${plural(bikes.count, 'station')} and clear space at ${space.count}.`
}

/** "The forecast is from 3 p.m." when the hourly job has not caught up with the clock. */
export function staleForecastNote(forecastHour: string | null, isCurrent: boolean): string | null {
  if (isCurrent) return null
  if (!forecastHour) return 'The hourly forecast has not run yet, so this ranking may be out of date.'
  const hour = new Date(forecastHour).toLocaleTimeString('en-CA', { hour: 'numeric', minute: '2-digit' })
  return `The forecast is from ${hour}; the hourly job has not run since, so this ranking may be out of date.`
}

/** "If nothing moves, about 73 riders find no bike and 48 find no dock by 2:40 p.m." */
export function stakesSentence(bikes: OpsList, space: OpsList, asOfUtc: string): string | null {
  const parts: string[] = []
  const n = (x: number) => Math.max(1, Math.round(x))
  if (bikes.count) parts.push(`${riders(bikes.turned_away)} find${n(bikes.turned_away) === 1 ? 's' : ''} no bike`)
  if (space.count) {
    const who = parts.length ? String(n(space.turned_away)) : riders(space.turned_away)
    parts.push(`${who} find${!parts.length && n(space.turned_away) === 1 ? 's' : ''} no dock`)
  }
  if (!parts.length) return null
  return `If nothing moves, about ${parts.join(' and ')} by ${clockAfter(asOfUtc, 60)}`
}

export function whenLabel(s: OpsStation, side: Side, asOfUtc: string): string {
  const out = side === 'bikes' ? s.bikes === 0 : s.docks === 0
  if (out) return side === 'bikes' ? 'Empty now' : 'Full now'
  if (s.by_min === null) return side === 'bikes' ? 'May run out' : 'May fill up'
  return `${side === 'bikes' ? 'Empty' : 'Full'} by ${clockAfter(asOfUtc, s.by_min)}`
}

export function moveLabel(s: OpsStation, side: Side): string {
  if (side === 'bikes') return s.all_of_it ? `Fill it: ${s.move}` : `Bring ${s.move}`
  return s.all_of_it ? `Empty it: ${s.move}` : `Clear ${s.move}`
}

const dayName = (iso: string) =>
  new Date(`${iso}T12:00:00`).toLocaleDateString('en-US', { weekday: 'short', month: 'short', day: 'numeric' }).replace(',', '')

export function checkText(c: RecordCheck): { title: string; detail: string } {
  switch (c.id) {
    case 'beats_last_week':
      return {
        title: 'Beats same hour last week',
        detail: c.status === 'waiting' || c.model_mae === null || c.baseline_mae === null
          ? 'Needs a full day with last week’s value at every station, about a week after polling began.'
          : `Off by ${c.model_mae.toFixed(2)} riders per station-hour, against ${c.baseline_mae.toFixed(2)} for same hour last week (${c.rows.toLocaleString('en-CA')} station-hours).`,
      }
    case 'totals_within_10':
      return {
        title: 'Daily totals within 10%',
        detail: c.status === 'waiting' || c.worst_day === null || c.worst_bias_pct === null
          ? 'Needs one full day of forecasts (20 hours or more).'
          : `Worst full day: ${dayName(c.worst_day)}, ${Math.abs(Math.round(c.worst_bias_pct))}% ${c.worst_bias_pct < 0 ? 'low' : 'high'}.`,
      }
    case 'odds_come_true':
      return {
        title: 'Stated chances come true',
        detail: c.status === 'waiting' || c.worst_gap_pts === null
          ? 'Needs an availability check on the poller’s history.'
          : `At ${c.horizon_min} minutes, stated chances came true within ${Math.round(c.worst_gap_pts)} points (${plural(c.hours ?? 0, 'hour')} checked).`,
      }
  }
}

const DAY_MS = 86_400_000
const noon = (iso: string) => Date.parse(`${iso}T12:00:00Z`)
const isoDay = (ms: number) => new Date(ms).toISOString().slice(0, 10)

/** `n` day slots from the record's first day (sliding once it is longer), empty until scored. */
export function slots(days: RecordDay[], n: number): { day: string; rec: RecordDay | null }[] {
  if (!days.length) return []
  const start = Math.max(noon(days[0]!.day), noon(days[days.length - 1]!.day) - (n - 1) * DAY_MS)
  const byDay = new Map(days.map((d) => [d.day, d]))
  return Array.from({ length: n }, (_, i) => {
    const day = isoDay(start + i * DAY_MS)
    return { day, rec: byDay.get(day) ?? null }
  })
}
