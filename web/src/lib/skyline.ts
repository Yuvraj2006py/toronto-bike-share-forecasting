import { useSyncExternalStore } from 'react'

/** Which scale the map is showing, so the legend can follow it: stations, or the block skyline. */
export interface SkylineView {
  on: boolean
  /** the blocks' colour scale (rides per block at the top of the ramp) */
  scale: number
}

let view: SkylineView = { on: false, scale: 1 }
const listeners = new Set<() => void>()

export function setSkyline(next: SkylineView) {
  if (next.on === view.on && next.scale === view.scale) return
  view = next
  for (const l of listeners) l()
}

export function useSkyline(): SkylineView {
  return useSyncExternalStore(
    (l) => {
      listeners.add(l)
      return () => listeners.delete(l)
    },
    () => view,
  )
}
