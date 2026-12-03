import { describe, expect, it } from 'vitest'
import { STATION_ORBIT_DEG_PER_S, STATION_ZOOM_3D, stationCamera } from './camera'

const at: [number, number] = [-79.3806, 43.6453]
const wide = { narrow: false, contextCollapsed: false, sideCollapsed: false, height: 900 }

describe('the station fly-to camera', () => {
  it('lands at street level, tilted, looking down the street grid from the nearest side', () => {
    // grid quarters are -17, 73, 163, -107; from bearing 60 the nearest is 73, then a 20 degree turn
    const cam = stationCamera(at, 60, 12.3, '3d', wide)
    expect(cam.center).toEqual(at)
    expect(cam.zoom).toBe(STATION_ZOOM_3D)
    expect(cam.pitch).toBe(64)
    expect(cam.bearing).toBeCloseTo(93)
  })

  it('never zooms out on someone already closer', () => {
    expect(stationCamera(at, -17, 16.8, '3d', wide).zoom).toBe(16.8)
  })

  it('stays flat and north-up in 2D', () => {
    const cam = stationCamera(at, 45, 12, '2d', wide)
    expect([cam.pitch, cam.bearing]).toEqual([0, 0])
  })

  it('keeps the station clear of the panels', () => {
    expect(stationCamera(at, 0, 12, '3d', wide).padding).toEqual({ top: 0, bottom: 0, left: 380, right: 400 })
    expect(stationCamera(at, 0, 12, '3d', { ...wide, sideCollapsed: true }).padding.right).toBe(48)
    expect(stationCamera(at, 0, 12, '3d', { ...wide, narrow: true }).padding.bottom).toBe(405)
  })

  it('orbits slowly: a full turn takes well over a minute', () => {
    expect(360 / STATION_ORBIT_DEG_PER_S).toBeGreaterThan(60)
  })
})
