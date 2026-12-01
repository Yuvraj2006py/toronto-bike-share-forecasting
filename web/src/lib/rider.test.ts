import { describe, expect, it } from 'vitest'
import type { OutlookStation } from './rider'
import { bestBet, chanceAt, confidence, distanceM, dockPlan, docksNear, fmtPct, nearbyBikes, shortName, walkMinutes } from './rider'

const st = (over: Partial<OutlookStation>): OutlookStation => ({
  id: 1, name: 'Bay St / Dundas St W', lat: 43.6555, lon: -79.3835, bikes: 5, ebikes: 1, docks: 10,
  renting: true, p_bike: Array(12).fill(0.95), p_dock: Array(12).fill(0.99), trend: 0, ...over,
})
const here = { lat: 43.6555, lon: -79.3835 }

describe('rider logic', () => {
  it('measures distance and walking time', () => {
    const north = { lat: here.lat + 0.009, lon: here.lon } // ~1 km
    expect(distanceM(here, north)).toBeGreaterThan(990)
    expect(distanceM(here, north)).toBeLessThan(1010)
    expect(walkMinutes(here, north)).toBeCloseTo((1000 * 1.3) / 80, 0)
  })

  it('reads the chance at any minute off the 5-minute grid', () => {
    const grid = [0.8, 0.6, 0.5]
    expect(chanceAt(grid, true, 0)).toBe(1)
    expect(chanceAt(grid, true, 2.5)).toBeCloseTo(0.9)
    expect(chanceAt(grid, true, 5)).toBeCloseTo(0.8)
    expect(chanceAt(grid, true, 7.5)).toBeCloseTo(0.7)
    expect(chanceAt(grid, true, 60)).toBe(0.5)
    expect(chanceAt(null, true, 5)).toBeNull()
  })

  it('ranks nearby stations by walk and picks the nearest sure one', () => {
    const near = st({ id: 1, lat: here.lat + 0.001, p_bike: Array(12).fill(0.5) })
    const mid = st({ id: 2, lat: here.lat + 0.003 })
    const far = st({ id: 3, lat: here.lat + 0.2 })
    const closed = st({ id: 4, lat: here.lat + 0.0005, renting: false })
    const opts = nearbyBikes([far, mid, near, closed], here)
    expect(opts.map((o) => o.station.id)).toEqual([1, 2])
    expect(bestBet(opts)?.station.id).toBe(2)
    // under 2 minutes away: between "has bikes now" (100%) and the 5-minute value (50%)
    expect(confidence(opts[0]?.chance ?? null)).toBe('likely')
  })

  it('falls back to the highest chance when nothing is sure, and filters e-bikes', () => {
    const a = st({ id: 1, lat: here.lat + 0.001, p_bike: Array(12).fill(0.5), ebikes: 0 })
    const b = st({ id: 2, lat: here.lat + 0.002, p_bike: Array(12).fill(0.8) })
    expect(bestBet(nearbyBikes([a, b], here))?.station.id).toBe(2)
    expect(nearbyBikes([a, b], here, 5, { ebike: true }).map((o) => o.station.id)).toEqual([2])
  })

  it('plans docks near the destination at arrival time, with a backup', () => {
    const dest = { lat: 43.6475, lon: -79.381 }
    const full = st({ id: 10, lat: dest.lat, lon: dest.lon, p_dock: Array(12).fill(0.4) })
    const ok = st({ id: 11, lat: dest.lat + 0.002, lon: dest.lon })
    const ok2 = st({ id: 12, lat: dest.lat + 0.003, lon: dest.lon })
    const opts = docksNear([full, ok, ok2], dest, here, 3)
    expect(opts[0]?.station.id).toBe(10)
    expect(opts[0]?.arriveMin).toBeGreaterThan(3)
    const plan = dockPlan(opts)
    expect(plan.main?.station.id).toBe(11)
    expect(plan.backup?.station.id).toBe(12)
  })

  it('never prints a forecast as certain', () => {
    expect(fmtPct(1)).toBe('99%+')
    expect(fmtPct(0.994)).toBe('99%')
    expect(fmtPct(0)).toBe('under 1%')
    expect(fmtPct(null)).toBe('—')
  })

  it('shortens station names for sentences', () => {
    expect(shortName('Bay St / Dundas St W')).toBe('Bay & Dundas')
    expect(shortName('Union Station')).toBe('Union Station')
  })
})
