import { useEffect, useRef, useState } from 'react'
import { reducedMotion } from './basemap'
import { easeInOut } from './columns'

/** A number that counts to `target`: up from zero the first time, then from the value it showed
 *  before, so stepping through hours rolls the figure instead of swapping it. Null passes through;
 *  under reduced motion the figure just appears. */
export function useCountUp(target: number | null, ms = 900): number | null {
  const calm = reducedMotion()
  const [shown, setShown] = useState(0)
  const shownRef = useRef(0) // the figure on screen, for where the next roll starts

  useEffect(() => {
    if (target === null || calm) return
    const from = shownRef.current
    if (from === target) return
    const start = performance.now()
    let id = 0
    const frame = (now: number) => {
      const v = from + (target - from) * easeInOut((now - start) / ms)
      shownRef.current = v
      setShown(v)
      if (v !== target) id = requestAnimationFrame(frame)
    }
    id = requestAnimationFrame(frame)
    return () => cancelAnimationFrame(id)
  }, [target, ms, calm])

  return target === null || calm ? target : shown
}
