/** Stiffness in GPa and density in g/cm3 are handbook values. Loss is approximate: it changes with purity and heat treatment. */
export type Element = { symbol: string; name: string; stiffness: number; density: number; loss: number; color: number[] }

export const ELEMENTS: Element[] = [
  { symbol: "Pb", name: "Lead", stiffness: 16, density: 11.34, loss: 0.02, color: [0.3, 0.33, 0.42] },
  { symbol: "Au", name: "Gold", stiffness: 78, density: 19.3, loss: 0.003, color: [1, 0.62, 0.12] },
  { symbol: "Sn", name: "Tin", stiffness: 50, density: 7.27, loss: 0.004, color: [0.62, 0.66, 0.68] },
  { symbol: "Ag", name: "Silver", stiffness: 83, density: 10.49, loss: 0.0015, color: [0.88, 0.9, 0.96] },
  { symbol: "Cu", name: "Copper", stiffness: 120, density: 8.96, loss: 0.002, color: [1, 0.36, 0.16] },
  { symbol: "W", name: "Tungsten", stiffness: 411, density: 19.25, loss: 0.001, color: [0.4, 0.46, 0.55] },
  { symbol: "Ti", name: "Titanium", stiffness: 116, density: 4.51, loss: 0.001, color: [0.5, 0.42, 0.72] },
  { symbol: "Mg", name: "Magnesium", stiffness: 45, density: 1.74, loss: 0.006, color: [0.45, 0.85, 0.72] },
  { symbol: "Al", name: "Aluminium", stiffness: 70, density: 2.7, loss: 0.0003, color: [0.55, 0.72, 1] },
  { symbol: "Fe", name: "Iron", stiffness: 211, density: 7.87, loss: 0.0008, color: [0.62, 0.24, 0.3] },
]

/** Speed of sound along a thin bar in m/s. */
export const speed = (stiffness: number, density: number) => Math.sqrt((stiffness * 1e9) / (density * 1000))

/** Lowest bending mode in hertz of a free rectangular bar. Length and thickness are in millimetres. */
export const pitch = (stiffness: number, density: number, length: number, thickness: number) =>
  (1.0279 * (thickness / 1000) * speed(stiffness, density)) / (length / 1000) ** 2
