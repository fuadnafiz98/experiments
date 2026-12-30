const pack = (rows: number[][]) => new Float32Array(rows.flatMap((row) => [...row, 0]))

/** Colours are `(middle + swing * cos(turns * t + start))` squared. */
const palette = (middle: number[], swing: number[], start: number[], turns = [1, 1, 1]) => pack([middle, swing, turns, start])

/** Palettes that apply to every scene when they are chosen. */
const SHARED = [
  palette([0.5, 0.45, 0.55], [0.5, 0.5, 0.45], [0, 0.36, 0.68]),
  palette([0.55, 0.3, 0.7], [0.5, 0.45, 0.35], [0, 0.52, 0.12]),
  palette([0.65, 0.35, 0.22], [0.42, 0.38, 0.3], [0, 0.12, 0.42]),
  palette([0.32, 0.55, 0.55], [0.4, 0.45, 0.45], [0.62, 0.05, 0.36]),
  palette([0.55, 0.6, 0.35], [0.5, 0.42, 0.5], [0.25, 0, 0.6]),
]

/** The scenes' own colours. */
const OWN: Record<string, Float32Array> = {
  atoms: palette([0.86, 0.71, 0.58], [0.12, -0.12, -0.36], [-0.12, -0.12, -0.12]),
  lab: palette([0.65, 0.5, 0.45], [0.4, 0.06, -0.45], [0, 0, 0], [0.8, 0.8, 0.8]),
  solver: palette([0.65, 0.5, 0.45], [0.4, 0.06, -0.45], [0, 0, 0], [0.8, 0.8, 0.8]),
  slip: palette([0.7, 0.6, 0.58], [0.32, 0.12, 0.45], [-0.05, -0.6, -0.45]),
  chimes: palette([0.72, 0.52, 0.42], [0.22, 0.16, 0.2], [0, 0.04, 0.3]),
  dendrites: palette([0.62, 0.5, 0.6], [0.4, 0.27, 0.4], [-0.72, -0.86, -0.22]),
  gyroid: palette([0.74, 0.55, 0.48], [0.26, 0.24, 0.34], [0, 0.07, 0.48]),
  orbitals: palette([0.6, 0.45, 0.72], [0.42, 0.38, 0.26], [0, 0.45, 0.35]),
  flow: palette([0.68, 0.32, 0.2], [0.42, 0.34, 0.2], [0.45, 0.32, 0.12], [0.7, 0.7, 0.7]),
  liquid: palette([0.6, 0.64, 0.72], [0.16, 0.1, 0.14], [0, 0.1, 0.35]),
  ink: palette([0.42, 0.42, 0.62], [0.46, 0.36, 0.32], [0.5, 0.12, 0]),
  soap: palette([0.6, 0.55, 0.6], [0.36, 0.36, 0.36], [0, 0.33, 0.67]),
  flames: palette([0.75, 0.45, 0.35], [0.25, 0.35, 0.35], [0, 0.1, 0.3]),
  convection: palette([0.62, 0.36, 0.2], [-0.56, -0.38, -0.2], [0, -0.07, -0.12], [0.5, 0.48, 0.45]),
  patterns: palette([0.5, 0.42, 0.52], [0.46, 0.4, 0.4], [0.55, 0.05, 0.92], [0.8, 0.8, 0.8]),
  smoke: palette([0.62, 0.5, 0.66], [0.36, 0.34, 0.32], [0.02, 0.42, 0.7]),
  gold: palette([0.9, 0.72, 0.4], [0.1, 0.12, 0.1], [0, 0, 0]),
  marbling: palette([0.6, 0.5, 0.45], [0.4, 0.36, 0.4], [0, 0.2, 0.45]),
  giant: palette([0.76, 0.6, 0.46], [0.2, 0.24, 0.24], [0, 0, 0]),
  tunnel: palette([0.5, 0.55, 0.7], [0.46, 0.36, 0.3], [0.6, 0.25, 0]),
  galaxy: palette([0.76, 0.7, 0.74], [0.24, 0.06, -0.3], [0, 0, 0]),
  hole: palette([0.74, 0.44, 0.28], [0.3, 0.3, 0.26], [0, 0, 0]),
}

export const tintOf = (scene: string, chosen: number) => (chosen ? SHARED[chosen - 1] : OWN[scene])
