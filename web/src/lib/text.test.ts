import { describe, expect, it } from 'vitest'
import { plural } from './text'

describe('plural', () => {
  it('adds an s except for one', () => {
    expect(plural(1, 'dock')).toBe('1 dock')
    expect(plural(0, 'station')).toBe('0 stations')
    expect(plural(12, 'bike')).toBe('12 bikes')
  })
})
