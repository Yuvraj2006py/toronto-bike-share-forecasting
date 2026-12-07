import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useCountUp } from './useCountUp'

function motion(reduce: boolean) {
  vi.stubGlobal('matchMedia', (q: string) => ({ matches: reduce && q.includes('reduce'), media: q }))
}

describe('useCountUp', () => {
  beforeEach(() => vi.useFakeTimers({ toFake: ['requestAnimationFrame', 'cancelAnimationFrame', 'performance'] }))
  afterEach(() => {
    vi.useRealTimers()
    vi.unstubAllGlobals()
  })

  it('counts up from zero, then rolls from the last value to the next', () => {
    motion(false)
    const { result, rerender } = renderHook(({ v }) => useCountUp(v, 900), { initialProps: { v: 1200 as number | null } })
    expect(result.current).toBe(0)
    act(() => vi.advanceTimersByTime(450))
    expect(result.current).toBeGreaterThan(0)
    expect(result.current).toBeLessThan(1200)
    act(() => vi.advanceTimersByTime(600))
    expect(result.current).toBe(1200)

    rerender({ v: 1000 })
    act(() => vi.advanceTimersByTime(450))
    expect(result.current).toBeGreaterThan(1000)
    expect(result.current).toBeLessThan(1200)
    act(() => vi.advanceTimersByTime(600))
    expect(result.current).toBe(1000)
  })

  it('shows the number straight away under reduced motion, and passes null through', () => {
    motion(true)
    const { result, rerender } = renderHook(({ v }) => useCountUp(v), { initialProps: { v: 1200 as number | null } })
    expect(result.current).toBe(1200)
    rerender({ v: null })
    expect(result.current).toBeNull()
  })
})
