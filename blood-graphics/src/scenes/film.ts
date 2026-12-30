/** Colours of a thin film of water in white light, from its thickness. */

const bell = (x: number, middle: number, left: number, right: number) => Math.exp(-0.5 * ((x - middle) / (x < middle ? left : right)) ** 2)

/** How the eye sees a wavelength in nanometres, after Wyman, Sloan and Shirley, "Simple Analytic Approximations to the CIE XYZ Color Matching Functions" (2013). */
const eye = (w: number) => [
  1.056 * bell(w, 599.8, 37.9, 31) + 0.362 * bell(w, 442, 16, 26.7) - 0.065 * bell(w, 501.1, 20.4, 26.2),
  0.821 * bell(w, 568.8, 46.9, 40.5) + 0.286 * bell(w, 530.9, 16.3, 31.1),
  1.217 * bell(w, 437, 11.8, 36) + 0.681 * bell(w, 459, 26, 13.8),
]

const toScreen = ([x, y, z]: number[]) => [
  3.2406 * x - 1.5372 * y - 0.4986 * z,
  -0.9689 * x + 1.8758 * y + 0.0415 * z,
  0.0557 * x - 0.204 * y + 1.057 * z,
]

const WAVES = Array.from({ length: 81 }, (_, i) => 380 + i * 5)
const WATER = 1.33

const sum = (light: (wave: number) => number) => WAVES.reduce((total, wave) => {
  const seen = eye(wave)
  return total.map((value, i) => value + seen[i] * light(wave))
}, [0, 0, 0])

const white = toScreen(sum(() => 1))

/** The share of white light that a film of `nanometres` returns, as linear red, green and blue. One is the brightest a single wavelength can be. */
export const film = (nanometres: number) =>
  toScreen(sum((wave) => Math.sin((2 * Math.PI * WATER * nanometres) / wave) ** 2)).map((value, i) => value / white[i])

/** The colours of all thicknesses from 0 to `most`, as pixels. */
export const films = (count: number, most: number) =>
  new Float32Array(Array.from({ length: count }, (_, i) => [...film((i / (count - 1)) * most).map((value) => Math.max(0, value)), 1]).flat())
