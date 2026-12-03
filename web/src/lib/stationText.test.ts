import { describe, expect, it } from 'vitest'
import { bikes, flowHeadline, outlookLine, replayVerdict } from './stationText'

describe('a station in plain words', () => {
  it('counts bikes in whole numbers, never a false zero', () => {
    expect(bikes(4.6)).toBe('about 5 bikes')
    expect(bikes(1.2)).toBe('about 1 bike')
    expect(bikes(0.3)).toBe('under 1 bike')
  })

  it('leads with what leaves and what arrives in the hour', () => {
    expect(flowHeadline(4.6, 6.1, '2026-12-03T10:00:00')).toBe('About 5 bikes leave and 6 arrive, 10–11 AM.')
    expect(flowHeadline(1.1, 0.2, '2026-12-03T12:00:00')).toBe('About 1 bike leaves and under 1 arrives, 12–1 PM.')
    expect(flowHeadline(14.8, null, '2026-08-05T08:00:00')).toBe('About 15 bikes are expected to leave, 8–9 AM.')
  })

  it('says what that means for the station by the end of the hour', () => {
    const now = { bikes: 37, docks: 20, renting: true }
    expect(outlookLine(now, 4.6, 6.1, { p_bike_end: 0.99, p_dock_end: 0.97 }, '2026-12-03T10:00:00'))
      .toEqual({ text: 'About 38 bikes by 11 AM. Should have bikes and free docks all hour.', tone: 'ok' })
    expect(outlookLine({ bikes: 2, docks: 17, renting: true }, 6, 1, { p_bike_end: 0.35, p_dock_end: 0.99 }, '2026-12-03T10:00:00'))
      .toEqual({ text: 'May run out of bikes before 11 AM: 35% chance a bike is there by then.', tone: 'warn' })
    expect(outlookLine({ bikes: 18, docks: 1, renting: true }, 1, 5, { p_bike_end: 0.99, p_dock_end: 0.4 }, '2026-12-03T10:00:00'))
      .toEqual({ text: 'May fill up before 11 AM: 40% chance a dock is free by then.', tone: 'warn' })
    expect(outlookLine({ bikes: 0, docks: 42, renting: true }, 3.3, 2.2, { p_bike_end: 0.53, p_dock_end: 1 }, '2026-12-03T10:00:00'))
      .toEqual({ text: '53% chance a bike is back by 11 AM.', tone: 'warn' })
    expect(outlookLine({ bikes: 20, docks: 0, renting: true }, 1, 3, { p_bike_end: 1, p_dock_end: 0.6 }, '2026-12-03T10:00:00'))
      .toEqual({ text: '60% chance a dock is free by 11 AM.', tone: 'warn' })
    expect(outlookLine({ bikes: 0, docks: 0, renting: false }, 0, 0, null, '2026-12-03T10:00:00'))
      .toEqual({ text: 'Not renting right now.', tone: 'warn' })
  })

  it('in the replay, says plainly how close the forecast came', () => {
    expect(replayVerdict(14.8, 15)).toBe('Forecast 15, and 15 actually left. Close.')
    expect(replayVerdict(9.2, 4)).toBe('Forecast 9, but 4 actually left: 5 fewer than expected.')
    expect(replayVerdict(2, 7)).toBe('Forecast 2, but 7 actually left: 5 more than expected.')
    expect(replayVerdict(3, null)).toBeNull()
  })
})

describe('the track record in plain words', () => {
  it('says how close the forecast usually is, against the simple guess, and the totals', async () => {
    const { trackRecordLines } = await import('./stationText')
    const acc = { hours: 1300, gbm_mae: 4.25, baseline_mae: 4.8, baseline: 'station_how_4w', actual_total: 17679, predicted_total: 17068 }
    expect(trackRecordLines(acc)).toEqual([
      'Usually within about 4 bikes an hour of what really happened. The simple guess, the average of the last 4 weeks, was within about 5.',
      'In total it expected 17,068 rides and 17,679 happened: 3% low.',
    ])
    const worse = { ...acc, gbm_mae: 5.2 }
    expect(trackRecordLines(worse)[0]).toBe('Usually within about 5 bikes an hour of what really happened. The simple guess, the average of the last 4 weeks, did a little better here.')
  })
})
