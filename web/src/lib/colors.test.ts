import { describe, expect, it } from 'vitest'
import { RAMP, RAMP_DARK, colorFor, rampGradientCss, relativeLuminance } from './colors'

describe('demand ramp', () => {
  it('gets darker at every stop so order survives colour-vision deficiency', () => {
    const lum = RAMP.map((stop) => relativeLuminance(stop.color))
    for (let i = 1; i < lum.length; i += 1) {
      expect(lum[i]).toBeLessThan(lum[i - 1] ?? 1)
    }
  })

  it('clamps at both ends of the fixed scale', () => {
    expect(colorFor(-3, 10)).toBe(RAMP[0]?.color)
    expect(colorFor(0, 10)).toBe(RAMP[0]?.color)
    expect(colorFor(50, 10)).toBe(RAMP[RAMP.length - 1]?.color)
  })

  it('interpolates between stops', () => {
    const mid = colorFor(0.075 * 10, 10)
    expect(mid).not.toBe(RAMP[0]?.color)
    expect(mid).not.toBe(RAMP[1]?.color)
    expect(mid).toMatch(/^#[0-9a-f]{6}$/)
  })

  it('treats missing values as the lowest colour', () => {
    expect(colorFor(null, 10)).toBe(RAMP[0]?.color)
  })
})

describe('night ramp (dark appearance)', () => {
  it('gets lighter at every stop: on a dark ground, brighter reads as busier', () => {
    const lum = RAMP_DARK.map((stop) => relativeLuminance(stop.color))
    for (let i = 1; i < lum.length; i += 1) {
      expect(lum[i]).toBeGreaterThan(lum[i - 1] ?? 0)
    }
  })

  it('is used for colours and the legend when dark is asked for', () => {
    expect(colorFor(0, 10, true)).toBe(RAMP_DARK[0]?.color)
    expect(colorFor(50, 10, true)).toBe(RAMP_DARK[RAMP_DARK.length - 1]?.color)
    expect(rampGradientCss(true)).toContain(RAMP_DARK[0]!.color)
    expect(rampGradientCss()).toContain(RAMP[0]!.color)
  })
})
