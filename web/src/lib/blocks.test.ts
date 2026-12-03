import { describe, expect, it } from 'vitest'
import type { StationCollection } from '../api/types'
import { BLOCK_M, GRID_BEARING, blockScale, toBlocks } from './blocks'

const M_PER_DEG_LAT = 111_320
const at = (id: number, lon: number, lat: number, pred: number, name = `S${id}`) => ({
  type: 'Feature' as const,
  geometry: { type: 'Point' as const, coordinates: [lon, lat] as [number, number] },
  properties: { station_id: id, name, gbm_pred: pred, actual: null },
})
const collection = (features: ReturnType<typeof at>[]): StationCollection => ({ type: 'FeatureCollection', features })

// Union Station, and points a known distance north of it
const U = { lon: -79.3806, lat: 43.6453 }
const north = (m: number) => U.lat + m / M_PER_DEG_LAT

describe('blocks on the street grid', () => {
  it('puts stations a few steps apart in one block and a kilometre apart in different blocks', () => {
    const b = toBlocks(collection([at(1, U.lon, U.lat, 3), at(2, U.lon, north(40), 2), at(3, U.lon, north(1000), 5)]), new Map())
    expect(b.features).toHaveLength(2)
    const big = b.features.find((f) => f.properties.stations === 2)!
    expect(big.properties.gbm_pred).toBe(5)
  })

  it('never loses a ride: the blocks add up to the city total, this hour and last', () => {
    const pts = Array.from({ length: 60 }, (_, i) => at(i, U.lon + (i % 8) * 0.004, north(Math.floor(i / 8) * 350), (i % 7) + 0.5))
    const prev = new Map(pts.map((p) => [p.properties.station_id, 1]))
    const b = toBlocks(collection(pts), prev)
    const sum = (k: 'gbm_pred' | 'prev_pred') => b.features.reduce((s, f) => s + f.properties[k], 0)
    expect(sum('gbm_pred')).toBeCloseTo(pts.reduce((s, p) => s + p.properties.gbm_pred, 0))
    expect(sum('prev_pred')).toBeCloseTo(60)
  })

  it('names a block after its busiest station', () => {
    const b = toBlocks(collection([at(1, U.lon, U.lat, 1, 'Quiet St'), at(2, U.lon, north(30), 9, 'Union Station')]), new Map())
    expect(b.features[0]!.properties.name).toBe('Union Station')
  })

  it('draws each block as a closed square turned to the street grid, a little smaller than its cell', () => {
    const f = toBlocks(collection([at(1, U.lon, U.lat, 1)]), new Map()).features[0]!
    const ring = f.geometry.coordinates[0]!
    expect(ring).toHaveLength(5)
    expect(ring[4]).toEqual(ring[0])
    // one edge, in metres, points along the grid (Yonge runs 17 degrees west of north)
    const [a, b] = [ring[0]!, ring[1]!]
    const dx = (b[0] - a[0]) * M_PER_DEG_LAT * Math.cos((U.lat * Math.PI) / 180)
    const dy = (b[1] - a[1]) * M_PER_DEG_LAT
    const edge = Math.hypot(dx, dy)
    expect(edge).toBeLessThan(BLOCK_M)
    expect(edge).toBeGreaterThan(BLOCK_M * 0.7)
    const angle = ((Math.atan2(dx, dy) * 180) / Math.PI + 360) % 90 // bearing of the edge, folded to a quarter turn
    expect(Math.min(Math.abs(angle - (GRID_BEARING + 90)), Math.abs(angle - (GRID_BEARING + 90 - 90)))).toBeLessThan(1)
  })

  it('scales colour by the busy end of the blocks, never below one ride', () => {
    const b = toBlocks(collection([at(1, U.lon, U.lat, 0.2)]), new Map())
    expect(blockScale(b)).toBe(1)
  })
})

describe('block ids', () => {
  it('keep the same id for the same block from one hour to the next', () => {
    const a = toBlocks(collection([at(1, U.lon, U.lat, 3), at(3, U.lon, north(1000), 5)]), new Map())
    const b = toBlocks(collection([at(3, U.lon, north(1000), 2), at(1, U.lon, U.lat, 9)]), new Map()) // other order
    const idOf = (c: typeof a, lat: number) => c.features.find((f) => Math.abs(f.properties.lat - lat) < 0.003)!.id
    expect(idOf(a, U.lat)).toBe(idOf(b, U.lat))
    expect(idOf(a, north(1000))).toBe(idOf(b, north(1000)))
  })
})
