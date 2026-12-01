import { RiderMap } from './RiderMap'
import { RiderPanel } from './RiderPanel'

/** "Get a bike" and "Drop off": the map behind, the answer and the list in one panel. */
export function RiderApp() {
  return (
    <div className="rider">
      <RiderMap />
      <div className="rider__overlay" id="rider-panel">
        <RiderPanel />
      </div>
    </div>
  )
}
