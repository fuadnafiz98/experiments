/**
 * Handbook values at room temperature: yield and tensile strength in MPa, stretch at break in %, stiffness in GPa,
 * density in g/cm3. Loss sets how fast a struck bar goes quiet and is approximate.
 */
export type Metal = { name: string; yield: number; peak: number; stretch: number; stiffness: number; density: number; loss: number; harden: number; wear: number; snap: number }

export const METALS: Metal[] = [
  { name: "6061 soft", yield: 55, peak: 124, stretch: 25, stiffness: 69, density: 2.7, loss: 0.0006, harden: 1.9, wear: 0.42, snap: 0.6 },
  { name: "6061 aged", yield: 276, peak: 310, stretch: 12, stiffness: 69, density: 2.7, loss: 0.0003, harden: 0.25, wear: 0.16, snap: 0.4 },
  { name: "6063 aged", yield: 214, peak: 241, stretch: 12, stiffness: 69, density: 2.7, loss: 0.0003, harden: 0.25, wear: 0.16, snap: 0.4 },
  { name: "7075 aged", yield: 503, peak: 572, stretch: 11, stiffness: 72, density: 2.81, loss: 0.0003, harden: 0.42, wear: 0.14, snap: 0.4 },
  { name: "Pure Al", yield: 34, peak: 90, stretch: 35, stiffness: 69, density: 2.71, loss: 0.0008, harden: 2.1, wear: 0.5, snap: 0.7 },
  { name: "Mg AZ31", yield: 220, peak: 290, stretch: 15, stiffness: 45, density: 1.77, loss: 0.004, harden: 0.62, wear: 0.21, snap: 0.4 },
  { name: "Glass", yield: 70, peak: 70, stretch: 0.1, stiffness: 70, density: 2.5, loss: 0.0015, harden: 0, wear: 1, snap: 0 },
]

const HEAT = [[20, 1], [100, 0.95], [150, 0.78], [200, 0.37], [260, 0.12], [320, 0.07], [370, 0.045], [600, 0.03]]

/** Share of the yield strength of aged 6061 that is left at a temperature, from handbook values. */
export function softening(celsius: number) {
  for (let i = 1; i < HEAT.length; i++) {
    const [from, high] = HEAT[i - 1]
    const [to, low] = HEAT[i]
    if (celsius <= to) return high + ((low - high) * Math.max(0, celsius - from)) / (to - from)
  }
  return HEAT[HEAT.length - 1][1]
}

export const RECIPES = [
  { name: "6063", mg: 0.7, si: 0.4 },
  { name: "6061", mg: 1, si: 0.6 },
  { name: "6082", mg: 0.9, si: 1 },
  { name: "Lean", mg: 0.3, si: 0.3 },
]

/**
 * Estimates what ageing does to an Al-Mg-Si alloy. Mg5Si6 needles use up whichever element runs
 * out first. They reach their best size after 8 hours at 175 °C, sooner when hotter, and then
 * grow coarse and few. The scale is set so that 6061 reaches 276 MPa.
 */
export function age(mg: number, si: number, celsius: number, hours: number) {
  const pairs = Math.min(mg / 24.305 / 5, si / 28.086 / 6)
  const solid = pairs * (5 * 24.305 + 6 * 28.086)
  const best = 8 * Math.exp((110000 / 8.314) * (1 / (celsius + 273.15) - 1 / 448.15))
  const done = Math.pow(Math.max(hours, 0.001) / best, 0.75)
  const shape = (2 * Math.sqrt(done)) / (1 + done)
  const share = shape * Math.sqrt(solid / 1.0287)
  return { strength: 55 + 221 * share, needles: share * share, size: Math.min(1.8, 0.55 + 0.45 * Math.pow(done, 1 / 3)), best }
}
