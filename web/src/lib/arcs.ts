/*
  Ride-flow arcs for the 3D city: each area-to-area connection is a ribbon that rises from where
  its riders started and lands where they docked. Positions are web-mercator units (0..1), the space
  MapLibre's custom layers draw in; height is in the same units (conformal, so a metre up is a metre
  across). Width carries the rides (square root, so the ribbon's area tracks the count).
*/

export interface Flow {
  from: [number, number]
  to: [number, number]
  trips: number
}

/** x, y, z (mercator), u (0 at the start, 1 at the end), seed (per arc, for the pulses), strength (0..1) */
export const FLOATS_PER_VERTEX = 6
export const ARC_SEGMENTS = 48
const EARTH_CIRCUMFERENCE_M = 40_075_016.686
const MAX_WIDTH_M = 150
const MIN_WIDTH_M = 18

export function mercator(lon: number, lat: number): { x: number; y: number; unitsPerMetre: number } {
  const phi = (lat * Math.PI) / 180
  return {
    x: (lon + 180) / 360,
    y: (180 - (180 / Math.PI) * Math.log(Math.tan(Math.PI / 4 + phi / 2))) / 360,
    unitsPerMetre: 1 / (EARTH_CIRCUMFERENCE_M * Math.cos(phi)),
  }
}

/** How high an arc of this length rises at its middle, in metres: longer rides arc higher. */
export function arcHeightM(distanceM: number): number {
  return Math.min(1800, Math.max(260, 0.5 * distanceM)) // high enough to clear the downtown towers
}

/** Triangles for every flow, busiest scale first (the widest ribbon is the busiest connection). */
export function arcVertices(flows: Flow[]): Float32Array {
  const max = Math.max(1, ...flows.map((f) => f.trips))
  const out = new Float32Array(flows.length * ARC_SEGMENTS * 6 * FLOATS_PER_VERTEX)
  let o = 0
  flows.forEach((f, i) => {
    const a = mercator(f.from[0], f.from[1])
    const b = mercator(f.to[0], f.to[1])
    const k = (a.unitsPerMetre + b.unitsPerMetre) / 2
    const dx = b.x - a.x
    const dy = b.y - a.y
    const len = Math.hypot(dx, dy) || 1e-12
    const strength = Math.sqrt(f.trips / max)
    const half = (Math.max(MIN_WIDTH_M, MAX_WIDTH_M * strength) / 2) * k
    const px = (-dy / len) * half
    const py = (dx / len) * half
    const rise = arcHeightM(len / k) * k
    const seed = (i * 0.618034) % 1
    const at = (u: number) => [a.x + dx * u, a.y + dy * u, rise * 4 * u * (1 - u)] as const
    const put = (x: number, y: number, z: number, u: number) => {
      out[o++] = x; out[o++] = y; out[o++] = z; out[o++] = u; out[o++] = seed; out[o++] = strength
    }
    for (let s = 0; s < ARC_SEGMENTS; s += 1) {
      const u0 = s / ARC_SEGMENTS
      const u1 = (s + 1) / ARC_SEGMENTS
      const [x0, y0, z0] = at(u0)
      const [x1, y1, z1] = at(u1)
      // two triangles: (start left, start right, end left), (start right, end right, end left)
      put(x0 - px, y0 - py, z0, u0)
      put(x0 + px, y0 + py, z0, u0)
      put(x1 - px, y1 - py, z1, u1)
      put(x0 + px, y0 + py, z0, u0)
      put(x1 + px, y1 + py, z1, u1)
      put(x1 - px, y1 - py, z1, u1)
    }
  })
  return out
}

/** What the arcs show, said plainly: never more than the share of rides they really carry. */
export function flowCaption(f: { count: number; shown: number; total: number }): string {
  if (!f.count || !f.total) return 'Too few rides this hour: no connection between areas reached 5.'
  const pct = Math.round((f.shown / f.total) * 100)
  const what = f.count === 1 ? 'the 1 connection between areas busy enough to draw' : `the ${f.count} busiest connections between areas`
  return `Where this hour's rides went: ${what}, ${pct}% of ${f.total.toLocaleString('en-CA')} rides.`
}
