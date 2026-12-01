/**
 * When the rider map may move the camera.
 *
 * `key` names what the person is asking about: the view, where they are, where they're going,
 * and how many times they pressed "Use my location". The camera frames once per key, plus once
 * more when the first best bet arrives for it. A minute's refresh never moves it: the best bet can
 * change while the person is panning, and the map must not jump back.
 */
export interface FrameState {
  key: string
  framedWithBest: boolean
}

export function frameDecision(prev: FrameState | null, key: string, hasBest: boolean): { frame: boolean; next: FrameState } {
  if (!prev || prev.key !== key) return { frame: true, next: { key, framedWithBest: hasBest } }
  if (!prev.framedWithBest && hasBest) return { frame: true, next: { key, framedWithBest: true } }
  return { frame: false, next: prev }
}
