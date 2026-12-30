import type { Block, Kernel } from "../engine/kernel"

/** Elements across and up, each 1 mm wide, and the thickness of the plate in mm. */
export const [NX, NY] = [192, 112]
export const THICK = 12
const LEVELS = 5
/** Smallest half width of a bar in mm. */
const RADIUS = 4.4
/** Metal that always stays around a hole. */
const RING = 6

export type Hole = { x: number; y: number; r: number; hold?: "xy" | "y"; pull?: [x: number, y: number] }
export type Plan = { name: string; holes: Hole[]; more: [number, number][]; round: number; force: number; gap?: [x: number, y: number, r: number] }

/** Holes that are held or pulled, and further corners of the plate. `force` is the usual load in kN, and `gap` is an opening that stays free. */
export const PLANS: Plan[] = [
  { name: "Bridge", force: 15, round: 16, more: [[58, 92], [134, 92]], holes: [{ x: 20, y: 24, r: 7, hold: "xy" }, { x: 172, y: 24, r: 7, hold: "y" }, { x: 96, y: 24, r: 7, pull: [0, -1] }] },
  { name: "Wing rib", force: 5, round: 14, more: [], holes: [{ x: 24, y: 92, r: 7, hold: "xy" }, { x: 20, y: 24, r: 7, hold: "xy" }, { x: 172, y: 70, r: 7, pull: [0.2, -0.98] }] },
  { name: "Rocker", force: 2.5, round: 15, more: [], holes: [{ x: 30, y: 24, r: 9, hold: "xy" }, { x: 62, y: 92, r: 6.5, pull: [-0.95, 0.3] }, { x: 170, y: 40, r: 6.5, pull: [-0.25, 0.97] }] },
  { name: "Drive", force: 3.5, round: 13, more: [], holes: [{ x: 96, y: 56, r: 11, hold: "xy" }, { x: 56, y: 92, r: 6, pull: [-0.67, -0.74] }, { x: 136, y: 92, r: 6, pull: [-0.67, 0.74] }, { x: 136, y: 20, r: 6, pull: [0.67, 0.74] }, { x: 56, y: 20, r: 6, pull: [0.67, -0.74] }] },
  { name: "Carrier", force: 4, round: 13, more: [], holes: [{ x: 20, y: 34, r: 7, hold: "xy" }, { x: 84, y: 20, r: 7, hold: "xy" }, { x: 128, y: 92, r: 7, pull: [0.94, -0.34] }, { x: 172, y: 42, r: 7, pull: [-0.3, -0.95] }] },
  { name: "Hanger", force: 9, round: 18, more: [], holes: [{ x: 96, y: 88, r: 8, hold: "xy" }, { x: 20, y: 26, r: 7, pull: [-0.35, -0.94] }, { x: 172, y: 26, r: 7, pull: [0.35, -0.94] }] },
  { name: "Panel", force: 7, round: 14, more: [], gap: [96, 56, 17], holes: [{ x: 26, y: 20, r: 6.5, hold: "xy" }, { x: 26, y: 92, r: 6.5, hold: "xy" }, { x: 166, y: 92, r: 6.5, pull: [0.99, 0.13] }, { x: 166, y: 20, r: 6.5, pull: [-0.99, 0.13] }] },
]

type Level = { nx: number; ny: number; stiff: Block; sx: Block; sy: Block; dx: Block; dy: Block; u: Block; v: Block; bu: Block; bv: Block; fu: Block; fv: Block }

const turn = (points: [number, number][]) => {
  const sorted = [...points].sort((a, b) => a[0] - b[0] || a[1] - b[1])
  const half = (list: [number, number][]) => {
    const out: [number, number][] = []
    for (const p of list) {
      while (out.length > 1 && (out[out.length - 1][0] - out[out.length - 2][0]) * (p[1] - out[out.length - 2][1]) - (out[out.length - 1][1] - out[out.length - 2][1]) * (p[0] - out[out.length - 2][0]) <= 0) out.pop()
      out.push(p)
    }
    return out.slice(0, -1)
  }
  return [...half(sorted), ...half(sorted.reverse())]
}

/** Distance to the plate without its holes. It is negative inside. */
export function outline(plan: Plan) {
  const corners = turn([...plan.holes.map(({ x, y }) => [x, y] as [number, number]), ...plan.more])
  return (x: number, y: number) => {
    let far = -Infinity
    let near = Infinity
    corners.forEach(([ax, ay], i) => {
      const [bx, by] = corners[(i + 1) % corners.length]
      const [dx, dy] = [bx - ax, by - ay]
      const long = Math.hypot(dx, dy)
      far = Math.max(far, ((x - ax) * dy - (y - ay) * dx) / long)
      const t = Math.min(1, Math.max(0, ((x - ax) * dx + (y - ay) * dy) / long ** 2))
      near = Math.min(near, Math.hypot(x - ax - dx * t, y - ay - dy * t))
    })
    const [gx, gy, gr] = plan.gap ?? [0, 0, -Infinity]
    return Math.max((far > 0 ? near : -near) - plan.round, gr - Math.hypot(x - gx, y - gy))
  }
}

/** A plate that loses the metal it does not need. */
export class Carving {
  plan = PLANS[0]
  /** Share of the plate that is still there. */
  share = 1
  round = 0
  change = 1
  settled = false
  /** Work of a load of 1 N for a stiffness of 1 and a thickness of 1, and how it was after every round. */
  work = 0
  history: number[] = []
  highest = 0
  furthest = 0
  corners = 0
  sides = 0
  top!: Block
  walls!: Block
  picture!: Block
  private kernel: Kernel
  private levels: Level[] = []
  private kind!: Block
  private sums!: Block
  private weigh!: Block
  private field!: Block
  private soft!: Block
  private density!: Block
  private lean!: Block
  private worth!: Block
  private spare!: Block
  private outer!: Block
  private pushes: Block[] = []
  private lines: Block[] = []
  private limit = new Float32Array((NX + 1) * (NY + 1))
  private rings = new Float32Array((NX + 1) * (NY + 1))
  private area = 1
  private hard = 1
  private again = 0
  private left = 1

  constructor(kernel: Kernel) {
    this.kernel = kernel
    const elements = NX * NY
    const nodes = (NX + 1) * (NY + 1)
    for (let k = 0; k < LEVELS; k++) {
      const [nx, ny] = [NX >> k, NY >> k]
      const some = (count: number) => kernel.reserve(count)
      const all = (nx + 1) * (ny + 1)
      this.levels.push({ nx, ny, stiff: some(nx * ny), sx: some(all), sy: some(all), dx: some(all), dy: some(all), u: some(all), v: some(all), bu: some(all), bv: some(all), fu: some(all), fv: some(all) })
    }
    for (const name of ["kind", "sums", "weigh", "field", "soft", "density", "lean", "worth", "spare"] as const) this[name] = kernel.reserve(elements)
    this.pushes = [0, 1].map(() => kernel.reserve(nodes))
    /** The answer, the direction of the search, its forces and what is left over, in x and y. */
    this.lines = Array.from({ length: 8 }, () => kernel.reserve(nodes))
    this.picture = kernel.reserve(nodes * 4)
    this.outer = kernel.reserve(nodes)
    this.top = kernel.reserve(NX * NY * 9 * 3)
    this.walls = kernel.reserve(6 * 6 * 6000)
  }

  get grams() {
    return this.share * this.area * THICK
  }

  begin(plan: Plan, pulls: [number, number][]) {
    const { kernel } = this
    this.plan = plan
    const edge = outline(plan)
    const kind = kernel.words(this.kind)
    let inside = 0
    for (let j = 0; j < NY; j++)
      for (let i = 0; i < NX; i++) {
        const [x, y] = [i + 0.5, j + 0.5]
        const hole = Math.min(...plan.holes.map((hole) => Math.hypot(x - hole.x, y - hole.y) - hole.r))
        const what = edge(x, y) > 0 || hole < 0 ? 0 : hole < RING ? 2 : 1
        kind[j * NX + i] = what
        if (what) inside++
      }
    this.area = inside
    for (let j = 0; j <= NY; j++)
      for (let i = 0; i <= NX; i++) {
        const hole = Math.min(...plan.holes.map((hole) => Math.hypot(i - hole.x, j - hole.y) - hole.r))
        const n = j * (NX + 1) + i
        this.limit[n] = Math.max(0, 0.5 + Math.min(-edge(i, j), hole) * 0.35)
        this.rings[n] = Math.max(0, 0.5 - (hole - RING + 0.5) * 0.35)
      }
    const ones = kernel.floats(this.field)
    for (let i = 0; i < kind.length; i++) ones[i] = kind[i] ? 1 : 0
    kernel.floats(this.sums).fill(1)
    kernel.call("carve_smooth", this.field, this.kind, this.sums, this.weigh, NX, RADIUS, 1)
    kernel.floats(this.sums).set(kernel.floats(this.weigh))
    /** One unit of an element adds its share to all the elements around it that can change. */
    const open = kernel.floats(this.spare)
    const sums = kernel.floats(this.sums)
    for (let i = 0; i < kind.length; i++) open[i] = kind[i] === 1 ? 1 / sums[i] : 0
    kernel.call("carve_smooth", this.spare, this.kind, this.sums, this.weigh, NX, RADIUS, 1)
    const [sx, sy] = [kernel.floats(this.levels[0].sx), kernel.floats(this.levels[0].sy)]
    sx.fill(0)
    sy.fill(0)
    for (const hole of plan.holes) if (hole.hold) this.rim(hole, (n) => {
      sy[n] = 3
      if (hole.hold === "xy") sx[n] = 3
    })
    for (let k = 1; k < LEVELS; k++) {
      const [fine, coarse] = [this.levels[k - 1], this.levels[k]]
      kernel.call("carve_gather", fine.sx, coarse.sx, fine.nx, fine.ny)
      kernel.call("carve_gather", fine.sy, coarse.sy, fine.nx, fine.ny)
    }
    for (const block of this.lines) kernel.floats(block).fill(0)
    this.share = this.left = this.hard = 1
    this.again = 0
    this.round = 0
    this.history = []
    this.settled = false
    this.load(pulls, false)
  }

  /** Calls `act` with the nodes on the edge of a hole. */
  private rim({ x, y, r }: Hole, act: (node: number, dx: number, dy: number) => void) {
    for (let j = Math.floor(y - r - 2); j <= y + r + 2; j++)
      for (let i = Math.floor(x - r - 2); i <= x + r + 2; i++) {
        const far = Math.hypot(i - x, j - y)
        if (far >= r - 0.2 && far < r + 1.2) act(j * (NX + 1) + i, (i - x) / far, (j - y) / far)
      }
  }

  /** Sets the pulls in shares of the force. A pin presses on the side of the hole that it moves to. `again` lets metal grow back. */
  load(pulls: [number, number][], again = true) {
    const [px, py] = this.pushes.map((block) => this.kernel.floats(block))
    px.fill(0)
    py.fill(0)
    this.plan.holes.filter((hole) => hole.pull).forEach((hole, i) => {
      const [x, y] = pulls[i]
      const on: [number, number][] = []
      this.rim(hole, (node, dx, dy) => {
        const share = Math.max(0, dx * x + dy * y)
        if (share > 0) on.push([node, share])
      })
      const sum = on.reduce((all, [, share]) => all + share, 0)
      for (const [node, share] of on) {
        px[node] += (x * share) / sum
        py[node] += (y * share) / sum
      }
    })
    if (!again) return
    const field = this.kernel.floats(this.field)
    for (let i = 0; i < field.length; i++) field[i] = field[i] ? 0.55 + 0.45 * field[i] : 0
    this.share = Math.max(this.share, 0.8)
    this.left = 0.8
    this.hard = 1
    this.again = this.round
    this.settled = false
    this.change = 1
  }

  /** One round trip over all grids. It turns forces into a good guess of the movement. */
  private cycle(k: number) {
    const { kernel } = this
    const l = this.levels[k]
    const last = k === LEVELS - 1
    kernel.floats(l.u).fill(0)
    kernel.floats(l.v).fill(0)
    kernel.floats(l.fu).fill(0)
    kernel.floats(l.fv).fill(0)
    const ease = (times: number) => {
      for (let i = 0; i < times; i++) {
        kernel.call("carve_step", l.u, l.dx, l.bu, l.fu)
        kernel.call("carve_step", l.v, l.dy, l.bv, l.fv)
        kernel.call("carve_forces", l.stiff, l.sx, l.sy, l.u, l.v, l.fu, l.fv, l.nx, l.ny)
      }
    }
    ease(last ? 24 : 2)
    if (last) return
    const next = this.levels[k + 1]
    kernel.call("carve_blend", l.fu, -1, l.bu, 1)
    kernel.call("carve_blend", l.fv, -1, l.bv, 1)
    kernel.call("carve_gather", l.fu, next.bu, l.nx, l.ny)
    kernel.call("carve_gather", l.fv, next.bv, l.nx, l.ny)
    this.cycle(k + 1)
    kernel.call("carve_spread", next.u, l.u, l.nx, l.ny)
    kernel.call("carve_spread", next.v, l.v, l.nx, l.ny)
    kernel.call("carve_forces", l.stiff, l.sx, l.sy, l.u, l.v, l.fu, l.fv, l.nx, l.ny)
    ease(2)
  }

  /** Balances the forces until `close` of them are left, starting from the last answer. Returns the number of tries. */
  *balance(close: number, most = 60): Generator<void, number> {
    const { kernel } = this
    const [first] = this.levels
    const [x, y, px, py, qx, qy, rx, ry] = this.lines
    kernel.call("carve_stiffen", this.density, first.stiff)
    for (let k = 0; k < LEVELS; k++) {
      const l = this.levels[k]
      if (k) kernel.call("carve_thin", this.levels[k - 1].stiff, l.stiff, this.levels[k - 1].nx)
      kernel.call("carve_diagonal", l.stiff, l.sx, l.sy, l.dx, l.dy, l.nx, l.ny, 0.55)
    }
    const dot = (a: Block, b: Block, c: Block, d: Block) => kernel.call("carve_product", a, c) + kernel.call("carve_product", b, d)
    const whole = dot(this.pushes[0], this.pushes[1], this.pushes[0], this.pushes[1])
    kernel.call("carve_forces", first.stiff, first.sx, first.sy, x, y, qx, qy, NX, NY)
    kernel.floats(rx).set(kernel.floats(this.pushes[0]))
    kernel.call("carve_blend", rx, 1, qx, -1)
    kernel.floats(ry).set(kernel.floats(this.pushes[1]))
    kernel.call("carve_blend", ry, 1, qy, -1)
    let old = 0
    let tries = 0
    for (; tries < most && dot(rx, ry, rx, ry) > close * close * whole; tries++) {
      kernel.floats(first.bu).set(kernel.floats(rx))
      kernel.floats(first.bv).set(kernel.floats(ry))
      this.cycle(0)
      const now = dot(rx, ry, first.u, first.v)
      const keep = tries ? now / old : 0
      kernel.call("carve_blend", px, keep, first.u, 1)
      kernel.call("carve_blend", py, keep, first.v, 1)
      kernel.call("carve_forces", first.stiff, first.sx, first.sy, px, py, qx, qy, NX, NY)
      const go = now / dot(px, py, qx, qy)
      kernel.call("carve_blend", x, 1, px, go)
      kernel.call("carve_blend", y, 1, py, go)
      kernel.call("carve_blend", rx, 1, qx, -go)
      kernel.call("carve_blend", ry, 1, qy, -go)
      old = now
      yield
    }
    return tries
  }

  /** One round: balance the forces, then move the metal. `wanted` is the share of the plate that should be left. */
  *advance(wanted: number): Generator<void> {
    const { kernel } = this
    const [x, y] = this.lines
    if (!this.round) this.fill()
    yield* this.balance(this.round ? 0.01 : 0.003, this.round ? 12 : 60)
    this.work = kernel.call("carve_worth", this.density, this.lean, this.kind, this.sums, x, y, this.worth, NX)
    kernel.call("carve_smooth", this.worth, this.kind, this.sums, this.spare, NX, RADIUS, 1)
    yield
    const goal = Math.max(wanted, this.share * 0.965, Math.min(wanted, this.share * 1.05))
    this.left = Math.min(1, Math.max(0.02, this.left * (goal / this.share)))
    const before = this.share
    this.change = kernel.call("carve_shift", this.field, this.spare, this.weigh, this.kind, this.left, 0.16 / Math.sqrt(this.hard), this.worth)
    if (Math.abs(before - wanted) < 0.02) this.hard = Math.min(9, this.hard * 1.05)
    this.fill()
    this.round++
    this.history.push(this.work)
    this.settled = this.hard === 9 && Math.abs(this.share - wanted) < 0.004 && (Math.abs(this.work / (this.history[this.round - 13] ?? 1) - 1) < 0.003 || this.round - this.again > 180)
    yield
    this.see()
  }

  private fill() {
    const { kernel } = this
    kernel.call("carve_smooth", this.field, this.kind, this.sums, this.soft, NX, RADIUS, 0)
    this.share = kernel.call("carve_sharpen", this.soft, this.kind, this.hard, this.density, this.lean) / this.area
  }

  /** Works out the picture: stresses, movements and the outline. */
  private see() {
    const { kernel } = this
    const [x, y] = this.lines
    this.highest = kernel.call("carve_show", this.density, x, y, this.picture, NX)
    const all = kernel.floats(this.picture)
    const outer = kernel.floats(this.outer)
    this.furthest = 0
    for (let n = 0; n < outer.length; n++) {
      outer[n] = Math.min(Math.max(all[n * 4], this.rings[n]), this.limit[n])
      if (outer[n] > 0.5 && all[n * 4 + 2] > this.furthest) this.furthest = all[n * 4 + 2]
      all[n * 4] = outer[n]
    }
    const counts = kernel.call("carve_skin", this.outer, NX, THICK / 2, this.top, this.walls) >>> 0
    this.corners = (counts & 0xffff) * 3
    this.sides = (counts >>> 16) * 6
  }
}
