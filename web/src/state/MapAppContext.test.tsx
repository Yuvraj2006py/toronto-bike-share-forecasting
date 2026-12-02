import { act, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { MapAppProvider, useMapApp } from './MapAppContext'

// The provider fetches on mount; these tests only exercise the time-lapse switch.
vi.mock('../api/client', () => {
  const never = () => new Promise(() => {})
  return {
    ApiError: class extends Error {},
    api: { meta: never, map: never, day: never, live: never, liveDay: never, station: never, liveStation: never, outlook: never, ops: never },
  }
})

function Probe() {
  const { state, actions } = useMapApp()
  return (
    <button type="button" onClick={actions.togglePlay}>
      {state.playing ? 'Pause' : 'Play'}
    </button>
  )
}

describe('the time-lapse switch', () => {
  it('pauses on the second press', () => {
    render(<MapAppProvider><Probe /></MapAppProvider>)
    const button = screen.getByRole('button')
    act(() => button.click())
    expect(button).toHaveTextContent('Pause')
    act(() => button.click())
    expect(button).toHaveTextContent('Play')
  })
})
