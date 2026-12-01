import { useEffect, useLayoutEffect, useRef } from 'react'

/**
 * Run `load` now, then every `everyMs` while the page is visible, and again as soon as the person
 * comes back to the tab. Each run gets its own AbortSignal; a newer run (or unmounting, or `key`
 * changing) cancels the older one, so a slow response never overwrites a newer one.
 */
export function usePolling(load: (signal: AbortSignal) => void, everyMs: number, enabled = true, key: unknown = null) {
  const loadRef = useRef(load)
  useLayoutEffect(() => {
    loadRef.current = load
  })

  useEffect(() => {
    if (!enabled) return
    let controller = new AbortController()
    const run = () => {
      controller.abort()
      controller = new AbortController()
      loadRef.current(controller.signal)
    }
    const whenVisible = () => {
      if (document.visibilityState === 'visible') run()
    }
    run()
    const timer = window.setInterval(whenVisible, everyMs)
    document.addEventListener('visibilitychange', whenVisible)
    return () => {
      controller.abort()
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', whenVisible)
    }
  }, [enabled, everyMs, key])
}
