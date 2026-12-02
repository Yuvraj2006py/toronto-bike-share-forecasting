/**
 * The operator view's two sides, warm and cool so they read as opposite (dataviz diverging pair).
 * Validated with the dataviz skill's validate_palette.js (all pairs, CVD and contrast) against the
 * ground in each appearance: light #f8f8f8, dark #141414. Marks only; text stays in the ink colours.
 * Needs bikes is the rider app's "unlikely" red, so "no bike" looks the same in both views.
 */
export const OPS_COLORS = {
  light: { bikes: '#c8442a', space: '#2f6aa8', fine: '#8a8a8a', ground: '#ffffff', ink: '#0a0a0a' },
  dark: { bikes: '#e0553a', space: '#4b8bd6', fine: '#707070', ground: '#141414', ink: '#f2f2f2' },
} as const

/** A station is on a side from half a rider turned away an hour (as the API lists them). */
export const OPS_MIN = 0.5
