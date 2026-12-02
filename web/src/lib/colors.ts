import type { ExpressionSpecification } from 'maplibre-gl'

export interface RampStop {
  at: number
  color: string
}

// Daylight city model: quiet stations are sage, busy ones deepen to the dealt forest green
// (#1f6b3a) and past it. Lightness falls at every stop, so the order holds under colour-vision
// deficiency, and the colour repeats the column's height (never colour alone). Validated with the
// dataviz validate_palette.js --ordinal against the ground #f8f8f8 (the quiet end clears 2:1; the
// first ramp's #c9dccf was 1.35:1, so quiet stations all but vanished).
export const RAMP: readonly RampStop[] = [
  { at: 0, color: '#93b89f' },
  { at: 0.15, color: '#6aa47e' },
  { at: 0.35, color: '#40875a' },
  { at: 0.6, color: '#1f6b3a' },
  { at: 1, color: '#0b3a1f' },
]

// The same city at night: on a dark ground brighter reads as busier, so lightness rises at every
// stop. Its own steps, validated --ordinal --mode dark against #141414 (not the light ramp flipped).
export const RAMP_DARK: readonly RampStop[] = [
  { at: 0, color: '#2b5038' },
  { at: 0.15, color: '#33754d' },
  { at: 0.35, color: '#43a066' },
  { at: 0.6, color: '#72cc93' },
  { at: 1, color: '#c2f0d1' },
]

const rampOf = (dark: boolean) => (dark ? RAMP_DARK : RAMP)

function hexToRgb(hex: string): [number, number, number] {
  const n = Number.parseInt(hex.slice(1), 16)
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255]
}

function rgbToHex([r, g, b]: [number, number, number]): string {
  return `#${[r, g, b].map((c) => Math.round(c).toString(16).padStart(2, '0')).join('')}`
}

export function relativeLuminance(hex: string): number {
  const [r, g, b] = hexToRgb(hex).map((c) => {
    const s = c / 255
    return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4
  }) as [number, number, number]
  return 0.2126 * r + 0.7152 * g + 0.0722 * b
}

export function colorFor(value: number | null, scaleMax: number, dark = false): string {
  const ramp = rampOf(dark)
  const first = ramp[0] as RampStop
  const last = ramp[ramp.length - 1] as RampStop
  if (value === null || !Number.isFinite(value) || scaleMax <= 0) return first.color
  const t = value / scaleMax
  if (t <= first.at) return first.color
  if (t >= last.at) return last.color
  for (let i = 1; i < ramp.length; i += 1) {
    const lo = ramp[i - 1] as RampStop
    const hi = ramp[i] as RampStop
    if (t <= hi.at) {
      const f = (t - lo.at) / (hi.at - lo.at)
      const a = hexToRgb(lo.color)
      const b = hexToRgb(hi.color)
      return rgbToHex([a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f, a[2] + (b[2] - a[2]) * f])
    }
  }
  return last.color
}

export function rampGradientCss(dark = false): string {
  return `linear-gradient(90deg, ${rampOf(dark).map((s) => `${s.color} ${s.at * 100}%`).join(', ')})`
}

const predValue: ExpressionSpecification = ['coalesce', ['get', 'gbm_pred'], 0]

export function circleColorExpression(scaleMax: number, dark = false): ExpressionSpecification {
  const stops = rampOf(dark).flatMap((s) => [s.at * scaleMax, s.color])
  return ['interpolate', ['linear'], predValue, ...stops] as ExpressionSpecification
}

// Size repeats the colour's message (not colour alone). Keep this a single data
// interpolate — MapLibre 6 silently drops layers that nest zoom×data interpolations
// inside circle-radius. Zoom scaling is applied separately by the map's camera.
export function circleRadiusExpression(scaleMax: number): ExpressionSpecification {
  return ['interpolate', ['linear'], predValue, 0, 3, scaleMax, 11]
}

/** Live stock rings: a station with no bikes, or no free docks (kept apart from the green demand ramp). */
export const STOCK_EMPTY = '#c8442a'
export const STOCK_FULL = '#2f5bd3'
