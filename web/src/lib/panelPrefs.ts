const CONTEXT_KEY = 'tbs.contextCollapsed'
const SIDE_KEY = 'tbs.sideCollapsed'

function readBool(key: string, fallback: boolean): boolean {
  try {
    const raw = sessionStorage.getItem(key)
    if (raw === null) return fallback
    return raw === '1'
  } catch {
    return fallback
  }
}

function writeBool(key: string, value: boolean): void {
  try {
    sessionStorage.setItem(key, value ? '1' : '0')
  } catch {
    // private mode — ignore
  }
}

export function readContextCollapsed(): boolean {
  return readBool(CONTEXT_KEY, false)
}

export function writeContextCollapsed(value: boolean): void {
  writeBool(CONTEXT_KEY, value)
}

export function readSideCollapsed(): boolean {
  return readBool(SIDE_KEY, false)
}

export function writeSideCollapsed(value: boolean): void {
  writeBool(SIDE_KEY, value)
}

export type Source = 'live' | 'replay'
const SOURCE_KEY = 'tbs.source'

/** Live is the default; a visitor who switched to the replay keeps it for the session. A shared
 *  link can ask for one with ?source=live|replay. */
export function readSource(search = window.location.search): Source {
  const asked = new URLSearchParams(search).get('source')
  if (asked === 'live' || asked === 'replay') return asked
  try {
    return sessionStorage.getItem(SOURCE_KEY) === 'replay' ? 'replay' : 'live'
  } catch {
    return 'live'
  }
}

export function writeSource(value: Source): void {
  try {
    sessionStorage.setItem(SOURCE_KEY, value)
  } catch {
    // private mode — ignore
  }
}
