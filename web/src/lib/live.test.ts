import { describe, expect, it } from 'vitest'
import type { LiveInfo } from '../api/types'
import { ageLabel, liveAge, warmup } from './live'

const info = (over: Partial<LiveInfo> = {}): LiveInfo => ({
  polled_at_utc: '2026-12-01T04:34:45Z',
  age_sec: 30,
  stale: false,
  forecast_hour: '2026-11-30T23:00:00',
  forecast_generated_at_utc: null,
  forecast_is_current: true,
  history: { hours_with_estimates: 40, first_hour: null, lag_168h_share: 0, full: false },
  recent_score: null,
  source: 'GBFS',
  ...over,
})

describe('live helpers', () => {
  it('labels ages', () => {
    expect(ageLabel(20)).toBe('just now')
    expect(ageLabel(4 * 60 + 10)).toBe('4 min ago')
    expect(ageLabel(2 * 3600 + 5)).toBe('2 h ago')
  })

  it('counts age from the poll time on this device', () => {
    expect(liveAge(info(), Date.parse('2026-12-01T04:39:45Z'))).toBe(300)
  })

  it('reports warm-up until a week of history', () => {
    expect(warmup(info())).toEqual({ warming: true, days: 1 })
    expect(warmup(info({ history: { hours_with_estimates: 200, first_hour: null, lag_168h_share: 0.95, full: true } }))).toEqual({
      warming: false,
      days: 8,
    })
  })
})

describe('how long the live forecast has left', () => {
  it('says whether it is this hour or the next, and the minutes', async () => {
    const { windowNote } = await import('./live')
    const w = (starts_in_min: number, minutes_left: number) => ({
      start: '2026-12-03T09:00:00', end: '2026-12-03T10:00:00', starts_in_min, minutes_left, current: true })
    expect(windowNote(w(0, 48))).toBe('Forecast for this hour, 48 min left.')
    expect(windowNote(w(8, 60))).toBe('Forecast for the next hour, starts in 8 min.')
    expect(windowNote(w(0, 1))).toBe('Forecast for this hour, 1 min left.')
    expect(windowNote(null)).toBeNull()
  })
})
