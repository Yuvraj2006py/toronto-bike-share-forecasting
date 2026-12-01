import type { OutlookStation } from './rider'

/** Wording shared by the rider views. */

export const clockIn = (minutes: number) =>
  new Date(Date.now() + minutes * 60_000).toLocaleTimeString('en-CA', { hour: 'numeric', minute: '2-digit' })

/** "12:29 p.m." already ends a sentence; anything else gets its full stop. */
export const endSentence = (text: string) => (text.endsWith('.') ? text : `${text}.`)

export function plural(n: number, word: string) {
  return `${n} ${word}${n === 1 ? '' : 's'}`
}

/** "6 bikes, 2 e-bikes now"; with the e-bike filter on, the e-bikes lead. */
export function stock(s: OutlookStation, ebikeFirst = false) {
  if (ebikeFirst) return `${plural(s.ebikes, 'e-bike')} now`
  const e = s.ebikes > 0 ? `, ${plural(s.ebikes, 'e-bike')}` : ''
  return `${plural(s.bikes, 'bike')}${e} now`
}

export const capitalize = (text: string) => (text ? text[0]!.toUpperCase() + text.slice(1) : text)
