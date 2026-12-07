import { describe, expect, it } from 'vitest'
import type { StationCollection } from '../api/types'
import { createExpression } from '@maplibre/maplibre-gl-style-spec'
import { COLUMN_MAX_M, COLUMN_MIN_M, HEIGHT_CAP, easeInOut, heightFor, hexagon, riseExpression, toColumns } from './columns'

describe('station columns', () => {
  it('builds a closed hexagon about the right size around the station', () => {
    const ring = hexagon(-79.38, 43.65, 24) // explicit radius, independent of the default
    expect(ring).toHaveLength(7)
    expect(ring[0]).toEqual(ring[6])
    const lats = ring.map(([, lat]) => lat)
    const spanM = (Math.max(...lats) - Math.min(...lats)) * 111_320
    expect(spanM).toBeGreaterThan(40)
    expect(spanM).toBeLessThan(50)
  })

  it('carries the previous hour so heights can morph', () => {
    const stations: StationCollection = {
      type: 'FeatureCollection',
      features: [
        { type: 'Feature', geometry: { type: 'Point', coordinates: [-79.38, 43.65] }, properties: { station_id: 7000, name: 'A', gbm_pred: 4, actual: 3 } },
        { type: 'Feature', geometry: { type: 'Point', coordinates: [-79.39, 43.66] }, properties: { station_id: 7001, name: 'B', gbm_pred: null, actual: null } },
      ],
    }
    const cols = toColumns(stations, new Map([[7000, 2.5]]))
    expect(cols.features[0]?.id).toBe(7000)
    expect(cols.features[0]?.properties).toMatchObject({ gbm_pred: 4, prev_pred: 2.5 })
    expect(cols.features[1]?.properties).toMatchObject({ gbm_pred: 0, prev_pred: 0 })
  })

  it('puts the top of the colour scale at full height and caps rush-hour spikes', () => {
    expect(heightFor(12, 12)).toBeCloseTo(COLUMN_MAX_M)
    expect(heightFor(3, 12)).toBeCloseTo(COLUMN_MAX_M / 2)
    expect(heightFor(500, 12)).toBeCloseTo(COLUMN_MAX_M * HEIGHT_CAP)
    expect(heightFor(0, 12)).toBe(COLUMN_MIN_M)
  })

  it('eases from 0 to 1 and clamps', () => {
    expect(easeInOut(0)).toBe(0)
    expect(easeInOut(1)).toBe(1)
    expect(easeInOut(2)).toBe(1)
    expect(easeInOut(0.5)).toBeCloseTo(0.5)
  })
})

describe('riseExpression', () => {
  const riseAt = (progress: number, lon: number, lat: number) => {
    const e = riseExpression(progress)
    if (typeof e === 'number') return e
    const c = createExpression(e, 'layers[0].paint.fill-extrusion-height')
    if (c.result !== 'success') throw new Error(JSON.stringify(c.value))
    return c.value.evaluate({ zoom: 13 }, { type: 'Polygon', properties: { lon, lat } } as never) as number
  }
  const downtown = [-79.381, 43.649] as const
  const scarborough = [-79.26, 43.77] as const

  it('raises downtown first, the edges last, and every tower fully at the end', () => {
    expect(riseAt(0, ...downtown)).toBe(0)
    expect(riseAt(0.4, ...downtown)).toBeGreaterThan(0.9)
    expect(riseAt(0.4, ...scarborough)).toBe(0)
    expect(riseAt(0.8, ...scarborough)).toBeGreaterThan(0)
    expect(riseAt(1, ...scarborough)).toBe(1)
  })
})
