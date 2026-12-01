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

/** Smooth start and stop for the column morph. */
export function easeInOut(t: number): number {
  const c = Math.min(1, Math.max(0, t))
  return c < 0.5 ? 4 * c * c * c : 1 - (-2 * c + 2) ** 3 / 2
}
