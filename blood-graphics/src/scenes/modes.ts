/** Wave number and shape number of the three lowest bending modes of a free bar. */
export const MODES = [[4.730041, 0.98250222], [7.853205, 1.00077731], [10.995608, 0.99996645]]

/** The bending shape of a free bar at the place `x` from 0 to 1. */
export const bending = (x: number, mode: number) => {
  const [b, s] = MODES[mode]
  return 0.25 * ((1 - s) * Math.exp(b * x) + (1 + s) * Math.exp(-b * x)) + 0.5 * (Math.cos(b * x) - s * Math.sin(b * x))
}
