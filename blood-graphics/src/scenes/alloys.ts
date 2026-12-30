/**
 * Handbook values at room temperature: yield and tensile strength in MPa, stretch at break in %, stiffness in GPa,
 * density in g/cm3, growth in millionths per °C and heat capacity in J/(g °C). `hot` holds the share of the yield strength
 * that is left at each of the temperatures in DEGREES. `keeps` is the share that stays after the metal was annealed by heat.
 * Loss sets how fast a struck bar goes quiet and is approximate.
 */
export type Metal = {
  name: string; yield: number; peak: number; stretch: number; stiffness: number; density: number; loss: number; harden: number; wear: number; snap: number
  growth: number; capacity: number; keeps: number; hot: number[]
}

const DEGREES = [20, 100, 150, 200, 260, 320, 370, 600]

export const METALS: Metal[] = [
  { name: "6061 soft", yield: 55, peak: 124, stretch: 25, stiffness: 69, density: 2.7, loss: 0.0006, harden: 2.15, wear: 0.65, snap: 0.6, growth: 23.6, capacity: 0.9, keeps: 1, hot: [1, 1, 0.95, 0.88, 0.62, 0.35, 0.22, 0.1] },
  { name: "6061 aged", yield: 276, peak: 310, stretch: 12, stiffness: 69, density: 2.7, loss: 0.0003, harden: 0.4, wear: 0.35, snap: 0.4, growth: 23.6, capacity: 0.9, keeps: 0.2, hot: [1, 0.95, 0.78, 0.37, 0.12, 0.07, 0.045, 0.03] },
  { name: "6063 aged", yield: 214, peak: 241, stretch: 12, stiffness: 69, density: 2.7, loss: 0.0003, harden: 0.4, wear: 0.35, snap: 0.4, growth: 23.4, capacity: 0.9, keeps: 0.23, hot: [1, 0.9, 0.64, 0.21, 0.11, 0.08, 0.065, 0.03] },
  { name: "7075 aged", yield: 503, peak: 572, stretch: 11, stiffness: 72, density: 2.81, loss: 0.0003, harden: 0.35, wear: 0.24, snap: 0.4, growth: 23.4, capacity: 0.96, keeps: 0.2, hot: [1, 0.89, 0.37, 0.17, 0.12, 0.09, 0.064, 0.03] },
  { name: "Pure Al", yield: 34, peak: 90, stretch: 35, stiffness: 69, density: 2.71, loss: 0.0008, harden: 2.7, wear: 0.85, snap: 0.7, growth: 23.6, capacity: 0.9, keeps: 1, hot: [1, 0.94, 0.85, 0.71, 0.53, 0.41, 0.32, 0.12] },
  { name: "Mg AZ31", yield: 220, peak: 290, stretch: 15, stiffness: 45, density: 1.77, loss: 0.004, harden: 0.7, wear: 0.4, snap: 0.4, growth: 26, capacity: 1.0, keeps: 0.68, hot: [1, 0.66, 0.41, 0.27, 0.14, 0.08, 0.05, 0.03] },
  { name: "Glass", yield: 70, peak: 70, stretch: 0.1, stiffness: 70, density: 2.5, loss: 0.0015, harden: 0, wear: 1, snap: 0, growth: 9, capacity: 0.84, keeps: 1, hot: [1, 1, 1, 1, 1, 1, 1, 1] },
]

/** Reads a value from a line through points. */
function along(places: number[], values: number[], at: number) {
  for (let i = 1; i < places.length; i++) {
    const [from, to] = [places[i - 1], places[i]]
    if (at <= to) return values[i - 1] + ((values[i] - values[i - 1]) * Math.max(0, at - from)) / (to - from)
  }
  return values[values.length - 1]
}

/** Share of the room temperature strength that is left. Aged metal that was once hotter than about 200 °C stays weak after it cools. */
export const softening = (metal: Metal, celsius: number, hottest = celsius) =>
  Math.min(along(DEGREES, metal.hot, celsius), along([200, 400], [1, metal.keeps], hottest))

/** Share of the stiffness that is left, for aluminium alloys from Eurocode 9 (EN 1999-1-2). Magnesium uses the same shares. */
export const springing = (metal: Metal, celsius: number) =>
  metal.snap ? along([20, 50, 100, 150, 200, 250, 300, 350, 400, 550], [1, 0.99, 0.97, 0.93, 0.86, 0.78, 0.68, 0.54, 0.4, 0.1], celsius) : 1

/** How much longer the metal is than at room temperature, as a share. */
export const growth = (metal: Metal, celsius: number) => metal.growth * 1e-6 * (celsius - 20)

/** Temperature of a specimen a moment later. It comes closer to the oven the way a small part does, but in seconds instead of minutes. */
export const soak = (celsius: number, oven: number, dt: number) => oven + (celsius - oven) * Math.exp(-dt / 1.1)

/** Degrees that metal warms when it is stretched to twice its length at once. About 90% of the work of yielding turns into heat. */
export const warming = (metal: Metal, celsius: number, hottest = celsius) =>
  metal.snap ? (0.9 * ((metal.yield + metal.peak) / 2) * softening(metal, celsius, hottest)) / (metal.density * metal.capacity) : 0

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
