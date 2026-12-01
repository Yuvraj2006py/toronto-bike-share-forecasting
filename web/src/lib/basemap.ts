import { setWorkerUrl } from 'maplibre-gl'
import type { Map as MlMap } from 'maplibre-gl'
import maplibreWorkerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?url'

// Explicit worker URL: nginx must serve .mjs as application/javascript (see nginx.conf).
setWorkerUrl(maplibreWorkerUrl)

/** OpenFreeMap's light vector style: keyless, credited in the footer line. */
export const BASEMAP_URL = 'https://tiles.openfreemap.org/styles/positron'

export function reducedMotion(): boolean {
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

// Retint the light basemap to the dealt ground (#f8f8f8): a pale city where only the data
// carries colour. Labels follow the cartography rule for a light vector map: dark text, a light
// semi-transparent halo. Unknown layer names are skipped.
export function tintBasemap(map: MlMap) {
  const set = (id: string, prop: string, value: string | number) => {
    try {
      map.setPaintProperty(id, prop as Parameters<MlMap['setPaintProperty']>[1], value)
    } catch {
      // layer lacks this property
    }
  }
  for (const layer of map.getStyle().layers ?? []) {
    const id = layer.id
    if (layer.type === 'background') set(id, 'background-color', '#f8f8f8')
    else if (layer.type === 'fill' && /water/.test(id)) set(id, 'fill-color', '#dfe6e8')
    else if (layer.type === 'fill' && /park|landcover|wood|grass/.test(id)) set(id, 'fill-color', '#e9efe9')
    else if (layer.type === 'fill' && /building/.test(id)) set(id, 'fill-color', '#ececec')
    else if (layer.type === 'line' && /casing/.test(id)) set(id, 'line-color', '#e2e2e2')
    else if (layer.type === 'line' && /road|highway|street|path|bridge|tunnel/.test(id)) set(id, 'line-color', '#ffffff')
    else if (layer.type === 'symbol') {
      set(id, 'text-color', '#4a4a4a')
      set(id, 'text-halo-color', 'rgba(255,255,255,0.8)')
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
