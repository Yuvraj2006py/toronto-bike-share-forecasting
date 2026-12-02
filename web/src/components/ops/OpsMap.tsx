import { LngLatBounds, Map as MlMap } from 'maplibre-gl'
import type { ExpressionSpecification, GeoJSONSource, MapLayerMouseEvent } from 'maplibre-gl'
import 'maplibre-gl/dist/maplibre-gl.css'
import type { FeatureCollection } from 'geojson'
import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { OpsResponse } from '../../api/types'
import { BASEMAP_URL, DARK_QUERY, labelsBeforeId, prefersDark, reducedMotion, tintBasemap } from '../../lib/basemap'
import { OPS_COLORS, OPS_MIN } from '../../lib/opsColors'
import { riders } from '../../lib/opsText'

const EMPTY: FeatureCollection = { type: 'FeatureCollection', features: [] }

// Which side a station is on and how much is at stake: colour says the side, size the riders.
function paint(map: MlMap, dark: boolean) {
  const c = dark ? OPS_COLORS.dark : OPS_COLORS.light
  const set = (id: string, prop: string, value: unknown) => {
    if (map.getLayer(id)) map.setPaintProperty(id, prop as never, value as never)
  }
  set('o-dots', 'circle-color', ['match', ['get', 'side'], 'bikes', c.bikes, 'space', c.space, c.fine] as ExpressionSpecification)
  set('o-dots', 'circle-stroke-color', c.ground)
  set('o-pick', 'circle-stroke-color', c.ink)
}

export function OpsMap({ data, selected, onSelect }: {
  data: OpsResponse | null
  selected: number | null
  onSelect: (id: number | null) => void
}) {
  const ref = useRef<HTMLDivElement>(null)
  const mapRef = useRef<MlMap | null>(null)
  const [ready, setReady] = useState(false)
  const framed = useRef(false)
  const onSelectRef = useRef(onSelect)
  useLayoutEffect(() => {
    onSelectRef.current = onSelect
  })

  useEffect(() => {
    if (!ref.current) return
    const map = new MlMap({
      container: ref.current, style: BASEMAP_URL, center: [-79.39, 43.66], zoom: 11.6,
      attributionControl: false, dragRotate: false, pitchWithRotate: false, maxPitch: 0,
    })
    map.touchZoomRotate.disableRotation()
    mapRef.current = map
    map.on('load', () => {
      tintBasemap(map, prefersDark())
      // route shields are white plates that shout over the data, and an operator steers by streets
      for (const l of map.getStyle().layers ?? []) if (/shield/.test(l.id)) map.setLayoutProperty(l.id, 'visibility', 'none')
      const before = labelsBeforeId(map)
      map.addSource('o-st', { type: 'geojson', data: EMPTY })
      map.addLayer({ id: 'o-dots', type: 'circle', source: 'o-st',
        layout: { 'circle-sort-key': ['get', 'away'] },
        paint: {
          // fine stations stay small points; the rest grow with the riders at stake (square root: area reads as amount)
          // (MapLibre wants the zoom curve outermost, so the side test sits inside each stop)
          'circle-radius': ['interpolate', ['linear'], ['zoom'],
            11, ['case', ['==', ['get', 'side'], 'fine'], 2, ['+', 3, ['*', 3, ['sqrt', ['get', 'away']]]]],
            15, ['case', ['==', ['get', 'side'], 'fine'], 4, ['+', 6, ['*', 6, ['sqrt', ['get', 'away']]]]]] as ExpressionSpecification,
          'circle-stroke-width': ['case', ['==', ['get', 'side'], 'fine'], 0, 1.5] as ExpressionSpecification,
          'circle-opacity': ['case', ['==', ['get', 'side'], 'fine'], 0.8, 1] as ExpressionSpecification,
        } }, before)
      map.addLayer({ id: 'o-pick', type: 'circle', source: 'o-st', filter: ['==', ['get', 'id'], -1],
        paint: { 'circle-color': 'rgba(0,0,0,0)', 'circle-radius': 16, 'circle-stroke-width': 2.5 } }, before)
      // a finger-sized target under the stations that matter
      map.addLayer({ id: 'o-hit', type: 'circle', source: 'o-st', filter: ['!=', ['get', 'side'], 'fine'],
        paint: { 'circle-radius': 22, 'circle-color': '#000', 'circle-opacity': 0.001 } })
      paint(map, prefersDark())
      setReady(true)
    })
    const scheme = window.matchMedia(DARK_QUERY)
    const onScheme = () => {
      if (!map.isStyleLoaded()) return
      tintBasemap(map, scheme.matches)
      paint(map, scheme.matches)
    }
    scheme.addEventListener('change', onScheme)
    const onHit = (e: MapLayerMouseEvent) => {
      const id = e.features?.[0]?.properties?.id
      if (typeof id === 'number') onSelectRef.current(id)
    }
    map.on('click', 'o-hit', onHit)
    map.on('mouseenter', 'o-hit', () => { map.getCanvas().style.cursor = 'pointer' })
    map.on('mouseleave', 'o-hit', () => { map.getCanvas().style.cursor = '' })
    return () => {
      scheme.removeEventListener('change', onScheme)
      map.remove()
      mapRef.current = null
      setReady(false)
    }
  }, [])

  // stations, each on the side where more riders are at stake
  useEffect(() => {
    const map = mapRef.current
    if (!ready || !map || !data) return
    ;(map.getSource('o-st') as GeoJSONSource).setData({
      type: 'FeatureCollection',
      features: data.map.map((p) => {
        const away = Math.max(p.turned_away_pickup, p.turned_away_dropoff)
        const side = away < OPS_MIN ? 'fine' : p.turned_away_pickup >= p.turned_away_dropoff ? 'bikes' : 'space'
        return { type: 'Feature', geometry: { type: 'Point', coordinates: [p.lon, p.lat] }, properties: { id: p.id, side, away } }
      }),
    })
    if (!framed.current && data.map.length) {
      // once: every station in view; never again on a refresh
      framed.current = true
      const b = new LngLatBounds()
      for (const p of data.map) if (p.turned_away_pickup >= OPS_MIN || p.turned_away_dropoff >= OPS_MIN) b.extend([p.lon, p.lat])
      map.resize() // the board may have changed size since the map was made
      if (!b.isEmpty()) map.fitBounds(b, { padding: 32, maxZoom: 14, duration: 0 })
    }
  }, [ready, data])

  // the picked station: ringed, and brought into view if it is off screen
  useEffect(() => {
    const map = mapRef.current
    if (!ready || !map) return
    map.setFilter('o-pick', ['==', ['get', 'id'], selected ?? -1])
    const p = selected === null ? undefined : data?.map.find((s) => s.id === selected)
    if (p && !map.getBounds().contains([p.lon, p.lat])) {
      map.easeTo({ center: [p.lon, p.lat], duration: reducedMotion() ? 0 : 600 })
    }
  }, [ready, selected, data])

  const picked = selected === null ? undefined : data?.map.find((s) => s.id === selected)
  return (
    <div className="ops-map">
      <div ref={ref} className="ops-map__canvas" role="region"
        aria-label="Map of stations. The lists either side have the same stations, in order." />
      {picked && (
        <p className="ops-map__pick" role="status">
          <strong>{picked.name}</strong>
          <span className="num">{picked.bikes} bikes, {picked.docks} docks free now</span>
          <span>
            {picked.turned_away_pickup >= picked.turned_away_dropoff
              ? `${riders(picked.turned_away_pickup)} may find no bike this hour`
              : `${riders(picked.turned_away_dropoff)} may find no dock this hour`}
          </span>
        </p>
      )}
      <ul className="ops-map__key" aria-label="Map key">
        <li><span className="ops-key" data-side="bikes" aria-hidden="true" />Needs bikes</li>
        <li><span className="ops-key" data-side="space" aria-hidden="true" />Needs space</li>
        <li><span className="ops-key" data-side="fine" aria-hidden="true" />Fine this hour</li>
        <li className="ops-map__size">Bigger: more riders turned away</li>
      </ul>
    </div>
  )
}
