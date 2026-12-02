import { describe, expect, it } from 'vitest'
import type { RecordDay } from '../api/types'
import { slots } from './opsText'

const day = (d: string): RecordDay => ({
  day: d, hours: 24, predicted: 1, estimated: 1, bias_pct: 0, mae: 0, baseline_rows: 0, baseline_mae: null, mae_on_baseline_rows: null,
})

describe('the two-week strip', () => {
  it('starts on the first scored day and leaves the rest of the fortnight empty', () => {
    const s = slots([day('2026-11-30'), day('2026-12-01')], 14)
    expect(s).toHaveLength(14)
    expect(s[0]!.day).toBe('2026-11-30')
    expect(s[1]!.rec?.day).toBe('2026-12-01')
    expect(s[13]).toEqual({ day: '2026-12-13', rec: null })
  })

  it('slides to the last fortnight once the record is longer', () => {
    const days = Array.from({ length: 20 }, (_, i) => day(`2026-12-${String(i + 1).padStart(2, '0')}`))
    const s = slots(days, 14)
    expect(s[0]!.day).toBe('2026-12-07')
    expect(s[13]!.day).toBe('2026-12-20')
  })
})
