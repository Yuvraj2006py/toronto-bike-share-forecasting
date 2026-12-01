import { LngLatBounds, Map as MlMap } from 'maplibre-gl'
import type { ExpressionSpecification, GeoJSONSource, MapLayerMouseEvent, MapMouseEvent } from 'maplibre-gl'
import 'maplibre-gl/dist/maplibre-gl.css'
import type { Feature, FeatureCollection, Position } from 'geojson'
import { useEffect, useRef, useState } from 'react'
import { BASEMAP_URL, labelsBeforeId, reducedMotion, tintBasemap } from '../../lib/basemap'
import { CHANCE_COLORS } from '../../lib/colors'
import type { LatLon } from '../../lib/rider'
import { DETOUR, WALK_M_PER_MIN } from '../../lib/rider'
import { useRider } from '../../state/RiderContext'
import { useRiderPlan } from '../../state/useRiderPlan'

const DOWNTOWN = { center: [-79.385, 43.655] as [number, number], zoom: 13 }
const RING_MINUTES = [5, 10]
type FC = FeatureCollection

const EMPTY: FC = { type: 'FeatureCollection', features: [] }

/** A circle on the ground `radiusM` metres round `c`, as a polygon ring. */
function ring(c: LatLon, radiusM: number, n = 72): Position[] {
  const pts: Position[] = []
  const dLat = radiusM / 111_320
  const dLon = radiusM / (111_320 * Math.cos((c.lat * Math.PI) / 180))
  for (let i = 0; i <= n; i++) {
    const a = (i / n) * 2 * Math.PI
    pts.push([c.lon + dLon * Math.sin(a), c.lat + dLat * Math.cos(a)])
  }
  return pts
}

/** The walking distance in `minutes`, as the crow flies (streets add the detour). */
const walkRadiusM = (minutes: number) => (minutes * WALK_M_PER_MIN) / DETOUR

// Chance of a bike (or a dock) when you get there: the one colour scale on this map.
// Grey = closed or no forecast; the percentage is always printed in the list too.
const CHANCE_FILL: ExpressionSpecification = [
  'case',
  ['<', ['get', 'chance'], 0], CHANCE_COLORS.none,
  ['<', ['get', 'chance'], 0.3], CHANCE_COLORS.unlikely,
  ['<', ['get', 'chance'], 0.7], CHANCE_COLORS.risky,
  ['<', ['get', 'chance'], 0.9], CHANCE_COLORS.likely,
  CHANCE_COLORS.sure,
]

export function RiderMap() {
  const { mode, state, actions } = useRider()
  const plan = useRiderPlan()
  const containerRef = useRef<HTMLDivElement>(null)
  const mapRef = useRef<MlMap | null>(null)
  const [ready, setReady] = useState(false)
  const handlers = useRef({ mode, actions, hereSource: state.hereSource })
  handlers.current = { mode, actions, hereSource: state.hereSource }

  useEffect(() => {
    const container = containerRef.current
    if (!container) return
    const map = new MlMap({
      container,
      style: BASEMAP_URL,
      center: DOWNTOWN.center,
      zoom: DOWNTOWN.zoom,
      attributionControl: false,
      dragRotate: false,
      pitchWithRotate: false,
      maxPitch: 0,
    })
    map.touchZoomRotate.disableRotation()
    mapRef.current = map
    map.on('load', () => {
      tintBasemap(map)
      const before = labelsBeforeId(map)
      map.addSource('r-rings', { type: 'geojson', data: EMPTY })
      map.addSource('r-stations', { type: 'geojson', data: EMPTY, promoteId: 'id' })
      map.addSource('r-points', { type: 'geojson', data: EMPTY })
      map.addLayer({ id: 'r-ring-fill', type: 'fill', source: 'r-rings',
        filter: ['==', ['get', 'minutes'], 5],
        paint: { 'fill-color': '#1f6b3a', 'fill-opacity': 0.05 } }, before)
      map.addLayer({ id: 'r-ring-line', type: 'line', source: 'r-rings',
        paint: { 'line-color': '#0a0a0a', 'line-opacity': 0.35, 'line-width': 1.2, 'line-dasharray': [2, 2] } }, before)
      map.addLayer({ id: 'r-dots', type: 'circle', source: 'r-stations',
        paint: {
          'circle-color': CHANCE_FILL,
          'circle-radius': ['interpolate', ['linear'], ['zoom'], 11, 2.5, 13, 5, 15, 8, 17, 12] as ExpressionSpecification,
          'circle-stroke-color': '#ffffff',
          'circle-stroke-width': ['interpolate', ['linear'], ['zoom'], 11, 0.5, 15, 1.5] as ExpressionSpecification,
        } })
      map.addLayer({ id: 'r-focus', type: 'circle', source: 'r-stations',
        filter: ['any', ['==', ['get', 'focus'], true]],
        paint: {
          'circle-color': 'rgba(0,0,0,0)',
          'circle-radius': ['interpolate', ['linear'], ['zoom'], 11, 7, 15, 14, 17, 18] as ExpressionSpecification,
          'circle-stroke-color': '#0a0a0a',
          'circle-stroke-width': 2.5,
        } })
      map.addLayer({ id: 'r-ring-label', type: 'symbol', source: 'r-rings',
        layout: { 'symbol-placement': 'line', 'text-field': ['concat', ['to-string', ['get', 'minutes']], ' min walk'],
          'text-size': 11, 'text-font': ['Noto Sans Regular'], 'symbol-spacing': 400 },
        paint: { 'text-color': '#4a4a4a', 'text-halo-color': 'rgba(248,248,248,0.95)', 'text-halo-width': 2 } })
      map.addLayer({ id: 'r-here-halo', type: 'circle', source: 'r-points', filter: ['==', ['get', 'kind'], 'here'],
        paint: { 'circle-color': '#1f6b3a', 'circle-opacity': 0.16, 'circle-radius': 18 } })
      map.addLayer({ id: 'r-here', type: 'circle', source: 'r-points', filter: ['==', ['get', 'kind'], 'here'],
        paint: { 'circle-color': '#0a0a0a', 'circle-radius': 6.5, 'circle-stroke-color': '#ffffff', 'circle-stroke-width': 3 } })
      map.addLayer({ id: 'r-dest', type: 'circle', source: 'r-points', filter: ['==', ['get', 'kind'], 'dest'],
        paint: { 'circle-color': '#ffffff', 'circle-radius': 7, 'circle-stroke-color': '#0a0a0a', 'circle-stroke-width': 3.5 } })
      setReady(true)
    })
    const onStation = (e: MapLayerMouseEvent) => {
      const id = e.features?.[0]?.properties?.id
      if (typeof id === 'number') handlers.current.actions.select(id)
    }
    const onMap = (e: MapMouseEvent) => {
      if (map.queryRenderedFeatures(e.point, { layers: ['r-dots'] }).length) return
      const at = { lat: e.lngLat.lat, lon: e.lngLat.lng }
      const h = handlers.current
      if (h.mode === 'dropoff') h.actions.setDest(at)
      else if (h.hereSource !== 'gps') h.actions.setHere(at, 'tap')
    }
    map.on('click', 'r-dots', onStation)
    map.on('click', onMap)
    map.on('mouseenter', 'r-dots', () => { map.getCanvas().style.cursor = 'pointer' })
    map.on('mouseleave', 'r-dots', () => { map.getCanvas().style.cursor = '' })
    return () => {
      map.remove()
      mapRef.current = null
      setReady(false)
    }
  }, [])

  // Stations: coloured by the chance when you'd get there; your pick and the best bet ringed.
  useEffect(() => {
    const map = mapRef.current
    if (!ready || !map) return
    const focus = new Set<number>()
    if (state.selected !== null) focus.add(state.selected)
    else if (mode === 'near' && plan.best) focus.add(plan.best.station.id)
    else if (mode === 'dropoff') {
      if (plan.dock.main) focus.add(plan.dock.main.station.id)
      if (plan.best && state.dest) focus.add(plan.best.station.id)
    }
    const data: FC = {
      type: 'FeatureCollection',
      features: plan.stations.map((s) => ({
        type: 'Feature',
        geometry: { type: 'Point', coordinates: [s.lon, s.lat] },
        properties: { id: s.id, chance: plan.chanceById.get(s.id) ?? -1, focus: focus.has(s.id) },
      })),
    }
    ;(map.getSource('r-stations') as GeoJSONSource).setData(data)
  }, [ready, plan, state.selected, state.dest, mode])

  // You, where you're going, and the walking rings round you.
  useEffect(() => {
    const map = mapRef.current
    if (!ready || !map) return
    const pts: Feature[] = []
    if (state.here) pts.push({ type: 'Feature', geometry: { type: 'Point', coordinates: [state.here.lon, state.here.lat] }, properties: { kind: 'here' } })
    if (state.dest && mode === 'dropoff') pts.push({ type: 'Feature', geometry: { type: 'Point', coordinates: [state.dest.lon, state.dest.lat] }, properties: { kind: 'dest' } })
    ;(map.getSource('r-points') as GeoJSONSource).setData({ type: 'FeatureCollection', features: pts })
    const centre = mode === 'dropoff' ? state.dest : state.here
    const rings: Feature[] = centre
      ? RING_MINUTES.map((m) => ({
          type: 'Feature', properties: { minutes: m },
          geometry: { type: 'Polygon', coordinates: [ring(centre, walkRadiusM(m))] },
        }))
      : []
    ;(map.getSource('r-rings') as GeoJSONSource).setData({ type: 'FeatureCollection', features: rings })
  }, [ready, state.here, state.dest, mode])

  // Camera: frame you (and your best bet), or the trip.
  useEffect(() => {
    const map = mapRef.current
    if (!ready || !map) return
    const duration = reducedMotion() ? 0 : 900
    const pad = window.matchMedia('(min-width: 900px)').matches
      ? { top: 90, bottom: 60, left: 460, right: 60 }
      : { top: 70, bottom: Math.round(window.innerHeight * 0.5), left: 30, right: 30 }
    const pts: LatLon[] = []
    if (mode === 'dropoff' && state.dest) {
      pts.push(state.dest)
      if (state.here) pts.push(state.here)
    } else if (state.here) {
      pts.push(state.here)
      if (plan.best) pts.push(plan.best.station)
    }
    if (!pts.length) return
    if (pts.length === 1) {
      map.easeTo({ center: [pts[0]!.lon, pts[0]!.lat], zoom: 15, padding: pad, duration })
      return
    }
    const b = new LngLatBounds()
    for (const p of pts) b.extend([p.lon, p.lat])
    map.fitBounds(b, { padding: pad, maxZoom: 16, duration })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ready, state.here?.lat, state.here?.lon, state.dest?.lat, state.dest?.lon, mode, state.recenter, plan.best?.station.id])

  return <div ref={containerRef} className="rider-map" role="region" aria-label="Map of stations near you. The list beside it has the same stations." />
}
