import { Map as MlMap, NavigationControl } from 'maplibre-gl'
import type { ErrorEvent, ExpressionSpecification, GeoJSONSource, MapLayerMouseEvent, MapMouseEvent } from 'maplibre-gl'
import 'maplibre-gl/dist/maplibre-gl.css'
import { BASEMAP_URL, labelsBeforeId, reducedMotion, tintBasemap, usePrefersDark } from '../lib/basemap'
import { useEffect, useRef, useState } from 'react'
import type { StationCollection } from '../api/types'
import { STOCK_EMPTY, STOCK_FULL, circleColorExpression, circleRadiusExpression } from '../lib/colors'
import { COLUMN_MAX_M, COLUMN_MIN_M, HEIGHT_CAP, easeInOut, riseExpression, toColumns } from '../lib/columns'
import type { ColumnCollection } from '../lib/columns'
import { GRID_BEARING, blockScale, toBlocks } from '../lib/blocks'
import type { BlockCollection } from '../lib/blocks'
import { setSkyline } from '../lib/skyline'
import { readCameraParam } from '../lib/urlState'
import { flowCaption } from '../lib/arcs'
import { api } from '../api/client'
import { FLOW_LAYER, FlowLayer } from './flowLayer'
import { STATION_ORBIT_DEG_PER_S, stationCamera } from '../lib/camera'
import { fmt } from '../lib/context'
import { PLAY_STEP_MS, useMapApp } from '../state/MapAppContext'

const POINTS = 'stations'          // station points (2D dots, ground glow, selection ring)
const COLUMNS = 'stations-3d'      // station hexagons (3D columns)
const DOTS_LAYER = 'stations-circle'
const GLOW_LAYER = 'stations-shadow' // contact shadow pooled under each column
const COLUMN_LAYER = 'stations-columns'
const BLOCKS = 'blocks-3d'         // street-grid blocks: the skyline at city zoom
const BLOCK_LAYER = 'blocks-columns'
// city zoom shows the block skyline, street zoom the stations; they cross-fade between
const SKYLINE_FULL = 12.5
const STATIONS_FULL = 13.0
const BLOCK_TALL = 2.4 // seen from city zoom a block needs real height to read as a skyline, not a carpet
const SELECTED_LAYER = 'stations-selected'
const STOCK_LAYER = 'stations-stock'  // live: a ring at the foot of stations with no bikes or no docks
const BUILDINGS_LAYER = 'buildings-3d'
const EMPTY_POINTS: StationCollection = { type: 'FeatureCollection', features: [] }
const EMPTY_COLUMNS: ColumnCollection = { type: 'FeatureCollection', features: [] }
const EMPTY_BLOCKS: BlockCollection = { type: 'FeatureCollection', features: [] }

// Toronto's street grid runs about 17° west of true north: turning the camera by that much
// lines Yonge and Bay up with the screen, the way locals picture the city.
const START_VIEW = { center: [-79.392, 43.668] as [number, number], zoom: 11, pitch: 0, bearing: 0 }
function view3d(narrow: boolean) {
  return { center: [-79.387, 43.651] as [number, number], zoom: narrow ? 12.4 : 13.25, pitch: narrow ? 52 : 60, bearing: GRID_BEARING }
}

type ViewMode = '3d' | '2d'

// The city's own colours in each appearance (it follows the device, as /ops does).
const SCENE = {
  light: { sky: '#e9eef0', ground: '#f8f8f8', sun: '#ffffff', sunIntensity: 0.5, ink: '#0a0a0a',
    buildings: ['#ededed', '#f4f4f4', '#fbfbfb'], dotRing: 'rgba(255,255,255,0.9)' },
  dark: { sky: '#0e1315', ground: '#141414', sun: '#d6dcff', sunIntensity: 0.35, ink: '#f2f2f2',
    buildings: ['#1d1d1d', '#222222', '#272727'], dotRing: 'rgba(20,20,20,0.9)' },
}
const sceneOf = (dark: boolean) => (dark ? SCENE.dark : SCENE.light)

function buildingColor(dark: boolean): ExpressionSpecification {
  const [low, mid, high] = sceneOf(dark).buildings
  return ['interpolate', ['linear'], ['coalesce', ['get', 'render_height'], 8], 0, low, 80, mid, 250, high] as ExpressionSpecification
}

// Daylight haze (or night): the horizon fades into the ground colour so distant blocks soften.
function setAtmosphere(map: MlMap, dark: boolean) {
  const c = sceneOf(dark)
  try {
    map.setSky({
      'sky-color': c.sky,
      'horizon-color': c.ground,
      'fog-color': c.ground,
      'sky-horizon-blend': 0.6,
      'horizon-fog-blend': 0.8,
      'fog-ground-blend': 0.4,
      'atmosphere-blend': 0,
    })
    map.setLight({ anchor: 'map', position: [1.3, 210, 40], color: c.sun, intensity: c.sunIntensity })
  } catch {
    // renderers without sky support: flat but fine
  }
}

function dotRadius(scaleMax: number): ExpressionSpecification {
  return ['*', circleRadiusExpression(scaleMax), ['case', ['boolean', ['feature-state', 'hover'], false], 1.35, 1]]
}

function columnColor(scaleMax: number, dark: boolean): ExpressionSpecification {
  return [
    'case',
    ['boolean', ['feature-state', 'selected'], false], sceneOf(dark).ink,
    ['boolean', ['feature-state', 'hover'], false], '#4fd389',
    circleColorExpression(scaleMax, dark),
  ] as ExpressionSpecification
}

/** Height = last hour's value morphing toward this hour's (t), on the capped square-root scale of
 *  heightFor(), all multiplied by the intro rise (`rise` = intro progress, 0..1; see riseExpression). */
function columnHeight(scaleMax: number, t: number, rise: number): ExpressionSpecification {
  const value = ['+', ['get', 'prev_pred'], ['*', ['-', ['get', 'gbm_pred'], ['get', 'prev_pred']], t]] as ExpressionSpecification
  return [
    '*', riseExpression(rise),
    ['max', COLUMN_MIN_M,
      ['*', COLUMN_MAX_M, ['min', HEIGHT_CAP, ['sqrt', ['/', ['max', 0, value], Math.max(scaleMax, 0.1)]]]]],
  ] as ExpressionSpecification
}

// Tower opacity: full normally; dimmed to a backdrop while the ride flows are on (one bold thing at a time).
function blockOpacity(dim: boolean): ExpressionSpecification {
  return ['interpolate', ['linear'], ['zoom'], SKYLINE_FULL, dim ? 0.32 : 0.94, STATIONS_FULL, 0] as ExpressionSpecification
}
function columnOpacity(dim: boolean): ExpressionSpecification {
  return ['interpolate', ['linear'], ['zoom'], SKYLINE_FULL, 0, STATIONS_FULL, dim ? 0.32 : 0.94] as ExpressionSpecification
}

function blockColor(blockMax: number, dark: boolean): ExpressionSpecification {
  return ['case', ['boolean', ['feature-state', 'hover'], false], '#4fd389', circleColorExpression(blockMax, dark)] as ExpressionSpecification
}

/** Full height at city zoom, sinking into the stations as you zoom in (the zoom curve must be outermost). */
function blockHeight(blockMax: number, t: number, rise: number): ExpressionSpecification {
  const h = columnHeight(blockMax, t, rise)
  return ['interpolate', ['linear'], ['zoom'], SKYLINE_FULL, ['*', BLOCK_TALL, h], STATIONS_FULL, ['*', 0.05, h]] as ExpressionSpecification
}

function addLayerSafe(map: MlMap, layer: Parameters<MlMap['addLayer']>[0], beforeId?: string) {
  if (map.getLayer(layer.id)) return
  try {
    map.addLayer(layer, beforeId)
  } catch {
    map.addLayer(layer)
  }
}

function ensureLayers(map: MlMap, scaleMax: number, points: StationCollection | null, columns: ColumnCollection | null, mode: ViewMode, dark: boolean,
  blocks: BlockCollection | null, blockMax: number) {
  tintBasemap(map, dark)
  setAtmosphere(map, dark)
  if (!map.getSource(POINTS)) map.addSource(POINTS, { type: 'geojson', data: points ?? EMPTY_POINTS, promoteId: 'station_id' })
  if (!map.getSource(COLUMNS)) map.addSource(COLUMNS, { type: 'geojson', data: columns ?? EMPTY_COLUMNS })
  if (!map.getSource(BLOCKS)) map.addSource(BLOCKS, { type: 'geojson', data: blocks ?? EMPTY_BLOCKS })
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
        'fill-extrusion-color': buildingColor(dark),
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

  // the skyline: blocks on the street grid, only at city zoom (maxzoom keeps them out of hit tests after)
  addLayerSafe(map, {
    id: BLOCK_LAYER,
    type: 'fill-extrusion',
    source: BLOCKS,
    maxzoom: STATIONS_FULL,
    layout: { visibility: show3d },
    paint: {
      'fill-extrusion-color': blockColor(blockMax, dark),
      'fill-extrusion-height': blockHeight(blockMax, 1, 0),
      'fill-extrusion-base': 0,
      'fill-extrusion-opacity': blockOpacity(false),
      'fill-extrusion-vertical-gradient': true,
    },
  }, before)

  addLayerSafe(map, {
    id: COLUMN_LAYER,
    type: 'fill-extrusion',
    source: COLUMNS,
    minzoom: SKYLINE_FULL,
    layout: { visibility: show3d },
    paint: {
      'fill-extrusion-color': columnColor(scaleMax, dark),
      'fill-extrusion-height': columnHeight(scaleMax, 1, 0),
      'fill-extrusion-base': 0,
      'fill-extrusion-opacity': columnOpacity(false),
      'fill-extrusion-vertical-gradient': true,
    },
  }, before)

  addLayerSafe(map, {
    id: DOTS_LAYER,
    type: 'circle',
    source: POINTS,
    layout: { visibility: show2d },
    paint: {
      'circle-color': circleColorExpression(scaleMax, dark),
      'circle-radius': dotRadius(scaleMax),
      'circle-opacity': 0.92,
      'circle-stroke-color': sceneOf(dark).dotRing,
      'circle-stroke-width': ['interpolate', ['linear'], ['zoom'], 10, 0.4, 14, 1] as ExpressionSpecification,
    },
  }, before)

  // Live stock: rings on the ground under the columns. Replay features have no counts, so nothing draws.
  addLayerSafe(map, {
    id: STOCK_LAYER,
    type: 'circle',
    source: POINTS,
    minzoom: STATIONS_FULL, // single stations' stock: noise at city zoom, where the blocks speak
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
      'circle-stroke-color': sceneOf(dark).ink,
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
  const blocksRef = useRef<BlockCollection | null>(null)
  const flowLayerRef = useRef<FlowLayer | null>(null)
  const flownToRef = useRef<number | null>(null) // fly once per pick, not again on every hour change
  const [orbitingId, setOrbitingId] = useState<number | null>(null) // the station the camera drifts round
  // ?flows=1 in a shared link opens with the ride flows on
  const [flowsOn, setFlowsOn] = useState(() => new URLSearchParams(window.location.search).get('flows') === '1')
  const [flowInfo, setFlowInfo] = useState<{ count: number; shown: number; total: number } | null>(null)
  const blockMaxRef = useRef(1)
  const lastPredsRef = useRef<Map<number, number>>(new Map())
  const modeRef = useRef<ViewMode>('3d')
  const prevModeRef = useRef<ViewMode>('3d')
  const riseRef = useRef(0)
  const riseStartRef = useRef(0)
  const morphRef = useRef(0)
  const introDoneRef = useRef(false)
  const [ready, setReady] = useState(false)
  const dark = usePrefersDark()
  const darkRef = useRef(dark)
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
        ensureLayers(map, scaleRef.current, pointsRef.current, columnsRef.current, modeRef.current, darkRef.current,
          blocksRef.current, blockMaxRef.current)
        // ride flows: one custom 3D layer on top, re-added if a style swap removed it
        if (!flowLayerRef.current) flowLayerRef.current = new FlowLayer()
        if (!map.getLayer(FLOW_LAYER)) map.addLayer(flowLayerRef.current)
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
    let hoverBlock: number | null = null
    const setBlockHover = (id: number | null) => {
      if (hoverBlock === id || !map.getSource(BLOCKS)) return
      if (hoverBlock !== null) map.setFeatureState({ source: BLOCKS, id: hoverBlock }, { hover: false })
      if (id !== null) map.setFeatureState({ source: BLOCKS, id }, { hover: true })
      hoverBlock = id
    }
    map.on('mousemove', BLOCK_LAYER, (event: MapLayerMouseEvent) => {
      const p = event.features?.[0]?.properties
      if (!p) return
      map.getCanvas().style.cursor = 'pointer'
      setBlockHover(Number(p.block_id))
      const n = Number(p.stations)
      setHoverInfo({ x: event.point.x, y: event.point.y, id: -1,
        name: n === 1 ? String(p.name) : `${n} stations around ${String(p.name)}`, pred: Number(p.gbm_pred) })
    })
    map.on('mouseleave', BLOCK_LAYER, () => {
      map.getCanvas().style.cursor = ''
      setBlockHover(null)
      setHoverInfo(null)
    })
    // a block flies you in to its stations
    map.on('click', BLOCK_LAYER, (event: MapLayerMouseEvent) => {
      const p = event.features?.[0]?.properties
      if (!p) return
      map.flyTo({ center: [Number(p.lon), Number(p.lat)], zoom: 14.2, duration: reducedMotion() ? 0 : 1400, essential: true })
    })
    const reportZoom = () => setSkyline({ on: map.getZoom() < (SKYLINE_FULL + STATIONS_FULL) / 2 && modeRef.current === '3d', scale: blockMaxRef.current })
    map.on('zoomend', reportZoom)
    map.on('click', (event: MapMouseEvent) => {
      if (map.getLayer(BLOCK_LAYER) && map.getZoom() < STATIONS_FULL
        && map.queryRenderedFeatures(event.point, { layers: [BLOCK_LAYER] }).length) return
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
    const blocks = toBlocks(features, lastPredsRef.current)
    blocksRef.current = blocks
    blockMaxRef.current = blockScale(blocks)
    lastPredsRef.current = new Map(features.features.map((f) => [f.properties.station_id, f.properties.gbm_pred ?? 0]))
    const map = mapRef.current
    if (!ready || !map || !map.getSource(POINTS)) return
    ;(map.getSource(POINTS) as GeoJSONSource).setData(features)
    ;(map.getSource(COLUMNS) as GeoJSONSource).setData(columns)
    ;(map.getSource(BLOCKS) as GeoJSONSource).setData(blocks)
    const blockMax = blockMaxRef.current
    map.setPaintProperty(BLOCK_LAYER, 'fill-extrusion-color', blockColor(blockMax, darkRef.current))
    setSkyline({ on: map.getZoom() < (SKYLINE_FULL + STATIONS_FULL) / 2 && modeRef.current === '3d', scale: blockMax })
    if (selectedIdRef.current !== null) map.setFeatureState({ source: COLUMNS, id: selectedIdRef.current }, { selected: true })

    const scale = scaleRef.current
    const calm = reducedMotion()
    const start = performance.now()
    const introFirst = !introDoneRef.current
    introDoneRef.current = true
    if (introFirst) riseStartRef.current = start
    const morphMs = calm ? 0 : playingRef.current ? Math.round(PLAY_STEP_MS * 0.7) : 650
    const riseMs = calm ? 0 : 3200
    cancelAnimationFrame(morphRef.current)

    if (introFirst) {
      // a shared link's camera wins over the fly-in (and is where it lands under reduced motion too)
      const cam = readCameraParam()
      if (cam) map.jumpTo(cam)
      else if (!calm) map.easeTo({ ...view3d(window.innerWidth < 640), duration: 2600, easing: easeInOut })
      setSkyline({ on: map.getZoom() < (SKYLINE_FULL + STATIONS_FULL) / 2 && modeRef.current === '3d', scale: blockMaxRef.current })
    }
    const frame = (now: number) => {
      if (!map.getLayer(COLUMN_LAYER)) return
      const elapsed = now - start
      const t = morphMs ? easeInOut(elapsed / morphMs) : 1
      if (riseRef.current < 1) riseRef.current = riseMs ? Math.min(1, Math.max(0, (now - riseStartRef.current - 400) / riseMs)) : 1
      map.setPaintProperty(COLUMN_LAYER, 'fill-extrusion-height', columnHeight(scale, introFirst ? 1 : t, riseRef.current))
      if (map.getLayer(BLOCK_LAYER)) map.setPaintProperty(BLOCK_LAYER, 'fill-extrusion-height', blockHeight(blockMax, introFirst ? 1 : t, riseRef.current))
      if (t < 1 || riseRef.current < 1) morphRef.current = requestAnimationFrame(frame)
    }
    morphRef.current = requestAnimationFrame(frame)
    return () => cancelAnimationFrame(morphRef.current)
  }, [ready, features])

  useEffect(() => {
    const map = mapRef.current
    if (!ready || !map || !map.getLayer(COLUMN_LAYER)) return
    const s = meta.scaleMax
    map.setPaintProperty(DOTS_LAYER, 'circle-color', circleColorExpression(s, darkRef.current))
    map.setPaintProperty(DOTS_LAYER, 'circle-radius', dotRadius(s))
    map.setPaintProperty(COLUMN_LAYER, 'fill-extrusion-color', columnColor(s, darkRef.current))
    map.setPaintProperty(COLUMN_LAYER, 'fill-extrusion-height', columnHeight(s, 1, riseRef.current))
    map.setPaintProperty(SELECTED_LAYER, 'circle-radius', ['+', circleRadiusExpression(s), 7])
  }, [ready, meta.scaleMax])

  // Light or dark, following the device: the basemap, sky, buildings, columns and marks together.
  useEffect(() => {
    darkRef.current = dark
    const map = mapRef.current
    if (!ready || !map || !map.getLayer(COLUMN_LAYER)) return
    const c = sceneOf(dark)
    tintBasemap(map, dark)
    setAtmosphere(map, dark)
    if (map.getLayer(BUILDINGS_LAYER)) map.setPaintProperty(BUILDINGS_LAYER, 'fill-extrusion-color', buildingColor(dark))
    map.setPaintProperty(COLUMN_LAYER, 'fill-extrusion-color', columnColor(scaleRef.current, dark))
    if (map.getLayer(BLOCK_LAYER)) map.setPaintProperty(BLOCK_LAYER, 'fill-extrusion-color', blockColor(blockMaxRef.current, dark))
    map.setPaintProperty(DOTS_LAYER, 'circle-color', circleColorExpression(scaleRef.current, dark))
    map.setPaintProperty(DOTS_LAYER, 'circle-stroke-color', c.dotRing)
    map.setPaintProperty(SELECTED_LAYER, 'circle-stroke-color', c.ink)
  }, [ready, dark])

  // Ride flows (replay only: the live feed says a bike left, not where it went). They follow the
  // hour on screen, so "Play the day" shows the morning pour into downtown and the evening flow out.
  const flowHour = meta.isLive ? null : meta.hour
  useEffect(() => {
    const layer = flowLayerRef.current
    if (!ready || !layer) return
    const dim = flowsOn && mode === '3d' && !!flowHour
    const map = mapRef.current
    if (map?.getLayer(BLOCK_LAYER)) map.setPaintProperty(BLOCK_LAYER, 'fill-extrusion-opacity', blockOpacity(dim))
    if (map?.getLayer(COLUMN_LAYER)) map.setPaintProperty(COLUMN_LAYER, 'fill-extrusion-opacity', columnOpacity(dim))
    if (!dim || !flowHour) {
      layer.setFlows([]) // the caption is hidden by the same conditions, so its last text can stay
      return
    }
    const controller = new AbortController()
    api.flows(flowHour, controller.signal).then(
      (d) => {
        layer.setFlows(d.flows)
        setFlowInfo({ count: d.flows.length, shown: d.shown_trips, total: d.hour_trips })
      },
      () => undefined, // aborted, or the replay data has no flows: the toggle simply shows nothing
    )
    return () => controller.abort()
  }, [ready, flowsOn, mode, flowHour])

  useEffect(() => {
    const layer = flowLayerRef.current
    if (!ready || !layer) return
    layer.setColor(dark ? '#f4efe4' : '#141414') // movement in a neutral light, apart from the green of demand
    layer.setMotion(!reducedMotion())
  }, [ready, dark])

  // Time-lapse orbit: while the day plays in 3D, the camera turns slowly round downtown
  // (about 3 degrees a second), the one continuous motion on the page; it pauses with the play button.
  useEffect(() => {
    const map = mapRef.current
    if (!ready || !map || !state.playing || mode !== '3d' || orbitHeld || state.selection || reducedMotion()) return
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
  }, [ready, state.playing, mode, orbitHeld, state.selection])

  // After landing on a station: drift slowly round it, like a drone, until the person touches the map.
  useEffect(() => {
    const map = mapRef.current
    if (!ready || !map || orbitingId === null || mode !== '3d' || reducedMotion()) return
    let frame = 0
    let last = performance.now()
    const turn = (now: number) => {
      const dt = Math.min(64, now - last)
      last = now
      if (selectedIdRef.current !== orbitingId) return // picked another station or closed it
      if (!map.isMoving()) map.setBearing(map.getBearing() + (dt / 1000) * STATION_ORBIT_DEG_PER_S)
      frame = requestAnimationFrame(turn)
    }
    const stop = () => setOrbitingId(null)
    for (const ev of ['mousedown', 'touchstart', 'wheel', 'dragstart'] as const) map.on(ev, stop)
    frame = requestAnimationFrame(turn)
    return () => {
      cancelAnimationFrame(frame)
      for (const ev of ['mousedown', 'touchstart', 'wheel', 'dragstart'] as const) map.off(ev, stop)
    }
  }, [ready, orbitingId, mode])

  // 3D columns + buildings, or flat dots seen from above.
  useEffect(() => {
    modeRef.current = mode
    const map = mapRef.current
    if (!ready || !map || !map.getLayer(COLUMN_LAYER)) return
    const show = (id: string, on: boolean) => map.getLayer(id) && map.setLayoutProperty(id, 'visibility', on ? 'visible' : 'none')
    show(COLUMN_LAYER, mode === '3d')
    show(BLOCK_LAYER, mode === '3d')
    setSkyline({ on: mode === '3d' && map.getZoom() < (SKYLINE_FULL + STATIONS_FULL) / 2, scale: blockMaxRef.current })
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
    if (id === null) {
      flownToRef.current = null
      return
    }
    // Fly to a station picked on the map, in the list or in a shared link (?station=), once per pick;
    // on first load the flight takes over from the intro's fly-in.
    if (flownToRef.current === id || !features) return
    const feature = features.features.find((f) => f.properties.station_id === id)
    if (!feature) return
    flownToRef.current = id
    const cam = stationCamera(feature.geometry.coordinates, map.getBearing(), map.getZoom(), mode, {
      narrow: window.innerWidth < 640,
      contextCollapsed: document.documentElement.dataset.contextCollapsed === '1',
      sideCollapsed: document.documentElement.dataset.sideCollapsed === '1',
      height: window.innerHeight,
    })
    if (reducedMotion()) {
      map.jumpTo(cam)
      return
    }
    // a swoop: out a little, round, and down to street level, turning to look along the street grid
    map.flyTo({ ...cam, duration: 2000, curve: 1.3, essential: true })
    map.once('moveend', () => {
      if (selectedIdRef.current === id) setOrbitingId(id)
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
        {flowHour && mode === '3d' && (
          <button type="button" className="view-toggle__flows" aria-pressed={flowsOn} onClick={() => setFlowsOn((on) => !on)}>
            Ride flows
          </button>
        )}
      </div>
      {flowsOn && flowInfo && flowHour && mode === '3d' && (
        <p className="flow-note panel" role="status">{flowCaption(flowInfo)}</p>
      )}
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
