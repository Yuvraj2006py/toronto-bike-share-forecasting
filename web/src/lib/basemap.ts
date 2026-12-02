import { setWorkerUrl } from 'maplibre-gl'
import type { Map as MlMap } from 'maplibre-gl'
import { useEffect, useState } from 'react'
import maplibreWorkerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?url'

// Explicit worker URL: nginx must serve .mjs as application/javascript (see nginx.conf).
setWorkerUrl(maplibreWorkerUrl)

/** OpenFreeMap's light vector style: keyless, credited in the footer line. */
export const BASEMAP_URL = 'https://tiles.openfreemap.org/styles/positron'

export function reducedMotion(): boolean {
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

export const DARK_QUERY = '(prefers-color-scheme: dark)'
export const prefersDark = () => window.matchMedia(DARK_QUERY).matches

/** Follows the device between light and dark (every view does; there is no app switch). */
export function usePrefersDark(): boolean {
  const [dark, setDark] = useState(prefersDark)
  useEffect(() => {
    const q = window.matchMedia(DARK_QUERY)
    const on = () => setDark(q.matches)
    q.addEventListener('change', on)
    return () => q.removeEventListener('change', on)
  }, [])
  return dark
}

const LIGHT = { ground: '#f8f8f8', water: '#dfe6e8', park: '#e9efe9', building: '#ececec', casing: '#e2e2e2',
  road: '#ffffff', label: '#4a4a4a', halo: 'rgba(255,255,255,0.8)',
  area: '#f2f2f0', rail: '#dddddd', railDash: '#fafafa', aeroway: '#e8e8e8' }
const DARK = { ground: '#141414', water: '#1b262b', park: '#18211b', building: '#202020', casing: '#1c1c1c',
  road: '#2b2b2b', label: '#b8b8b8', halo: 'rgba(0,0,0,0.75)',
  area: '#171717', rail: '#353535', railDash: '#1c1c1c', aeroway: '#262626' }

// Retint the basemap to the app's ground: a quiet city where only the data carries colour.
// Labels follow the cartography rule for a vector map: text against the ground, a semi-transparent
// halo of the ground colour. Dark is the same map at night (every view follows the device).
// Unknown layer names are skipped.
export function tintBasemap(map: MlMap, dark = false) {
  const c = dark ? DARK : LIGHT
  const set = (id: string, prop: string, value: string | number) => {
    try {
      map.setPaintProperty(id, prop as Parameters<MlMap['setPaintProperty']>[1], value)
    } catch {
      // layer lacks this property
    }
  }
  for (const layer of map.getStyle().layers ?? []) {
    const id = layer.id
    if (layer.type === 'background') set(id, 'background-color', c.ground)
    else if (layer.type === 'fill' && /water/.test(id)) set(id, 'fill-color', c.water)
    else if (layer.type === 'fill' && /park|landcover|wood|grass/.test(id)) set(id, 'fill-color', c.park)
    else if (layer.type === 'fill' && /building/.test(id)) set(id, 'fill-color', c.building)
    else if (layer.type === 'fill' && /landuse|pier|aeroway/.test(id)) set(id, 'fill-color', c.area)
    else if (layer.type === 'line' && /railway.*dash/.test(id)) set(id, 'line-color', c.railDash)
    else if (layer.type === 'line' && /railway/.test(id)) set(id, 'line-color', c.rail)
    else if (layer.type === 'line' && /aeroway/.test(id)) set(id, 'line-color', c.aeroway)
    else if (layer.type === 'line' && /waterway/.test(id)) set(id, 'line-color', c.water)
    else if (layer.type === 'line' && /casing/.test(id)) set(id, 'line-color', c.casing)
    else if (layer.type === 'line' && /road|highway|street|path|bridge|tunnel/.test(id)) set(id, 'line-color', c.road)
    else if (layer.type === 'symbol') {
      // route shields are white plates: at night they glare over the data
      if (/shield/.test(id)) {
        try { map.setLayoutProperty(id, 'visibility', dark ? 'none' : 'visible') } catch { /* no such layer */ }
      }
      set(id, 'text-color', c.label)
      set(id, 'text-halo-color', c.halo)
      set(id, 'text-halo-width', 1.2)
    }
  }
}

// Data layers sit above every land, road and building shape but under the labels that follow them.
export function labelsBeforeId(map: MlMap): string | undefined {
  const layers = map.getStyle().layers ?? []
  let lastShape = -1
  layers.forEach((layer, i) => {
    if (layer.type === 'fill' || layer.type === 'line' || layer.type === 'fill-extrusion') lastShape = i
  })
  return layers.find((layer, i) => i > lastShape && layer.type === 'symbol')?.id
}
