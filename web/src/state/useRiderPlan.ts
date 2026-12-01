import { useMemo } from 'react'
import type { DockOption, Option, OutlookStation } from '../lib/rider'
import { bestBet, chanceAt, dockPlan, docksNear, nearbyBikes, walkMinutes } from '../lib/rider'
import { useRider } from './RiderContext'

export interface RiderPlan {
  stations: OutlookStation[]
  byId: Map<number, OutlookStation>
  options: Option[]
  best: Option | null
  /** the nearest station, when it isn't the best bet (to explain why we send you further) */
  nearestRisky: Option | null
  docks: DockOption[]
  dock: { main: DockOption | null; backup: DockOption | null }
  /** chance of a bike for every station at the person's walk time (map colours) */
  chanceById: Map<number, number | null>
  step: number
}

export function useRiderPlan(): RiderPlan {
  const { mode, state } = useRider()
  const { outlook, here, dest, ebike } = state
  return useMemo(() => {
    const stations = outlook?.stations ?? []
    const step = outlook?.step_min ?? 5
    const byId = new Map(stations.map((s) => [s.id, s]))
    const options = here ? nearbyBikes(stations, here, step, { ebike }) : []
    const best = bestBet(options)
    const first = options[0] ?? null
    const nearestRisky = first && best && first.station.id !== best.station.id ? first : null

    // Map colours: near you, each station at its own walk time; with no location, right now
    // (minute 0 = whether it has a bike) so the map is still truthful.
    const chanceById = new Map<number, number | null>()
    for (const s of stations) {
      if (!s.renting) {
        chanceById.set(s.id, null)
        continue
      }
      if (mode === 'dropoff') {
        chanceById.set(s.id, chanceAt(s.p_dock, s.docks > 0, 15, step))
      } else {
        const m = here ? walkMinutes(here, s) : 0
        chanceById.set(s.id, chanceAt(s.p_bike, s.bikes > 0, m, step))
      }
    }

    // Drop-off: pick up at the best bet near you (or start riding from where you are),
    // then judge docks near the destination at the minute you'd reach them.
    let docks: DockOption[] = []
    if (dest) {
      const from = best?.station ?? here ?? dest
      const startMin = best ? best.walkMin + 1 : 0
      docks = docksNear(stations, dest, from, startMin, step)
      if (mode === 'dropoff') for (const d of docks) chanceById.set(d.station.id, d.chance)
    }
    return { stations, byId, options, best, nearestRisky, docks, dock: dockPlan(docks), chanceById, step }
  }, [outlook, here, dest, ebike, mode])
}
