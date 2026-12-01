import { describe, expect, it } from 'vitest'
import { frameDecision } from './camera'

// The rider map frames "you and your best bet" (or the trip). It must move when the person
// changes what they're asking about, never on its own while they look around.
describe('rider map camera', () => {
  it('frames when the person sets a place, and again once the first best bet arrives', () => {
    const a = frameDecision(null, 'near|43.65,-79.38', false)
    expect(a.frame).toBe(true)
    const b = frameDecision(a.next, 'near|43.65,-79.38', true)
    expect(b.frame).toBe(true) // the outlook just landed: include the best bet
  })

  it('stays put when a refresh changes the best bet (the bug: the map jumped mid-pan)', () => {
    const first = frameDecision(null, 'near|43.65,-79.38', true)
    const refresh = frameDecision(first.next, 'near|43.65,-79.38', true)
    expect(refresh.frame).toBe(false)
  })

  it('moves again for a new place, a new destination, or "Use my location"', () => {
    const s = frameDecision(null, 'near|43.65,-79.38|r0', true).next
    expect(frameDecision(s, 'near|43.66,-79.38|r0', true).frame).toBe(true)
    expect(frameDecision(s, 'near|43.65,-79.38|r1', true).frame).toBe(true)
    expect(frameDecision(s, 'dropoff|43.65,-79.38|r0', true).frame).toBe(true)
  })
})
