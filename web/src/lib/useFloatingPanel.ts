import { useCallback, useEffect, useRef, useState } from 'react'
import type { CSSProperties, KeyboardEvent, PointerEvent, RefObject } from 'react'

// Floating panels the person can move. On wide screens a panel drags anywhere (translate, so
// its CSS anchor stays put and a double-click or Home sends it back). On phones a "sheet" panel
// is a bottom sheet whose grip drags its height between three snap points.

export const DESKTOP_QUERY = '(min-width: 641px)'
const SNAPS = [28, 58, 90] as const // sheet heights in dvh
const MARGIN = 8
const KEY_STEP = 24

type Offset = { x: number; y: number }

function readOffset(key: string): Offset {
  try {
    const raw = localStorage.getItem(`tbs.pos.${key}`)
    if (!raw) return { x: 0, y: 0 }
    const v = JSON.parse(raw) as Partial<Offset>
    return { x: Number(v.x) || 0, y: Number(v.y) || 0 }
  } catch {
    return { x: 0, y: 0 }
  }
}

function writeOffset(key: string, value: Offset): void {
  try {
    localStorage.setItem(`tbs.pos.${key}`, JSON.stringify(value))
  } catch {
    // storage unavailable: positions just don't persist
  }
}

export function useMediaQuery(query: string): boolean {
  const [matches, setMatches] = useState(() => window.matchMedia(query).matches)
  useEffect(() => {
    const mq = window.matchMedia(query)
    const onChange = () => setMatches(mq.matches)
    mq.addEventListener('change', onChange)
    return () => mq.removeEventListener('change', onChange)
  }, [query])
  return matches
}

/** Keep the panel on screen: clamp an offset so its box stays inside the viewport. */
export function clampOffset(
  offset: Offset,
  base: { left: number; top: number; width: number; height: number },
  viewport: { width: number; height: number },
): Offset {
  const minX = MARGIN - base.left
  const maxX = viewport.width - MARGIN - base.width - base.left
  const minY = MARGIN - base.top
  // the header must stay reachable even if the body runs off the bottom
  const maxY = viewport.height - MARGIN - Math.min(base.height, 72) - base.top
  return {
    x: Math.round(Math.min(Math.max(offset.x, minX), Math.max(minX, maxX))),
    y: Math.round(Math.min(Math.max(offset.y, minY), Math.max(minY, maxY))),
  }
}

export function nearestSnap(heightDvh: number): number {
  return SNAPS.reduce((best, s) => (Math.abs(s - heightDvh) < Math.abs(best - heightDvh) ? s : best), SNAPS[1])
}

export interface FloatingPanel {
  style: CSSProperties | undefined
  mode: 'float' | 'sheet' | 'fixed'
  moved: boolean
  grip: {
    onPointerDown: (e: PointerEvent<HTMLElement>) => void
    onDoubleClick: () => void
    onKeyDown: (e: KeyboardEvent<HTMLElement>) => void
  }
}

/** Returns [ref for the panel element, panel state]. Kept apart so render never reads the ref. */
export function useFloatingPanel<T extends HTMLElement>(
  key: string,
  opts: { sheet?: boolean; desktopQuery?: string; float?: boolean } = {},
): [RefObject<T | null>, FloatingPanel] {
  // desktopQuery: where the panel stops being a phone sheet; float: false keeps it in place there
  const desktop = useMediaQuery(opts.desktopQuery ?? DESKTOP_QUERY)
  const mode: FloatingPanel['mode'] = desktop ? (opts.float === false ? 'fixed' : 'float') : opts.sheet ? 'sheet' : 'fixed'
  const ref = useRef<T | null>(null)
  const [offset, setOffset] = useState<Offset>(() => readOffset(key))
  const [sheetH, setSheetH] = useState<number>(SNAPS[1])
  const offsetRef = useRef(offset)

  const baseBox = useCallback(() => {
    const el = ref.current
    if (!el) return null
    const r = el.getBoundingClientRect()
    const o = offsetRef.current
    return { left: r.left - o.x, top: r.top - o.y, width: r.width, height: r.height }
  }, [])

  const commit = useCallback(
    (next: Offset, persist: boolean) => {
      const base = baseBox()
      const clamped = base ? clampOffset(next, base, { width: window.innerWidth, height: window.innerHeight }) : next
      offsetRef.current = clamped
      setOffset(clamped)
      if (persist) writeOffset(key, clamped)
    },
    [baseBox, key],
  )

  const reset = useCallback(() => {
    offsetRef.current = { x: 0, y: 0 }
    setOffset({ x: 0, y: 0 })
    writeOffset(key, { x: 0, y: 0 })
  }, [key])

  // A resize can strand a moved panel off screen; pull it back in.
  useEffect(() => {
    if (mode !== 'float') return
    let frame = 0
    // Only a panel the person moved can be stranded; measure after layout settles (a phone sheet
    // turning back into a card would otherwise be measured mid-switch).
    const onResize = () => {
      if (!offsetRef.current.x && !offsetRef.current.y) return
      cancelAnimationFrame(frame)
      frame = requestAnimationFrame(() => commit(offsetRef.current, true))
    }
    window.addEventListener('resize', onResize)
    onResize()
    return () => {
      cancelAnimationFrame(frame)
      window.removeEventListener('resize', onResize)
    }
  }, [mode, commit])

  const onPointerDown = (e: PointerEvent<HTMLElement>) => {
    if (e.button !== 0 || mode === 'fixed') return
    e.preventDefault()
    const handle = e.currentTarget
    handle.setPointerCapture(e.pointerId)
    const startX = e.clientX
    const startY = e.clientY
    const startOffset = offsetRef.current
    const startH = sheetH
    document.documentElement.dataset.dragging = '1'

    const onMove = (ev: globalThis.PointerEvent) => {
      if (mode === 'float') {
        commit({ x: startOffset.x + ev.clientX - startX, y: startOffset.y + ev.clientY - startY }, false)
      } else {
        const dvh = startH + ((startY - ev.clientY) / window.innerHeight) * 100
        setSheetH(Math.min(94, Math.max(18, dvh)))
      }
    }
    const onUp = () => {
      handle.removeEventListener('pointermove', onMove)
      handle.removeEventListener('pointerup', onUp)
      handle.removeEventListener('pointercancel', onUp)
      delete document.documentElement.dataset.dragging
      if (mode === 'float') writeOffset(key, offsetRef.current)
      else setSheetH((h) => nearestSnap(h))
    }
    handle.addEventListener('pointermove', onMove)
    handle.addEventListener('pointerup', onUp)
    handle.addEventListener('pointercancel', onUp)
  }

  const onKeyDown = (e: KeyboardEvent<HTMLElement>) => {
    if (mode === 'sheet') {
      const i = SNAPS.indexOf(nearestSnap(sheetH) as (typeof SNAPS)[number])
      if (e.key === 'ArrowUp') setSheetH(SNAPS[Math.min(SNAPS.length - 1, i + 1)] ?? sheetH)
      else if (e.key === 'ArrowDown') setSheetH(SNAPS[Math.max(0, i - 1)] ?? sheetH)
      else return
      e.preventDefault()
      return
    }
    if (mode !== 'float') return
    const step = e.shiftKey ? KEY_STEP * 4 : KEY_STEP
    const o = offsetRef.current
    const moves: Record<string, Offset> = {
      ArrowLeft: { x: o.x - step, y: o.y },
      ArrowRight: { x: o.x + step, y: o.y },
      ArrowUp: { x: o.x, y: o.y - step },
      ArrowDown: { x: o.x, y: o.y + step },
    }
    if (e.key === 'Home') {
      e.preventDefault()
      reset()
      return
    }
    const next = moves[e.key]
    if (!next) return
    e.preventDefault()
    e.stopPropagation()
    commit(next, true)
  }

  const style: CSSProperties | undefined =
    mode === 'float'
      ? offset.x || offset.y
        ? { translate: `${offset.x}px ${offset.y}px` }
        : undefined
      : mode === 'sheet'
        ? { height: `${sheetH}dvh` }
        : undefined

  return [ref, {
    style,
    mode,
    moved: mode === 'float' && (offset.x !== 0 || offset.y !== 0),
    grip: { onPointerDown, onDoubleClick: reset, onKeyDown },
  }]
}
