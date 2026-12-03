import type { StationCollection } from '../api/types'

/*
  The skyline at city zoom: stations grouped into square blocks laid on Toronto's own street grid
  (turned the same -17 degrees the camera uses, so blocks run along Yonge, Bay and King), each block
  a tower as tall as the rides its stations expect this hour. Zoomed in, the stations take over.
  A block's value is the sum of its stations (never an average), so the blocks add up to the city.
*/

/** Toronto's street grid runs this many degrees from true north (the camera turns to match). */
export const GRID_BEARING = -17
/** Block side in metres: about two downtown blocks. */
export const BLOCK_M = 420
const INSET = 0.86 // drawn side as a share of the cell: a gap between towers, like streets

const M_PER_DEG_LAT = 111_320
const LAT0 = 43.7 // Toronto: a flat projection is exact enough over the city
const KX = M_PER_DEG_LAT * Math.cos((LAT0 * Math.PI) / 180)
const B = (GRID_BEARING * Math.PI) / 180
const ALONG = { x: Math.sin(B), y: Math.cos(B) } // up the street grid (Yonge)
const ACROSS = { x: Math.cos(B), y: -Math.sin(B) } // across it (King)

export interface BlockProps {
  block_id: number
  name: string
  stations: number
  gbm_pred: number
  prev_pred: number
  lon: number
  lat: number
}

export interface BlockCollection {
  type: 'FeatureCollection'
  features: {
    type: 'Feature'
    id: number
    geometry: { type: 'Polygon'; coordinates: [number, number][][] }
    properties: BlockProps
  }[]
}

const toGrid = (lon: number, lat: number) => {
  const x = lon * KX
  const y = lat * M_PER_DEG_LAT
  return { s: x * ACROSS.x + y * ACROSS.y, t: x * ALONG.x + y * ALONG.y }
}
const fromGrid = (s: number, t: number): [number, number] => {
  const x = s * ACROSS.x + t * ALONG.x
  const y = s * ACROSS.y + t * ALONG.y
  return [+(x / KX).toFixed(7), +(y / M_PER_DEG_LAT).toFixed(7)]
}

/** Blocks for this hour; prev holds last hour's predictions by station id (for the height morph). */
export function toBlocks(stations: StationCollection, prev: ReadonlyMap<number, number>, cellM = BLOCK_M): BlockCollection {
  const cells = new Map<string, { i: number; j: number; pred: number; prev: number; n: number; top: string; topPred: number }>()
  for (const f of stations.features) {
    const [lon, lat] = f.geometry.coordinates
    const { s, t } = toGrid(lon, lat)
    const i = Math.floor(s / cellM)
    const j = Math.floor(t / cellM)
    const key = `${i},${j}`
    const pred = f.properties.gbm_pred ?? 0
    const c = cells.get(key) ?? { i, j, pred: 0, prev: 0, n: 0, top: f.properties.name, topPred: -1 }
    c.pred += pred
    c.prev += prev.get(f.properties.station_id) ?? 0
    c.n += 1
    if (pred > c.topPred) {
      c.top = f.properties.name
      c.topPred = pred
    }
    cells.set(key, c)
  }
  const h = (cellM * INSET) / 2
  return {
    type: 'FeatureCollection',
    features: [...cells.values()].map((c) => {
      const cs = (c.i + 0.5) * cellM
      const ct = (c.j + 0.5) * cellM
      const ring = [fromGrid(cs - h, ct - h), fromGrid(cs + h, ct - h), fromGrid(cs + h, ct + h), fromGrid(cs - h, ct + h)]
      ring.push(ring[0]!)
      const [lon, lat] = fromGrid(cs, ct)
      // from the grid cell, so a block keeps its id from hour to hour (the map's hover state relies on it)
      const id = (c.i + 50_000) * 100_000 + (c.j + 50_000)
      return {
        type: 'Feature' as const,
        id,
        geometry: { type: 'Polygon' as const, coordinates: [ring] },
        properties: { block_id: id, name: c.top, stations: c.n, gbm_pred: c.pred, prev_pred: c.prev, lon, lat },
      }
    }),
  }
}

/** The blocks' own colour scale: the 99th percentile of block totals, at least one ride. */
export function blockScale(blocks: BlockCollection): number {
  const v = blocks.features.map((f) => f.properties.gbm_pred).sort((a, b) => a - b)
  if (!v.length) return 1
  return Math.max(1, v[Math.min(v.length - 1, Math.floor(v.length * 0.99))]!)
}
