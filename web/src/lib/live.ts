import { useEffect, useState } from 'react'
import type { ForecastWindow, LiveInfo } from '../api/types'

/** "just now", "4 min ago", "2 h ago". */
export function ageLabel(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds < 60) return 'just now'
  const min = Math.floor(seconds / 60)
  if (min < 60) return `${min} min ago`
  const h = Math.floor(min / 60)
  return `${h} h ago`
}

/** Seconds since the newest poll, counted on this device from the time the API reported. */
export function liveAge(live: LiveInfo, nowMs: number): number {
  const polled = Date.parse(live.polled_at_utc)
  return Number.isFinite(polled) ? Math.max(0, (nowMs - polled) / 1000) : live.age_sec
}

/** Feed age past which the badge turns amber (the poller writes every minute). */
export const STALE_SEC = 10 * 60

/** Re-renders every `everyMs` so relative times stay current. */
export function useNow(everyMs = 15_000): number {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), everyMs)
    return () => window.clearInterval(id)
  }, [everyMs])
  return now
}

/** How many days of live history the forecast had, and whether it is still warming up. */
export function warmup(live: LiveInfo | undefined): { warming: boolean; days: number } {
  const h = live?.history
  if (!h) return { warming: true, days: 0 }
  return { warming: !h.full, days: Math.floor(h.hours_with_estimates / 24) }
}

/** What the live forecast covers against the clock, so it never reads like the past. */
export function windowNote(w: ForecastWindow | null | undefined): string | null {
  if (!w) return null
  if (w.starts_in_min > 0) return `Forecast for the next hour, starts in ${w.starts_in_min} min.`
  return `Forecast for this hour, ${w.minutes_left} min left.`
}
