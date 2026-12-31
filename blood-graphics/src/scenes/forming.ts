import type { Block, Kernel } from "../engine/kernel"

/** Sheet metal pressed into a dome. Lengths are in mm, forces in N, stresses in MPa, times in s and masses in tonnes. */
export const CLAMP = 80
export const PUNCH = 50
export const DEEPEST = 70

/**
 * `k`, `n` and `first` give the strength k (first + strain)^n. `limit` is the larger strain at which a neck begins when the
 * sheet does not change its width, and `tear` the energy that opens a crack, in N/mm.
 */
export type Sheet = { name: string; stiffness: number; density: number; k: number; n: number; first: number; limit: number; tear: number; color: [number, number, number] }

/** Typical values. Mild steel uses the example of the Abaqus AI Skills by OhmFrame, so that both can be compared. */
export const SHEETS: Sheet[] = [
  { name: "Mild steel", stiffness: 210000, density: 7.85e-9, k: 500, n: 0.22, first: 0.005, limit: 0.3, tear: 10, color: [0.62, 0.63, 0.65] },
  { name: "Strong steel", stiffness: 210000, density: 7.85e-9, k: 1000, n: 0.16, first: 0.003, limit: 0.22, tear: 10, color: [0.5, 0.52, 0.56] },
  { name: "Stainless", stiffness: 195000, density: 7.9e-9, k: 1275, n: 0.45, first: 0.03, limit: 0.42, tear: 14, color: [0.74, 0.74, 0.74] },
  { name: "Aluminium", stiffness: 70000, density: 2.7e-9, k: 585, n: 0.32, first: 0.01, limit: 0.22, tear: 6, color: [0.86, 0.87, 0.89] },
  { name: "Brass", stiffness: 110000, density: 8.5e-9, k: 895, n: 0.49, first: 0.02, limit: 0.4, tear: 12, color: [0.9, 0.68, 0.3] },
]

/** Widths of the sheets in mm. The first one is a full disc. */
export const WIDTHS = [200, 90, 65, 40, 20]
export const WIDTH_NAMES = ["Full", "90 mm", "65 mm", "40 mm", "20 mm"]

/** The larger strain at which a neck begins, for a smaller strain. */
export const limitAt = (base: number, minor: number) => (minor < 0 ? base - minor : base + Math.min(minor, base) / 3)

/** Half the width of a sheet at the clamp, for one that is `width` wide in the middle. */
const ends = (width: number) => Math.min(width / 2 + 34, 73)
const ease = (t: number) => t * t * (3 - 2 * t)

/** Points and triangles of a flat sheet inside the clamp. Narrow sheets are a disc with a round cut on two sides, as in real tests. */
export function weave(width: number, size: number) {
  const full = width >= CLAMP * 2
  const columns = Math.round((CLAMP * 2 * (full ? 0.89 : 1)) / size / 2) * 2
  const rows = full ? columns : Math.max(8, Math.round((width * 0.7 + ends(width) * 0.6) / size / 2) * 2)
  const wing = Math.asin(ends(width) / CLAMP)
  const places: number[] = []
  for (let j = 0; j <= rows; j++)
    for (let i = 0; i <= columns; i++) {
      const [u, v] = [(i / columns) * 2 - 1, (j / rows) * 2 - 1]
      if (full) places.push(CLAMP * u * Math.sqrt(1 - (v * v) / 2), CLAMP * v * Math.sqrt(1 - (u * u) / 2))
      else {
        const wider = ease(Math.max(0, (Math.abs(u) - 0.3) / 0.7))
        places.push(u * CLAMP * Math.cos(v * wing), CLAMP * Math.sin(v * wing) * wider + (v * width * (1 - wider)) / 2)
      }
    }
  const corners: number[] = []
  const wide = columns + 1
  for (let j = 0; j < rows; j++)
    for (let i = 0; i < columns; i++) {
      const [a, b, c, d] = [j * wide + i, j * wide + i + 1, (j + 1) * wide + i, (j + 1) * wide + i + 1]
      if ((i < columns / 2) === (j < rows / 2)) corners.push(a, b, d, a, d, c)
      else corners.push(a, b, c, b, d, c)
    }
  const held = (i: number, j: number) => i === 0 || i === columns || (full && (j === 0 || j === rows))
  const fixed = places.flatMap((_, k) => (k % 2 ? [] : [held((k / 2) % wide, Math.floor(k / 2 / wide)) ? 1 : 0]))
  return { places, corners, fixed, columns, rows }
}

/** Width in mm of the ring next to the clamp that cannot tear. The round edge of a real clamp supports the sheet there. */
const EDGE = 9
/** Every real sheet has a weaker place, where the tear starts. This one is a few percent weaker, and lies in mm from the middle. */
const WEAK = { x: 6, y: -15, reach: 13, share: 0.04 }
const MOST = 3200
/** Speed of the punch at full pace in mm/s. It is far below the speed of waves in the sheet, so the sheet follows without swinging. */
export const RATE = 14000
/** Steps between two looks at the strains. */
const LOOK = 8

export type Onset = { at: number; height: number; force: number; major: number; minor: number }

export class Forming {
  nodes: Block
  cells: Block
  corners: Block
  picture: Block
  columns = 0
  rows = 0
  places: number[] = []
  /** Height of the tip of the punch above the flat sheet, and the force on it. */
  height = 0
  force = 0
  peak = 0
  /** How close the sheet is to tearing, and the triangle where that is. */
  near = 0
  worst = 0
  torn = 0
  onset: Onset | null = null
  /** Height and force on the way. */
  curve: number[] = [0, 0]
  /** Energy that the punch has put in, in N mm. */
  work = 0
  private kernel: Kernel
  private push: Block
  private rules: Block
  private out: Block
  private sums: Block
  private dt = 1e-7
  private points = 0
  private count = 0
  private stiff = 1
  private last = 0
  /** Both strains of every triangle, once for each mm that the punch has risen. */
  private past: Float32Array[] = []

  constructor(kernel: Kernel) {
    this.kernel = kernel
    this.nodes = kernel.reserve(MOST * 8)
    this.cells = kernel.reserve(MOST * 2 * 17)
    this.corners = kernel.reserve(MOST * 6)
    this.push = kernel.reserve(MOST * 3)
    this.picture = kernel.reserve(MOST * 10)
    this.sums = kernel.reserve(MOST * 2)
    this.rules = kernel.reserve(12)
    this.out = kernel.reserve(4)
  }

  private part = (block: Block, count: number): Block => ({ at: block.at, count })

  begin(sheet: Sheet, width: number, friction: number, size = 4, thick = 1) {
    const { kernel } = this
    const { places, corners, fixed, columns, rows } = weave(width, size)
    if (fixed.length > MOST) throw new Error("The sheet has too many points")
    Object.assign(this, { places, columns, rows, points: fixed.length, count: corners.length / 3, height: 0, force: 0, peak: 0, near: 0, worst: 0, torn: 0, onset: null, past: [], curve: [0, 0], work: 0, last: 0 })
    kernel.floats(this.rules).set([sheet.stiffness, 0.3, sheet.k, sheet.n, sheet.first, sheet.limit, sheet.tear, thick, PUNCH, friction, 300, 0])
    this.stiff = Math.sqrt(sheet.stiffness / (1 - 0.09) / sheet.density)
    const nodes = kernel.floats(this.nodes)
    const cells = kernel.floats(this.cells)
    nodes.fill(0)
    cells.fill(0)
    kernel.words(this.corners).set(corners)
    fixed.forEach((held, i) => {
      nodes[i * 8] = places[i * 2]
      nodes[i * 8 + 1] = places[i * 2 + 1]
      nodes[i * 8 + 7] = held
    })
    const yields = sheet.k * sheet.first ** sheet.n
    for (let t = 0; t < this.count; t++) {
      const [a, b, c] = [0, 1, 2].map((k) => corners[t * 3 + k])
      const [ux, uy] = [places[b * 2] - places[a * 2], places[b * 2 + 1] - places[a * 2 + 1]]
      const [vx, vy] = [places[c * 2] - places[a * 2], places[c * 2 + 1] - places[a * 2 + 1]]
      const twice = ux * vy - uy * vx
      const chance = Math.sin(t * 127.1 + 3.7) * 43758.5453
      cells.set([vy / twice, -vx / twice, -uy / twice, ux / twice, twice / 2, 0, 0, 0, 0, yields], t * 17)
      const [x, y] = [0, 1].map((k) => (places[a * 2 + k] + places[b * 2 + k] + places[c * 2 + k]) / 3)
      const weak = WEAK.share * Math.exp(-((x - WEAK.x) ** 2 + (y - WEAK.y) ** 2) / WEAK.reach ** 2)
      const out = Math.min(...[a, b, c].map((i) => Math.hypot(places[i * 2], places[i * 2 + 1])))
      cells[t * 17 + 15] = (1 + 0.02 * (chance - Math.floor(chance)) - weak) * (out > CLAMP - EDGE ? 99 : 1)
      const longest = Math.max(Math.hypot(ux, uy), Math.hypot(vx, vy), Math.hypot(ux - vx, uy - vy))
      const added = Math.max(1, (size * 0.62 * longest) / twice)
      cells[t * 17 + 16] = added
      for (const i of [a, b, c]) nodes[i * 8 + 6] += (sheet.density * thick * twice * added * added) / 6
    }
    this.judge()
  }

  private judge() {
    const { kernel, out } = this
    kernel.call("sheet_judge", this.part(this.nodes, this.points * 8), this.part(this.cells, this.count * 17), this.part(this.corners, this.count * 3), this.rules, out)
    const [near, worst, short, torn] = kernel.floats(out)
    this.worst = worst
    this.torn = torn
    this.near = Math.max(this.near, near)
    this.dt = (0.55 * Math.max(short, 0.5)) / this.stiff
    const cells = kernel.floats(this.cells)
    const [major, minor] = [cells[worst * 17 + 13], cells[worst * 17 + 14]]
    if (this.near >= 1 && !this.onset) this.onset = { at: worst, height: this.height, force: this.peak, major, minor }
    if (!this.onset && this.height - this.last > 1) {
      this.last = this.height
      const all = new Float32Array(this.count * 2)
      for (let t = 0; t < this.count; t++) {
        all[t * 2] = cells[t * 17 + 14]
        all[t * 2 + 1] = cells[t * 17 + 13]
      }
      this.past.push(all)
    }
  }

  /** Moves the punch towards a height by at most `far` mm, and returns whether it still moves. */
  press(goal: number, far: number) {
    const way = Math.sign(goal - this.height)
    const from = this.height
    let left = Math.min(Math.abs(goal - this.height), far)
    while (left > 1e-4) {
      const steps = Math.max(1, Math.min(LOOK, Math.ceil(left / (RATE * this.dt))))
      const rate = (Math.min(left, steps * RATE * this.dt) / (steps * this.dt)) * way
      const force = this.kernel.call("sheet_press", this.part(this.nodes, this.points * 8), this.part(this.cells, this.count * 17), this.part(this.corners, this.count * 3), this.part(this.push, this.points * 3), this.rules, this.height, rate, this.dt, steps)
      this.height += rate * steps * this.dt
      left -= Math.abs(rate) * steps * this.dt
      this.work += force * rate * steps * this.dt
      this.force += (force - this.force) * 0.06
      this.peak = Math.max(this.peak, this.force)
      this.judge()
    }
    if (way > 0 && this.height - this.curve[this.curve.length - 2] > 0.5) this.curve.push(this.height, this.force)
    return Math.abs(this.height - from) > 1e-4
  }

  /** Lets the sheet move while the punch stands still. */
  rest(steps: number) {
    const force = this.kernel.call("sheet_press", this.part(this.nodes, this.points * 8), this.part(this.cells, this.count * 17), this.part(this.corners, this.count * 3), this.part(this.push, this.points * 3), this.rules, this.height, 0, this.dt, steps)
    this.force += (force - this.force) * 0.3
    this.judge()
  }

  /** The smaller and the larger strain of a triangle on its way to now. */
  way(t: number) {
    const [major, minor] = this.onset?.at === t ? [this.onset.major, this.onset.minor] : this.strains(t)
    return [0, 0, ...this.past.flatMap((all) => [all[t * 2], all[t * 2 + 1]]), minor, major]
  }

  /** Changes the friction under the sheet. */
  grease(friction: number) {
    this.kernel.floats(this.rules)[9] = friction
  }

  /** Lets the sheet come to rest quickly, as the press does when it feels the force drop. */
  calm() {
    this.kernel.floats(this.rules)[10] = 60000
  }

  /** The first point of a triangle. */
  corner(t: number) {
    return this.kernel.words(this.corners)[t * 3]
  }

  /** The points of all triangles that have not torn. */
  whole() {
    const cells = this.kernel.floats(this.cells)
    const corners = this.kernel.words(this.corners, this.count * 3)
    return corners.filter((_, k) => cells[Math.floor(k / 3) * 17 + 10] < 1)
  }

  /** Strains of a triangle, larger first. */
  strains(t: number) {
    const cells = this.kernel.floats(this.cells)
    return [cells[t * 17 + 13], cells[t * 17 + 14]]
  }

  /** Values for the picture, ten per point. */
  skin() {
    this.kernel.call("sheet_skin", this.part(this.nodes, this.points * 8), this.part(this.cells, this.count * 17), this.part(this.corners, this.count * 3), this.part(this.picture, this.points * 10), this.part(this.sums, this.points * 2))
    return this.kernel.floats(this.picture, this.points * 10)
  }
}
