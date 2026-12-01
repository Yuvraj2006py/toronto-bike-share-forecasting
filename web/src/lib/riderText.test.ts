import { describe, expect, it } from 'vitest'
import type { OutlookStation } from './rider'
import { capitalize, endSentence, plural, stock } from './riderText'

const st = (bikes: number, ebikes: number): OutlookStation => ({
  id: 1, name: 'A / B', lat: 0, lon: 0, bikes, ebikes, docks: 5, renting: true, p_bike: null, p_dock: null, trend: null,
})

describe('rider wording', () => {
  it('counts bikes and e-bikes, and leads with e-bikes under the filter', () => {
    expect(stock(st(6, 2))).toBe('6 bikes, 2 e-bikes now')
    expect(stock(st(1, 0))).toBe('1 bike now')
    expect(stock(st(20, 1), true)).toBe('1 e-bike now') // never "20 bikes" when the person asked for e-bikes
  })

  it('ends sentences once and capitalises', () => {
    expect(endSentence('around 12:29 p.m.')).toBe('around 12:29 p.m.')
    expect(endSentence('around 12:29')).toBe('around 12:29.')
    expect(capitalize('2 e-bikes now')).toBe('2 e-bikes now')
    expect(capitalize('six bikes')).toBe('Six bikes')
    expect(plural(1, 'dock')).toBe('1 dock')
  })
})
