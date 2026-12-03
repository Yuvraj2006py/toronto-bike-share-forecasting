import { afterEach, describe, expect, it } from 'vitest'
import { readStationParam, stationUrl } from './urlState'

describe('urlState', () => {
  afterEach(() => {
    window.history.replaceState(null, '', '/')
  })

  it('reads a positive station id from the query string', () => {
    expect(readStationParam('?station=7001')).toBe(7001)
  })

  it('rejects missing or invalid station ids', () => {
    expect(readStationParam('')).toBeNull()
    expect(readStationParam('?station=0')).toBeNull()
    expect(readStationParam('?station=abc')).toBeNull()
  })

  it('builds a station url without wiping other params', () => {
    window.history.replaceState(null, '', '/?hour=demo')
    expect(stationUrl(42)).toContain('station=42')
    expect(stationUrl(42)).toContain('hour=demo')
    expect(stationUrl(null)).not.toContain('station=')
    expect(stationUrl(null)).toContain('hour=demo')
  })
})

describe('camera in the link', () => {
  it('reads lon, lat, zoom, pitch and bearing', async () => {
    const { readCameraParam } = await import('./urlState')
    expect(readCameraParam('?cam=-79.39,43.66,11.6,55,-17')).toEqual({ center: [-79.39, 43.66], zoom: 11.6, pitch: 55, bearing: -17 })
  })

  it('ignores a camera outside Toronto or with missing numbers', async () => {
    const { readCameraParam } = await import('./urlState')
    expect(readCameraParam('?cam=2.35,48.85,11,0,0')).toBeNull() // Paris
    expect(readCameraParam('?cam=-79.39,43.66')).toBeNull()
    expect(readCameraParam('?cam=a,b,c,d,e')).toBeNull()
    expect(readCameraParam('')).toBeNull()
  })
})

describe('source in the link', () => {
  it('lets a shared link open the replay or the live view', async () => {
    const { readSource } = await import('./panelPrefs')
    expect(readSource('?source=replay')).toBe('replay')
    expect(readSource('?source=live')).toBe('live')
    expect(readSource('?source=bogus')).toBe('live')
  })
})

describe('replay hour in the link', () => {
  it('reads an hour and floors it, ignoring anything that is not a date', async () => {
    const { readHourParam } = await import('./urlState')
    expect(readHourParam('?hour=2026-08-05T08:00')).toBe('2026-08-05T08:00:00')
    expect(readHourParam('?hour=2026-08-05T08:47:12')).toBe('2026-08-05T08:00:00')
    expect(readHourParam('?hour=tomorrow')).toBeNull()
    expect(readHourParam('')).toBeNull()
  })
})

describe('replay hour in the link, impossible dates', () => {
  it('ignores a date that does not exist', async () => {
    const { readHourParam } = await import('./urlState')
    expect(readHourParam('?hour=2026-13-45T08')).toBeNull()
  })
})
