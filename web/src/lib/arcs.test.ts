import { describe, expect, it } from 'vitest'
import { ARC_SEGMENTS, FLOATS_PER_VERTEX, arcHeightM, arcVertices, mercator } from './arcs'

const union = { from: [-79.3806, 43.6453] as [number, number], to: [-79.3871, 43.6629] as [number, number], trips: 40 }

describe('ride-flow arcs', () => {
  it('projects like MapLibre: lon -180 is x 0, the equator is y 0.5, and Toronto sits north of it', () => {
    expect(mercator(-180, 0).x).toBeCloseTo(0)
    expect(mercator(0, 0).y).toBeCloseTo(0.5)
    expect(mercator(-79.38, 43.65).y).toBeLessThan(0.5)
  })

  it('makes two triangles per segment for every arc', () => {
    const v = arcVertices([union, { ...union, trips: 5 }])
    expect(v.length).toBe(2 * ARC_SEGMENTS * 6 * FLOATS_PER_VERTEX)
  })

  it('leaves the ground at the start, peaks halfway, lands at the end', () => {
    const v = arcVertices([union])
    const z = (i: number) => v[i * FLOATS_PER_VERTEX + 2]!
    const u = (i: number) => v[i * FLOATS_PER_VERTEX + 3]!
    expect(z(0)).toBeCloseTo(0)
    expect(u(0)).toBeCloseTo(0)
    const last = v.length / FLOATS_PER_VERTEX - 1
    expect(z(last)).toBeCloseTo(0)
    expect(u(last)).toBeCloseTo(1)
    const mid = (ARC_SEGMENTS / 2) * 6 // first vertex of the middle segment sits at u = 0.5
    expect(u(mid)).toBeCloseTo(0.5)
    expect(z(mid)).toBeGreaterThan(z(6))
  })

  it('rises higher for a longer ride, within limits', () => {
    expect(arcHeightM(500)).toBeLessThan(arcHeightM(3000))
    expect(arcHeightM(50)).toBeGreaterThanOrEqual(260)
    expect(arcHeightM(50_000)).toBeLessThanOrEqual(1800)
  })

  it('draws busier connections wider (square root, so area tracks rides)', () => {
    const v = arcVertices([union, { ...union, trips: 10 }])
    const width = (arc: number) => {
      const base = arc * ARC_SEGMENTS * 6 * FLOATS_PER_VERTEX
      return Math.hypot(v[base]! - v[base + FLOATS_PER_VERTEX]!, v[base + 1]! - v[base + FLOATS_PER_VERTEX + 1]!)
    }
    expect(width(0) / width(1)).toBeCloseTo(2, 1) // 40 rides vs 10: twice as wide
  })
})

describe('the flow caption', () => {
  it('says how many connections and what share of the hour\'s rides they carry', async () => {
    const { flowCaption } = await import('./arcs')
    expect(flowCaption({ count: 60, shown: 1130, total: 3126 }))
      .toBe('Where this hour\'s rides went: the 60 busiest connections between areas, 36% of 3,126 rides.')
    expect(flowCaption({ count: 1, shown: 6, total: 40 }))
      .toBe('Where this hour\'s rides went: the 1 connection between areas busy enough to draw, 15% of 40 rides.')
    expect(flowCaption({ count: 0, shown: 0, total: 0 })).toBe('Too few rides this hour: no connection between areas reached 5.')
  })
})
