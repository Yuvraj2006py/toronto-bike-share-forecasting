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
