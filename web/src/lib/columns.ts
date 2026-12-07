import type { ExpressionSpecification } from 'maplibre-gl'
import type { StationCollection } from '../api/types'

// Stations drawn as 3D columns: each point becomes a small hexagon on the ground, extruded to a
// height proportional to its expected departures. The previous hour's value rides along so the
// map can morph heights when you change the hour instead of jumping.

export const COLUMN_RADIUS_M = 32
export const COLUMN_MAX_M = 340 // height of a station at the top of the colour scale
export const COLUMN_MIN_M = 6

const M_PER_DEG_LAT = 111_320

export function hexagon(lon: number, lat: number, radiusM = COLUMN_RADIUS_M): [number, number][] {
  const dLat = radiusM / M_PER_DEG_LAT
  const dLon = radiusM / (M_PER_DEG_LAT * Math.cos((lat * Math.PI) / 180))
  const ring: [number, number][] = []
  for (let i = 0; i < 6; i += 1) {
    const a = (Math.PI / 3) * i + Math.PI / 6
    ring.push([+(lon + dLon * Math.cos(a)).toFixed(7), +(lat + dLat * Math.sin(a)).toFixed(7)])
  }
  ring.push(ring[0] as [number, number])
  return ring
}

export interface ColumnProps {
  station_id: number
  name: string
  gbm_pred: number
  prev_pred: number
  lon: number
  lat: number
}

export interface ColumnCollection {
  type: 'FeatureCollection'
  features: {
    type: 'Feature'
    id: number
    geometry: { type: 'Polygon'; coordinates: [number, number][][] }
    properties: ColumnProps
  }[]
}

/** Hexagon columns for every station; prev holds last hour's predictions by station id. */
export function toColumns(stations: StationCollection, prev: ReadonlyMap<number, number>): ColumnCollection {
  return {
    type: 'FeatureCollection',
    features: stations.features.map((f) => {
      const [lon, lat] = f.geometry.coordinates
      const pred = f.properties.gbm_pred ?? 0
      return {
        type: 'Feature' as const,
        id: f.properties.station_id,
        geometry: { type: 'Polygon' as const, coordinates: [hexagon(lon, lat)] },
        properties: {
          station_id: f.properties.station_id,
          name: f.properties.name,
          gbm_pred: pred,
          prev_pred: prev.get(f.properties.station_id) ?? 0,
          lon,
          lat,
        },
      }
    }),
  }
}

// Heights use a square-root scale, capped: a 50-ride rush hour still towers over a 5-ride
// station, but never stands a kilometre over the city. Colour carries the exact scale.
export const HEIGHT_CAP = 1.6

/** Column height in metres for an expected-departures value (mirrors the map expression). */
export function heightFor(pred: number, scaleMax: number): number {
  if (!(scaleMax > 0) || !(pred > 0)) return COLUMN_MIN_M
  return Math.max(COLUMN_MIN_M, COLUMN_MAX_M * Math.min(HEIGHT_CAP, Math.sqrt(pred / scaleMax)))
}

// The intro: towers rise in a wave rolling out from downtown (King and Bay) instead of all at once.
const WAVE_CENTER = [-79.381, 43.649] as const
const WAVE_KM = 7     // towers this far out rise last
const WAVE_SPREAD = 1.4 // how much later the edge starts than the centre, in rise lengths

/** How far each tower has risen (0..1) when the intro is `progress` (0..1, linear) of the way
 *  through; reads the feature's own lon/lat, so it works for station columns and grid blocks. */
export function riseExpression(progress: number): ExpressionSpecification | number {
  if (progress >= 1) return 1
  const kmLat = 111.32
  const kmLon = kmLat * Math.cos((WAVE_CENTER[1] * Math.PI) / 180)
  const dx: ExpressionSpecification = ['*', kmLon, ['-', ['get', 'lon'], WAVE_CENTER[0]]]
  const dy: ExpressionSpecification = ['*', kmLat, ['-', ['get', 'lat'], WAVE_CENTER[1]]]
  const far: ExpressionSpecification = ['min', 1, ['/', ['sqrt', ['+', ['*', dx, dx], ['*', dy, dy]]], WAVE_KM]]
  const x: ExpressionSpecification = ['max', 0, ['min', 1, ['-', progress * (1 + WAVE_SPREAD), ['*', WAVE_SPREAD, far]]]]
  return ['*', x, ['*', x, ['-', 3, ['*', 2, x]]]] // smoothstep: ease in and out
}

/** Smooth start and stop for the column morph. */
export function easeInOut(t: number): number {
  const c = Math.min(1, Math.max(0, t))
  return c < 0.5 ? 4 * c * c * c : 1 - (-2 * c + 2) ** 3 / 2
}
