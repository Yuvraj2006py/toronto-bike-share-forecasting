import { useMapApp } from '../state/MapAppContext'

const FALLBACK = [
  { label: 'Ridership: City of Toronto, Open Government Licence – Toronto', url: 'https://open.toronto.ca/open-data-licence/' },
  { label: 'Weather: Open-Meteo', url: 'https://open-meteo.com/' },
  { label: 'Stations: Bike Share Toronto GBFS', url: 'https://tor.publicbikesystem.net/ube/gbfs/v1/' },
  { label: 'Basemap: OpenFreeMap, © OpenStreetMap contributors', url: 'https://openfreemap.org/' },
]

/** Sources and caveats, folded to one line so the map keeps the bottom edge. */
export function Credits() {
  const { state } = useMapApp()
  const items = state.meta?.attribution ?? FALLBACK
  const missing = state.meta?.stations_missing_geo ?? 0
  return (
    <div className="credits">
      <p className="credits__line">
        Map{' '}
        <a className="link" href="https://openfreemap.org/" target="_blank" rel="noreferrer">OpenFreeMap</a>,{' '}
        <a className="link" href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">© OpenStreetMap contributors</a>
      </p>
      <details className="credits__more">
        <summary>Sources and notes</summary>
        <div className="credits__body panel">
          <p>{state.meta?.weather_note ?? 'Weather is what the model saw for that hour.'}</p>
          {missing > 0 && <p>{missing} retired stations have no location and are left off the map.</p>}
          <ul>
            {items.map((a) => (
              <li key={a.url}>
                <a className="link" href={a.url} target="_blank" rel="noreferrer">{a.label}</a>
              </li>
            ))}
          </ul>
        </div>
      </details>
    </div>
  )
}
