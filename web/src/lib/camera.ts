import { GRID_BEARING } from './blocks'

/*
  Flying to a station: the camera swoops down and lands at street level, turned to look along
  Toronto's street grid from whichever side is nearest to where it was (so the turn stays short),
  plus a small angle so the street reads as a canyon rather than a flat corridor. Then it drifts
  slowly round the station until the person touches the map.
*/

export const STATION_ZOOM_3D = 15.6
export const STATION_ZOOM_2D = 14
export const STATION_PITCH = 64
export const STATION_ORBIT_DEG_PER_S = 4 // a full turn in 90 s: a drift, not a spin
const LANDING_TURN = 20

export interface PanelLayout {
  narrow: boolean
  contextCollapsed: boolean
  sideCollapsed: boolean
  height: number
}

export interface StationCamera {
  center: [number, number]
  zoom: number
  pitch: number
  bearing: number
  padding: { top: number; bottom: number; left: number; right: number }
}

const angleGap = (a: number, b: number) => Math.abs(((a - b + 540) % 360) - 180)

/** The grid-aligned bearing nearest to `bearing` (one of the four directions the streets run). */
export function nearestGridBearing(bearing: number): number {
  const quarters = [0, 1, 2, 3].map((k) => GRID_BEARING + k * 90)
  return quarters.reduce((best, q) => (angleGap(q, bearing) < angleGap(best, bearing) ? q : best))
}

export function stationCamera(center: [number, number], bearing: number, zoom: number, mode: '3d' | '2d',
  layout: PanelLayout): StationCamera {
  const flat = mode === '2d'
  return {
    center,
    zoom: Math.max(zoom, flat ? STATION_ZOOM_2D : STATION_ZOOM_3D),
    pitch: flat ? 0 : STATION_PITCH,
    bearing: flat ? 0 : nearestGridBearing(bearing) + LANDING_TURN,
    padding: layout.narrow
      ? { top: 0, bottom: Math.round(layout.height * 0.45), left: 0, right: 0 }
      : { top: 0, bottom: 0, left: layout.contextCollapsed ? 48 : 380, right: layout.sideCollapsed ? 48 : 400 },
  }
}
