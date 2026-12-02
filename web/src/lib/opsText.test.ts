import { describe, expect, it } from 'vitest'
import type { OpsList, OpsStation, RecordCheck } from '../api/types'
import { checkText, dispatchSentence, moveLabel, riders, stakesSentence, staleForecastNote, whenLabel } from './opsText'

const list = (count: number, turned_away = 0, move = 0): OpsList => ({ count, turned_away, move, stations: [] })
const st = (over: Partial<OpsStation>): OpsStation => ({
  id: 1, name: 'A / B', lat: 0, lon: 0, bikes: 3, docks: 10, capacity: 13, dep_rate: 4, arr_rate: 1,
  turned_away_pickup: 1, turned_away_dropoff: 0, by_min: 30, move: 4, all_of_it: false, ...over,
})
// 18:40 UTC is 1:40 p.m. in Toronto in December
const AS_OF = '2026-12-01T18:40:00+00:00'

describe('the dispatch sentence', () => {
  it('names both jobs, one, or none', () => {
    expect(dispatchSentence(list(91), list(48))).toBe('Bring bikes to 91 stations and clear space at 48.')
    expect(dispatchSentence(list(1), list(0))).toBe('Bring bikes to 1 station. None needs space.')
    expect(dispatchSentence(list(0), list(3))).toBe('Clear space at 3 stations. None needs bikes.')
    expect(dispatchSentence(list(0), list(0))).toBe('Nothing needs moving in the next hour.')
  })

  it('never gives an all-clear without a forecast, and flags an old one', () => {
    expect(dispatchSentence(list(0), list(0), false)).toBe('No forecast for this hour yet.')
    expect(staleForecastNote('2026-12-01T15:00:00', false))
      .toBe('The forecast is from 3:00 p.m.; the hourly job has not run since, so this ranking may be out of date.')
    expect(staleForecastNote('2026-12-01T15:00:00', true)).toBeNull()
  })

  it('says what happens if nothing moves, in whole riders', () => {
    expect(stakesSentence(list(91, 73.2), list(48, 48.1), AS_OF))
      .toBe('If nothing moves, about 73 riders find no bike and 48 find no dock by 2:40 p.m.')
    expect(stakesSentence(list(2, 1.2), list(0), AS_OF)).toBe('If nothing moves, about 1 rider finds no bike by 2:40 p.m.')
    expect(stakesSentence(list(0), list(0), AS_OF)).toBeNull()
  })

  it('never prints a fraction of a rider', () => {
    expect(riders(0.6)).toBe('1 rider')
    expect(riders(0.3)).toBe('under 1 rider')
    expect(riders(2.5)).toBe('3 riders')
  })
})

describe('a station row', () => {
  it('says when it runs out, from the poll time', () => {
    expect(whenLabel(st({ bikes: 0, by_min: 5 }), 'bikes', AS_OF)).toBe('Empty now')
    expect(whenLabel(st({ by_min: 30 }), 'bikes', AS_OF)).toBe('Empty by 2:10 p.m.')
    expect(whenLabel(st({ docks: 0, by_min: 5 }), 'space', AS_OF)).toBe('Full now')
    expect(whenLabel(st({ by_min: null }), 'space', AS_OF)).toBe('May fill up')
  })

  it('says what to move, and when even that falls short', () => {
    expect(moveLabel(st({ move: 4 }), 'bikes')).toBe('Bring 4')
    expect(moveLabel(st({ move: 10, all_of_it: true }), 'bikes')).toBe('Fill it: 10')
    expect(moveLabel(st({ move: 6 }), 'space')).toBe('Clear 6')
    expect(moveLabel(st({ move: 12, all_of_it: true }), 'space')).toBe('Empty it: 12')
  })
})

describe('the launch checks', () => {
  it('words each check for its status', () => {
    const beat: RecordCheck = { id: 'beats_last_week', status: 'pass', model_mae: 0.48, baseline_mae: 0.56, rows: 2140 }
    expect(checkText(beat)).toEqual({
      title: 'Beats same hour last week',
      detail: 'Off by 0.48 riders per station-hour, against 0.56 for same hour last week (2,140 station-hours).',
    })
    const wait: RecordCheck = { id: 'beats_last_week', status: 'waiting', model_mae: null, baseline_mae: null, rows: 0 }
    expect(checkText(wait).detail).toBe('Needs a full day with last week’s value at every station, about a week after polling began.')
    const totals: RecordCheck = { id: 'totals_within_10', status: 'fail', worst_day: '2026-11-30', worst_bias_pct: -33.3 }
    expect(checkText(totals).detail).toBe('Worst full day: Mon Nov 30, 33% low.')
    const odds: RecordCheck = { id: 'odds_come_true', status: 'pass', worst_gap_pts: 4.6, hours: 29, horizon_min: 30 }
    expect(checkText(odds).detail).toBe('At 30 minutes, stated chances came true within 5 points (29 hours checked).')
  })
})
