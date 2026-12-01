import { Map as MlMap, NavigationControl, setWorkerUrl } from 'maplibre-gl'
import type { ErrorEvent, ExpressionSpecification, GeoJSONSource, MapLayerMouseEvent, MapMouseEvent } from 'maplibre-gl'
import maplibreWorkerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?url'
import 'maplibre-gl/dist/maplibre-gl.css'
import { useEffect, useRef, useState } from 'react'
import type { StationCollection } from '../api/types'
import { STOCK_EMPTY, STOCK_FULL, circleColorExpression, circleRadiusExpression } from '../lib/colors'
import { COLUMN_MAX_M, COLUMN_MIN_M, HEIGHT_CAP, easeInOut, toColumns } from '../lib/columns'
import type { ColumnCollection } from '../lib/columns'
import { fmt } from '../lib/context'
import { PLAY_STEP_MS, useMapApp } from '../state/MapAppContext'

// Explicit worker URL: nginx must serve .mjs as application/javascript (see nginx.conf).
setWorkerUrl(maplibreWorkerUrl)

const BASEMAP_URL = 'https://tiles.openfreemap.org/styles/positron'
const POINTS = 'stations'          // station points (2D dots, ground glow, selection ring)
const COLUMNS = 'stations-3d'      // station hexagons (3D columns)
const DOTS_LAYER = 'stations-circle'
const GLOW_LAYER = 'stations-shadow' // contact shadow pooled under each column
const COLUMN_LAYER = 'stations-columns'
const SELECTED_LAYER = 'stations-selected'
const STOCK_LAYER = 'stations-stock'  // live: a ring at the foot of stations with no bikes or no docks
const BUILDINGS_LAYER = 'buildings-3d'
const EMPTY_POINTS: StationCollection = { type: 'FeatureCollection', features: [] }
const EMPTY_COLUMNS: ColumnCollection = { type: 'FeatureCollection', features: [] }

// Toronto's street grid runs about 17° west of true north: turning the camera by that much
// lines Yonge and Bay up with the screen, the way locals picture the city.
const GRID_BEARING = -17
const START_VIEW = { center: [-79.392, 43.668] as [number, number], zoom: 11, pitch: 0, bearing: 0 }
function view3d(narrow: boolean) {
  return { center: [-79.387, 43.651] as [number, number], zoom: narrow ? 12.4 : 13.25, pitch: narrow ? 52 : 60, bearing: GRID_BEARING }
}

type ViewMode = '3d' | '2d'

function reducedMotion(): boolean {
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

// Retint the light basemap to the dealt ground (#f8f8f8): a pale model city where only the data
// carries colour. Labels follow the cartography rule for a light vector map: dark text, a light
// semi-transparent halo. Unknown layer names are skipped.
function tintBasemap(map: MlMap) {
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

// Daylight haze: pale sky, the horizon fading into the ground colour so distant blocks soften.
function setAtmosphere(map: MlMap) {
  try {
    map.setSky({
      'sky-color': '#e9eef0',
      'horizon-color': '#f8f8f8',
      'fog-color': '#f8f8f8',
      'sky-horizon-blend': 0.6,
      'horizon-fog-blend': 0.8,
      'fog-ground-blend': 0.4,
      'atmosphere-blend': 0,
    })
    map.setLight({ anchor: 'map', position: [1.3, 210, 40], color: '#ffffff', intensity: 0.5 })
  } catch {
    // renderers without sky support: flat but fine
  }
}

// Stations sit above every land, road and building shape but under the labels that follow them.
function labelsBeforeId(map: MlMap): string | undefined {
  const layers = map.getStyle().layers ?? []
  let lastShape = -1
  layers.forEach((layer, i) => {
    if (layer.type === 'fill' || layer.type === 'line' || layer.type === 'fill-extrusion') lastShape = i
  })
  return layers.find((layer, i) => i > lastShape && layer.type === 'symbol')?.id
}

function dotRadius(scaleMax: number): ExpressionSpecification {
  return ['*', circleRadiusExpression(scaleMax), ['case', ['boolean', ['feature-state', 'hover'], false], 1.35, 1]]
}

function columnColor(scaleMax: number): ExpressionSpecification {
  return [
    'case',
    ['boolean', ['feature-state', 'selected'], false], '#0a0a0a',
    ['boolean', ['feature-state', 'hover'], false], '#4fd389',
    circleColorExpression(scaleMax),
  ] as ExpressionSpecification
}

/** Height = last hour's value morphing toward this hour's (t), on the capped square-root scale of
 *  heightFor(), all multiplied by the intro rise. */
function columnHeight(scaleMax: number, t: number, rise: number): ExpressionSpecification {
  const value = ['+', ['get', 'prev_pred'], ['*', ['-', ['get', 'gbm_pred'], ['get', 'prev_pred']], t]] as ExpressionSpecification
  return [
    '*', rise,
    ['max', COLUMN_MIN_M,
      ['*', COLUMN_MAX_M, ['min', HEIGHT_CAP, ['sqrt', ['/', ['max', 0, value], Math.max(scaleMax, 0.1)]]]]],
  ] as ExpressionSpecification
}

function addLayerSafe(map: MlMap, layer: Parameters<MlMap['addLayer']>[0], beforeId?: string) {
  if (map.getLayer(layer.id)) return
  try {
    map.addLayer(layer, beforeId)
  } catch {
    map.addLayer(layer)
  }
}

function ensureLayers(map: MlMap, scaleMax: number, points: StationCollection | null, columns: ColumnCollection | null, mode: ViewMode) {
  tintBasemap(map)
  setAtmosphere(map)
  if (!map.getSource(POINTS)) map.addSource(POINTS, { type: 'geojson', data: points ?? EMPTY_POINTS, promoteId: 'station_id' })
  if (!map.getSource(COLUMNS)) map.addSource(COLUMNS, { type: 'geojson', data: columns ?? EMPTY_COLUMNS })
  const before = labelsBeforeId(map)
  const show3d = mode === '3d' ? 'visible' : 'none'
  const show2d = mode === '2d' ? 'visible' : 'none'

  if (map.getSource('openmaptiles')) {
    addLayerSafe(map, {
      id: BUILDINGS_LAYER,
      type: 'fill-extrusion',
      source: 'openmaptiles',
      'source-layer': 'building',
      minzoom: 12,
      layout: { visibility: show3d },
      paint: {
        'fill-extrusion-color': ['interpolate', ['linear'], ['coalesce', ['get', 'render_height'], 8], 0, '#ededed', 80, '#f4f4f4', 250, '#fbfbfb'] as ExpressionSpecification,
        'fill-extrusion-height': ['coalesce', ['get', 'render_height'], 8] as ExpressionSpecification,
        'fill-extrusion-base': ['coalesce', ['get', 'render_min_height'], 0] as ExpressionSpecification,
        'fill-extrusion-opacity': ['interpolate', ['linear'], ['zoom'], 12, 0, 13, 0.85] as ExpressionSpecification,
        'fill-extrusion-vertical-gradient': true,
      },
    }, before)
  }

  addLayerSafe(map, {
    id: GLOW_LAYER,
    type: 'circle',
    source: POINTS,
    layout: { visibility: show3d },
    paint: {
      'circle-color': '#0a0a0a',
      'circle-radius': ['interpolate', ['linear'], ['coalesce', ['get', 'gbm_pred'], 0], 0, 4, scaleMax, 16] as ExpressionSpecification,
      'circle-blur': 1,
      'circle-opacity': ['interpolate', ['linear'], ['zoom'], 11, 0.06, 13, 0.14, 15, 0.2] as ExpressionSpecification,
      'circle-pitch-alignment': 'map',
    },
  }, before)

  addLayerSafe(map, {
    id: COLUMN_LAYER,
    type: 'fill-extrusion',
    source: COLUMNS,
    layout: { visibility: show3d },
    paint: {
      'fill-extrusion-color': columnColor(scaleMax),
      'fill-extrusion-height': columnHeight(scaleMax, 1, 0),
      'fill-extrusion-base': 0,
      'fill-extrusion-opacity': 0.94,
      'fill-extrusion-vertical-gradient': true,
    },
  }, before)

  addLayerSafe(map, {
    id: DOTS_LAYER,
    type: 'circle',
    source: POINTS,
    layout: { visibility: show2d },
    paint: {
      'circle-color': circleColorExpression(scaleMax),
      'circle-radius': dotRadius(scaleMax),
      'circle-opacity': 0.92,
      'circle-stroke-color': 'rgba(255,255,255,0.9)',
      'circle-stroke-width': ['interpolate', ['linear'], ['zoom'], 10, 0.4, 14, 1] as ExpressionSpecification,
    },
  }, before)

  // Live stock: rings on the ground under the columns. Replay features have no counts, so nothing draws.
  addLayerSafe(map, {
    id: STOCK_LAYER,
    type: 'circle',
    source: POINTS,
    filter: ['all', ['==', ['get', 'renting'], true],
      ['any', ['==', ['get', 'bikes'], 0], ['==', ['get', 'docks'], 0]]] as ExpressionSpecification,
    paint: {
      'circle-color': 'rgba(0,0,0,0)',
      'circle-radius': ['interpolate', ['linear'], ['zoom'], 11, 2.5, 13, 5, 16, 14] as ExpressionSpecification,
      'circle-stroke-color': ['case', ['==', ['get', 'bikes'], 0], STOCK_EMPTY, STOCK_FULL] as ExpressionSpecification,
      'circle-stroke-width': ['interpolate', ['linear'], ['zoom'], 11, 1.2, 14, 2.2] as ExpressionSpecification,
      'circle-stroke-opacity': 0.9,
      'circle-pitch-alignment': 'map',
    },
  }, before)

  addLayerSafe(map, {
    id: SELECTED_LAYER,
    type: 'circle',
    source: POINTS,
    filter: ['==', ['get', 'station_id'], -1],
    paint: {
      'circle-color': 'rgba(0,0,0,0)',
      'circle-radius': ['+', circleRadiusExpression(scaleMax), 7] as ExpressionSpecification,
      'circle-stroke-color': '#0a0a0a',
      'circle-stroke-width': 2.5,
      'circle-pitch-alignment': 'map',
    },
  })
}

interface Hover { x: number; y: number; id: number; name: string; pred: number | null }

export function MapView() {
  const { state, actions, meta } = useMapApp()
  const containerRef = useRef<HTMLDivElement>(null)
  const mapRef = useRef<MlMap | null>(null)
  const hoverIdRef = useRef<number | null>(null)
  const selectedIdRef = useRef<number | null>(null)
  const selectRef = useRef(actions.select)
  const scaleRef = useRef(meta.scaleMax)
  const pointsRef = useRef<StationCollection | null>(null)
  const columnsRef = useRef<ColumnCollection | null>(null)
  const lastPredsRef = useRef<Map<number, number>>(new Map())
  const modeRef = useRef<ViewMode>('3d')
  const prevModeRef = useRef<ViewMode>('3d')
  const riseRef = useRef(0)
  const riseStartRef = useRef(0)
  const morphRef = useRef(0)
  const introDoneRef = useRef(false)
  const [ready, setReady] = useState(false)
  const [mode, setMode] = useState<ViewMode>('3d')
  const [hover, setHoverInfo] = useState<Hover | null>(null)
  const playingRef = useRef(state.playing)
  const sessionRef = useRef(state.playSession)
  // the person took the camera during a time-lapse: no orbit for the rest of that run
  const [heldSession, setHeldSession] = useState(-1)
  const orbitHeld = heldSession === state.playSession

  useEffect(() => {
    selectRef.current = actions.select
    scaleRef.current = meta.scaleMax
    playingRef.current = state.playing
    sessionRef.current = state.playSession
  })

  useEffect(() => {
    const container = containerRef.current
    if (!container) return
    let cancelled = false
    let settled = false
    const calm = reducedMotion()
    const narrow = window.innerWidth < 640
    const map = new MlMap({
      container,
      style: BASEMAP_URL,
      ...(calm ? view3d(narrow) : START_VIEW),
      minZoom: 9,
      maxZoom: 17.5,
      maxPitch: 78,
      attributionControl: false, // the map credit is in the credits line (Credits.tsx)
      fadeDuration: calm ? 0 : 200,
    })
    mapRef.current = map
    Object.assign(window, { __map: map })

    const mount = () => {
      if (cancelled) return
      try {
        ensureLayers(map, scaleRef.current, pointsRef.current, columnsRef.current, modeRef.current)
        map.resize()
        if (!settled) {
          settled = true
          setReady(true)
        }
      } catch (error) {
        console.error('Failed to add station layers', error)
      }
    }
    // style.load can fire more than once; a style swap wipes custom layers, so always re-ensure.
    map.on('style.load', mount)
    map.on('load', mount)
    const poll = window.setInterval(() => {
      if (cancelled || !map.isStyleLoaded()) return
      mount()
      if (map.getLayer(COLUMN_LAYER)) window.clearInterval(poll)
    }, 150)
    window.setTimeout(() => window.clearInterval(poll), 20_000)

    map.addControl(new NavigationControl({ showCompass: false }), 'bottom-left')
    map.on('error', (event: ErrorEvent) => {
      if (import.meta.env.DEV) console.warn('map error', event.error)
    })

    const setHover = (id: number | null) => {
      const prev = hoverIdRef.current
      if (prev === id) return
      for (const source of [POINTS, COLUMNS]) {
        if (!map.getSource(source)) continue
        if (prev !== null) map.setFeatureState({ source, id: prev }, { hover: false })
        if (id !== null) map.setFeatureState({ source, id }, { hover: true })
      }
      hoverIdRef.current = id
    }
    const onMove = (event: MapLayerMouseEvent) => {
      const f = event.features?.[0]
      const id = f?.properties?.station_id
      map.getCanvas().style.cursor = 'pointer'
      setHover(typeof id === 'number' ? id : null)
      if (f && typeof id === 'number') {
        const pred = Number(f.properties?.gbm_pred)
        setHoverInfo({ x: event.point.x, y: event.point.y, id, name: String(f.properties?.name ?? ''), pred: Number.isFinite(pred) ? pred : null })
      }
    }
    const onLeave = () => {
      map.getCanvas().style.cursor = ''
      setHover(null)
      setHoverInfo(null)
    }
    for (const layer of [COLUMN_LAYER, DOTS_LAYER]) {
      map.on('mousemove', layer, onMove)
      map.on('mouseleave', layer, onLeave)
    }
    map.on('click', (event: MapMouseEvent) => {
      const layers = [COLUMN_LAYER, DOTS_LAYER].filter((l) => map.getLayer(l) && map.getLayoutProperty(l, 'visibility') !== 'none')
      if (!layers.length) return
      const hit = map.queryRenderedFeatures(event.point, { layers })[0]
      const id = hit?.properties?.station_id
      selectRef.current(typeof id === 'number' ? id : null, 'map')
    })
    map.on('movestart', () => setHoverInfo(null))
    const hold = () => {
      if (playingRef.current) setHeldSession(sessionRef.current)
    }
    for (const ev of ['mousedown', 'touchstart', 'wheel'] as const) map.on(ev, hold)

    return () => {
      cancelled = true
      window.clearInterval(poll)
      map.remove()
      mapRef.current = null
      setReady(false)
    }
  }, [])

  // New hour: points update at once; columns morph from last hour's heights to this hour's.
  const features = meta.mapData?.features ?? null
  useEffect(() => {
    pointsRef.current = features
    if (!features) return
    const columns = toColumns(features, lastPredsRef.current)
    columnsRef.current = columns
    lastPredsRef.current = new Map(features.features.map((f) => [f.properties.station_id, f.properties.gbm_pred ?? 0]))
    const map = mapRef.current
    if (!ready || !map || !map.getSource(POINTS)) return
    ;(map.getSource(POINTS) as GeoJSONSource).setData(features)
    ;(map.getSource(COLUMNS) as GeoJSONSource).setData(columns)
    if (selectedIdRef.current !== null) map.setFeatureState({ source: COLUMNS, id: selectedIdRef.current }, { selected: true })

    const scale = scaleRef.current
    const calm = reducedMotion()
    const start = performance.now()
    const introFirst = !introDoneRef.current
    introDoneRef.current = true
    if (introFirst) riseStartRef.current = start
    const morphMs = calm ? 0 : playingRef.current ? Math.round(PLAY_STEP_MS * 0.7) : 650
    const riseMs = calm ? 0 : 2200
    cancelAnimationFrame(morphRef.current)

    if (introFirst && !calm) {
      map.easeTo({ ...view3d(window.innerWidth < 640), duration: 2600, easing: easeInOut })
    }
    const frame = (now: number) => {
      if (!map.getLayer(COLUMN_LAYER)) return
      const elapsed = now - start
      const t = morphMs ? easeInOut(elapsed / morphMs) : 1
      if (riseRef.current < 1) riseRef.current = riseMs ? easeInOut((now - riseStartRef.current - 400) / riseMs) : 1
      map.setPaintProperty(COLUMN_LAYER, 'fill-extrusion-height', columnHeight(scale, introFirst ? 1 : t, riseRef.current))
      if (t < 1 || riseRef.current < 1) morphRef.current = requestAnimationFrame(frame)
    }
    morphRef.current = requestAnimationFrame(frame)
    return () => cancelAnimationFrame(morphRef.current)
  }, [ready, features])

  useEffect(() => {
    const map = mapRef.current
    if (!ready || !map || !map.getLayer(COLUMN_LAYER)) return
    const s = meta.scaleMax
    map.setPaintProperty(DOTS_LAYER, 'circle-color', circleColorExpression(s))
    map.setPaintProperty(DOTS_LAYER, 'circle-radius', dotRadius(s))
    map.setPaintProperty(COLUMN_LAYER, 'fill-extrusion-color', columnColor(s))
    map.setPaintProperty(COLUMN_LAYER, 'fill-extrusion-height', columnHeight(s, 1, riseRef.current))
    map.setPaintProperty(SELECTED_LAYER, 'circle-radius', ['+', circleRadiusExpression(s), 7])
  }, [ready, meta.scaleMax])

  // Time-lapse orbit: while the day plays in 3D, the camera turns slowly round downtown
  // (about 3 degrees a second), the one continuous motion on the page; it pauses with the play button.
  useEffect(() => {
    const map = mapRef.current
    if (!ready || !map || !state.playing || mode !== '3d' || orbitHeld || reducedMotion()) return
    let frame = 0
    let last = performance.now()
    const turn = (now: number) => {
      const dt = Math.min(64, now - last)
      last = now
      if (!map.isMoving() || map.isRotating()) map.setBearing(map.getBearing() + dt * 0.003)
      frame = requestAnimationFrame(turn)
    }
    frame = requestAnimationFrame(turn)
    return () => cancelAnimationFrame(frame)
  }, [ready, state.playing, mode, orbitHeld])

  // 3D columns + buildings, or flat dots seen from above.
  useEffect(() => {
    modeRef.current = mode
    const map = mapRef.current
    if (!ready || !map || !map.getLayer(COLUMN_LAYER)) return
    const show = (id: string, on: boolean) => map.getLayer(id) && map.setLayoutProperty(id, 'visibility', on ? 'visible' : 'none')
    show(COLUMN_LAYER, mode === '3d')
    show(GLOW_LAYER, mode === '3d')
    show(BUILDINGS_LAYER, mode === '3d')
    show(DOTS_LAYER, mode === '2d')
    // Move the camera only when the person switches views, never on mount (the intro owns that).
    if (prevModeRef.current === mode) return
    prevModeRef.current = mode
    const duration = reducedMotion() ? 0 : 900
    if (mode === '2d') map.easeTo({ pitch: 0, bearing: 0, duration })
    else map.easeTo({ pitch: window.innerWidth < 640 ? 52 : 60, bearing: GRID_BEARING, duration })
  }, [ready, mode])

  const selection = state.selection
  useEffect(() => {
    const map = mapRef.current
    if (!ready || !map || !map.getLayer(SELECTED_LAYER)) return
    const id = selection?.stationId ?? null
    if (selectedIdRef.current !== null && map.getSource(COLUMNS)) {
      map.setFeatureState({ source: COLUMNS, id: selectedIdRef.current }, { selected: false })
    }
    selectedIdRef.current = id
    if (id !== null) map.setFeatureState({ source: COLUMNS, id }, { selected: true })
    map.setFilter(SELECTED_LAYER, ['==', ['get', 'station_id'], id ?? -1])
    if (selection?.origin !== 'list' || !features) return
    const feature = features.features.find((f) => f.properties.station_id === selection.stationId)
    if (!feature) return
    const sideCollapsed = document.documentElement.dataset.sideCollapsed === '1'
    const contextCollapsed = document.documentElement.dataset.contextCollapsed === '1'
    map.flyTo({
      center: feature.geometry.coordinates,
      zoom: Math.max(map.getZoom(), mode === '3d' ? 14.6 : 13.5),
      pitch: mode === '3d' ? 62 : 0,
      duration: reducedMotion() ? 0 : 1400,
      padding: window.innerWidth < 640
        ? { top: 0, bottom: window.innerHeight * 0.45, left: 0, right: 0 }
        : { top: 0, bottom: 0, left: contextCollapsed ? 48 : 380, right: sideCollapsed ? 48 : 400 },
    })
  }, [ready, selection, features, mode])

  const loading = state.map.status === 'loading'
  const hoverStock = hover ? (meta.mapData?.features.features.find((f) => f.properties.station_id === hover.id)?.properties ?? null) : null

  return (
    <>
      <div
        ref={containerRef}
        className="map"
        data-loading={loading || undefined}
        role="region"
        aria-label="Map of Toronto bike share stations. Each station is a column as tall as its expected departures in the next hour. Drag to pan, right-drag or two-finger drag to tilt and turn. The busiest stations are listed in the side panel."
      />
      <div className="view-toggle panel" role="group" aria-label="Map view">
        <button type="button" aria-pressed={mode === '3d'} onClick={() => setMode('3d')}>3D</button>
        <button type="button" aria-pressed={mode === '2d'} onClick={() => setMode('2d')}>2D</button>
      </div>
      {hover && (
        <div className="map-tip panel" data-flip={hover.x > window.innerWidth - 300 || undefined} style={{ left: hover.x, top: hover.y }} aria-hidden="true">
          <span className="map-tip__name">{hover.name}</span>
          <span className="map-tip__value num">{fmt(hover.pred)} <small>expected</small></span>
          {hoverStock && hoverStock.bikes != null && (
            <span className="map-tip__stock num" data-empty={hoverStock.bikes === 0 || undefined} data-full={hoverStock.docks === 0 || undefined}>
              {hoverStock.bikes} bike{hoverStock.bikes === 1 ? '' : 's'} · {hoverStock.docks ?? '—'} docks now
            </span>
          )}
        </div>
      )}
    </>
  )
}
