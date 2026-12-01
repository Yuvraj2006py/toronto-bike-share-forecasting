import type { LiveInfo } from '../api/types'
import { STALE_SEC, ageLabel, liveAge, useNow } from '../lib/live'

/** "Live · updated 2 min ago" — amber when the feed has gone quiet. */
export function LiveBadge({ live }: { live: LiveInfo }) {
  const now = useNow()
  const age = liveAge(live, now)
  const stale = age > STALE_SEC
  return (
    <span
      className="live-badge"
      data-stale={stale || undefined}
      title={`Bike counts from ${new Date(live.polled_at_utc).toLocaleTimeString('en-CA', { hour: 'numeric', minute: '2-digit' })}`}
    >
      <span className="live-badge__dot" aria-hidden="true" />
      {stale ? 'Feed paused' : 'Live'} · updated {ageLabel(age)}
    </span>
  )
}
