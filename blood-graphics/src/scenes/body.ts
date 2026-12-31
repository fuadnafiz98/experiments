import type { Block, Kernel } from "../engine/kernel"

type Machine = Pick<Kernel, "reserve" | "call" | "floats" | "words">

/** Cross-sections along the axis of a specimen. */
export const STATIONS = 128
const ENTRIES = 90000
const POINTS = 5000
/** Most bonds that a crack can cross. */
const CROSSING = 8000
const PARTS = 7
const OUT = 18

/** How a break looks: cup and cone, slanted, flat, tired, torn from a notch, or glass. */
export const [CUP, SLANT, FLAT, TIRED, TORN, GLASS] = [0, 1, 2, 3, 4, 5]

export type Form = {
  /** Half the length along the axis. */
  long: number
  /** Whether the axis runs along x, as in bars, and not along y. */
  bar: boolean
  /** Largest radius, or the half sizes of a bar along y and z. */
  size: [number, number]
}

const identity = () => new Float32Array([1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1])

/** Solves a small system of equations for several right sides. */
function solve(matrix: number[][], sides: number[][]) {
  const size = matrix.length
  const rows = matrix.map((row, i) => [...row, ...sides[i]])
  for (let i = 0; i < size; i++) {
    let best = i
    for (let j = i + 1; j < size; j++) if (Math.abs(rows[j][i]) > Math.abs(rows[best][i])) best = j
    ;[rows[i], rows[best]] = [rows[best], rows[i]]
    const lead = rows[i][i] || 1e-9
    rows[i] = rows[i].map((value) => value / lead)
    for (let j = 0; j < size; j++) {
      if (j === i) continue
      const share = rows[j][i]
      if (share) rows[j] = rows[j].map((value, k) => value - share * rows[i][k])
    }
  }
  return rows.map((row) => row.slice(size))
}

/** The shape of a specimen: smooth cross-sections, a crack and the movement of both halves. */
const SIDES = [1, 2]

export class Body {
  private stretch = new Float64Array(STATIONS)
  private starts: Block
  private who: Block
  private parts: Block
  private out: Block
  private home = new Float32Array(0)
  private rested: Block
  private held: Block
  private across: Block
  private sums: Block
  private mould: Block
  private count = 0
  private form: Form = { long: 1, bar: false, size: [1, 1] }
  /** Number of bonds that run from one half to the other. */
  private crossing = 0
  /** Four rows of four values per station: centre, both side directions, and wear. The fourth values hold the stress. */
  stations = new Float32Array(STATIONS * 16)
  /** Movement of the lower or left half and of the other half since the crack began. */
  halves = [identity(), identity()]
  /** Whether a crack has begun, how far it has grown, its place on the axis and its look. */
  cracked = false
  open = 0
  cut = 0
  style = CUP
  private machine: Machine

  constructor(machine: Machine) {
    this.machine = machine
    this.starts = machine.reserve(STATIONS + 1)
    this.who = machine.reserve(ENTRIES)
    this.parts = machine.reserve(ENTRIES * PARTS)
    this.out = machine.reserve(STATIONS * OUT)
    this.rested = machine.reserve(POINTS * 4)
    this.held = machine.reserve(POINTS * 4)
    this.across = machine.reserve(CROSSING)
    this.sums = machine.reserve(24)
    this.mould = machine.reserve(STATIONS * 12 + 32)
  }

  get shape() {
    return this.form
  }

  private get axes(): [number, number] {
    return this.form.bar ? [0, 1] : [1, 0]
  }

  /** Place of a point on the axis and in its cross-section before the test. */
  rest(i: number): [s: number, u: number, v: number] {
    const [a, b] = this.axes
    return [this.home[i * 3 + a], this.home[i * 3 + b], this.home[i * 3 + 2]]
  }

  begin(form: Form, state: Float32Array, count: number) {
    const home = new Float32Array(count * 3)
    for (let i = 0; i < count; i++) home.set(state.subarray(i * 8, i * 8 + 3), i * 3)
    const known = form === this.form && home.length === this.home.length && home.every((value, i) => value === this.home[i])
    this.form = form
    this.home = home
    this.count = count
    const rested = this.machine.floats(this.rested)
    for (let i = 0; i < count; i++) rested.set(this.rest(i), i * 4)
    this.halves = [identity(), identity()]
    this.cracked = false
    this.open = this.cut = 0
    this.crossing = 0
    if (!known) this.share(count)
    this.follow(state)
  }

  /** Works out once how much every point counts in the stations near it. */
  private share(count: number) {
    const { machine, form } = this
    const starts = machine.words(this.starts)
    const who = machine.words(this.who)
    const parts = machine.floats(this.parts)
    const wide = form.long < 10 ? 0.35 : 0.95
    const reach = wide * 2.4
    const points = machine.floats(this.rested)
    const near = new Uint32Array(count)
    const layer = new Uint8Array(count)
    for (let i = 0; i < count; i++) {
      const [u, v] = [points[i * 4 + 1], points[i * 4 + 2]]
      const place = form.bar ? u / form.size[0] : (2 * Math.sqrt(u * u + v * v)) / form.size[0] - 1
      layer[i] = place < -0.34 ? 0 : place > 0.34 ? 2 : 1
    }
    let made = 0
    for (let k = 0; k < STATIONS; k++) {
      starts[k] = made
      const at = ((k / (STATIONS - 1)) * 2 - 1) * form.long
      const sums = new Float64Array(16)
      const layers = [0, 0, 0]
      let some = 0
      for (let i = 0; i < count; i++) {
        const away = points[i * 4] - at
        if (away > reach || away < -reach) continue
        near[some++] = i
        const weight = Math.exp(-0.5 * (away / wide) ** 2)
        layers[layer[i]] += weight
        for (let a = 0; a < 4; a++) {
          const part = weight * (a === 0 ? 1 : a === 1 ? away : points[i * 4 + a - 1])
          sums[a * 4] += part
          sums[a * 4 + 1] += part * away
          sums[a * 4 + 2] += part * points[i * 4 + 1]
          sums[a * 4 + 3] += part * points[i * 4 + 2]
        }
      }
      const matrix = [0, 1, 2, 3].map((a) => [0, 1, 2, 3].map((b) => sums[a * 4 + b] + (a === b ? 1e-6 : 0)))
      const inverse = solve(matrix, [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]).flat()
      const total = layers[0] + layers[1] + layers[2]
      for (let n = 0; n < some && made < ENTRIES; n++) {
        const i = near[n]
        const away = points[i * 4] - at
        const weight = Math.exp(-0.5 * (away / wide) ** 2)
        who[made] = i
        for (let a = 0; a < 4; a++) parts[made * PARTS + a] = weight * (inverse[a * 4] + away * inverse[a * 4 + 1] + points[i * 4 + 1] * inverse[a * 4 + 2] + points[i * 4 + 2] * inverse[a * 4 + 3])
        for (let a = 0; a < 3; a++) parts[made * PARTS + 4 + a] = layers[a] > 0 ? (a === layer[i] ? weight / layers[a] : 0) : weight / total
        made++
      }
    }
    starts[STATIONS] = made
  }

  /** Fits the stations to the points. Metal keeps its volume, so the width of a section follows from its stretch. */
  follow(state: Float32Array, narrow = 0) {
    if (this.cracked) return
    const { machine, stations, form } = this
    machine.call("body_fit", { at: state.byteOffset, count: state.length }, this.starts, { at: this.who.at, count: machine.words(this.starts)[STATIONS] }, this.parts, this.out)
    const out = machine.floats(this.out)
    this.calm(out, form.bar ? 14 : 3)
    const { stretch } = this
    for (let k = 0; k < STATIONS; k++) stretch[k] = Math.min(6, Math.max(0.3, Math.hypot(out[k * OUT + 3], out[k * OUT + 4], out[k * OUT + 5])))
    const usual = narrow ? stretch.slice(36, 92).sort()[28] : 0
    for (let k = 0; k < STATIONS; k++) {
      const from = k * OUT
      const mean = (stretch[Math.max(0, k - 1)] + stretch[k] * 2 + stretch[Math.min(STATIONS - 1, k + 1)]) / 4
      const more = narrow ? Math.max(1, mean / usual) ** narrow : 1
      const [ax, ay, az] = [out[from + 3] / stretch[k], out[from + 4] / stretch[k], out[from + 5] / stretch[k]]
      for (const row of SIDES) {
        const at = from + 3 + row * 3
        const along = out[at] * ax + out[at + 1] * ay + out[at + 2] * az
        const [x, y, z] = [out[at] - along * ax, out[at + 1] - along * ay, out[at + 2] - along * az]
        const size = Math.hypot(x, y, z) || 1
        const wanted = (form.bar ? Math.min(1.3, Math.max(0.75, size)) * 0.5 + 0.5 / Math.sqrt(Math.max(0.6, mean)) : 1 / Math.sqrt(mean * more)) / size
        const to = (STATIONS * row + k) * 4
        stations[to] = x * wanted
        stations[to + 1] = y * wanted
        stations[to + 2] = z * wanted
        stations[to + 3] = out[from + (row === 1 ? 14 : 12)]
      }
      const [place, state] = [k * 4, (STATIONS * 3 + k) * 4]
      stations[place] = out[from]
      stations[place + 1] = out[from + 1]
      stations[place + 2] = out[from + 2]
      stations[place + 3] = out[from + 13]
      stations[state] = out[from + 16]
      stations[state + 1] = out[from + 17]
      stations[state + 2] = out[from + 15]
      stations[state + 3] = mean
    }
  }

  /** Gives the bar its untouched shape and keeps the stress and wear. Needed where a blow squashes the points of the simulation. */
  straighten() {
    if (this.cracked) return
    for (let k = 0; k < STATIONS; k++) {
      this.stations.set([((k / (STATIONS - 1)) * 2 - 1) * this.form.long, 0, 0], k * 4)
      this.stations.set([0, 1, 0], (STATIONS + k) * 4)
      this.stations.set([0, 0, 1], (STATIONS * 2 + k) * 4)
    }
  }

  /** Turns both arms of a bar around their supports until they lie against a nose of radius `round` that has come down to `tip`. */
  fold(tip: number, round: number, pivot: [number, number], dent: number, narrow: number) {
    const { stations, halves, form } = this
    const k = Math.round(((this.cut / form.long + 1) / 2) * (STATIONS - 1))
    const [x, y] = [0, 1].map((axis) => stations[k * 4 + axis] + stations[(STATIONS + k) * 4 + axis] * form.size[0])
    const top = this.cracked ? halves.reduce((sum, m) => sum + (m[1] * x + m[5] * y + m[13]) / 2, 0) : y
    const [far, low] = pivot
    const rise = (which: number) => {
      const n = which ? 104 : 23
      const [a, b] = [stations[(n + 6) * 4] - stations[(n - 6) * 4], stations[(n + 6) * 4 + 1] - stations[(n - 6) * 4 + 1]]
      const m = halves[which]
      return Math.abs(Math.atan2(m[1] * a + m[5] * b, m[0] * a + m[4] * b))
    }
    const lean = (rise(0) + rise(1)) / 2
    let angle = 0
    for (let turn = 0; turn < 6; turn++) angle = Math.asin(Math.min(0.75, Math.max(0, (top - dent - tip + round * (1 / Math.cos(Math.min(1, lean + angle)) - 1)) / far)))
    if (!angle) return
    const slide = far * (1 - Math.cos(angle)) - Math.sin(angle) * (top - low)
    const turned = (side: number, a: number, b: number): [number, number] => {
      const [c, s] = [Math.cos(angle), Math.sin(angle) * side]
      return [side * far + c * (a - side * far) - s * (b - low) - side * slide, low + s * (a - side * far) + c * (b - low)]
    }
    if (this.cracked) {
      halves.forEach((m, which) => {
        const side = which ? 1 : -1
        const [c, s] = [Math.cos(angle), Math.sin(angle) * side]
        for (const column of [0, 4, 8]) [m[column], m[column + 1]] = [c * m[column] - s * m[column + 1], s * m[column] + c * m[column + 1]]
        ;[m[12], m[13]] = turned(side, m[12], m[13])
      })
      return
    }
    for (let n = 0; n < STATIONS; n++) {
      const at = n * 4
      const share = Math.min(1, Math.max(0, stations[at] / narrow + 0.5))
      const right = share * share * (3 - 2 * share)
      const [a, b] = [turned(-1, stations[at], stations[at + 1]), turned(1, stations[at], stations[at + 1])]
      stations[at] = a[0] * (1 - right) + b[0] * right
      stations[at + 1] = a[1] * (1 - right) + b[1] * right
      const turn = angle * (2 * right - 1)
      for (const row of [STATIONS, STATIONS * 2]) {
        const [u, v] = [stations[row * 4 + at], stations[row * 4 + at + 1]]
        stations[row * 4 + at] = Math.cos(turn) * u - Math.sin(turn) * v
        stations[row * 4 + at + 1] = Math.sin(turn) * u + Math.cos(turn) * v
      }
    }
  }

  /** Evens out what single points do to the stations, so that a bend has no pleats. */
  private calm(out: Float32Array, times: number) {
    for (let turn = 0; turn < times; turn++)
      for (let j = 0; j < OUT; j++) {
        let before = out[j]
        for (let k = 1; k < STATIONS - 1; k++) {
          const now = out[k * OUT + j]
          out[k * OUT + j] = before * 0.25 + now * 0.5 + out[(k + 1) * OUT + j] * 0.25
          before = now
        }
      }
  }

  /** The place on the axis where the specimen has stretched most. */
  get thinnest() {
    let best = STATIONS >> 1
    for (let k = 32; k < 96; k++) if (this.stations[(STATIONS * 3 + k) * 4 + 3] > this.stations[(STATIONS * 3 + best) * 4 + 3]) best = k
    return ((best / (STATIONS - 1)) * 2 - 1) * this.form.long
  }

  private get points() {
    return { at: this.rested.at, count: this.count * 4 }
  }

  private get places() {
    return { at: this.held.at, count: this.count * 4 }
  }

  private get list() {
    return { at: this.across.at, count: this.crossing }
  }

  /** The most damaged height of the specimen. */
  weakest(pairs: Block, bonds: Block) {
    return this.machine.call("body_weakest", this.points, pairs, bonds, Math.SQRT1_2)
  }

  /** Chooses where and how the specimen will break, and finds the bonds that the crack must cut. */
  aim(cut: number, style: number, pairs: Block) {
    this.cut = cut
    this.style = style
    this.crossing = this.machine.call("body_aim", this.points, pairs, this.across, cut, style === SLANT ? 0.7 : 0)
  }

  /** Share of the bonds across the crack that have already broken. */
  weakened(bonds: Block) {
    return this.machine.call("body_weakened", bonds, this.list)
  }

  /** Keeps the shape of the metal from now on. Both halves then only move. */
  crack(state: Block) {
    if (this.cracked) return
    this.machine.call("body_hold", state, this.places)
    this.cracked = true
  }

  /** Lets the crack grow to `open` and cuts the bonds behind its front. The surface shader has the same rule for its way. */
  grow(open: number, pairs: Block, bonds: Block) {
    this.open = Math.max(this.open, Math.min(1, open))
    const kind = this.style === FLAT ? 1 : this.style === TIRED ? 2 : this.form.bar ? 3 : 0
    this.machine.call("body_grow", this.points, pairs, this.list, bonds, this.open, kind, this.form.size[0])
  }

  /** Finds the turn and movement of both halves from the points that are not next to the crack. */
  carry(state: Block) {
    if (!this.cracked) return
    for (const which of [0, 1]) {
      this.machine.call("body_carry", state, this.points, this.places, this.sums, this.cut, which ? 1 : -1)
      const sums = Array.from(this.machine.floats(this.sums))
      const [from, to] = [sums.slice(0, 3), sums.slice(3, 6)]
      const rows = (at: number) => [0, 3, 6].map((row) => sums.slice(at + row, at + row + 3))
      const [spread, moved] = [rows(6), rows(15)]
      const turned = solve(spread, moved)
      const first = this.axes[0]
      const order = [first, (first + 1) % 3, (first + 2) % 3]
      const axes: number[][] = [[], [], []]
      const unit = (values: number[]) => {
        const size = Math.hypot(...values) || 1
        return values.map((value) => value / size)
      }
      const x = unit(turned[order[0]])
      const lean = turned[order[1]].reduce((sum, value, k) => sum + value * x[k], 0)
      const y = unit(turned[order[1]].map((value, k) => value - lean * x[k]))
      axes[order[0]] = x
      axes[order[1]] = y
      axes[order[2]] = [x[1] * y[2] - x[2] * y[1], x[2] * y[0] - x[0] * y[2], x[0] * y[1] - x[1] * y[0]]
      const shift = to.map((value, k) => value - axes.reduce((sum, axis, a) => sum + axis[k] * from[a], 0))
      this.halves[which].set([...axes[0], 0, ...axes[1], 0, ...axes[2], 0, ...shift, 1])
    }
  }

  /** Puts every point exactly where the smooth surface shows it, and repairs all bonds away from the crack. */
  settle(state: Block, bonds: Block) {
    const mould = this.machine.floats(this.mould)
    mould.set(this.stations.subarray(0, STATIONS * 12))
    this.halves.forEach((half, which) => mould.set(half, STATIONS * 12 + which * 16))
    this.machine.call("body_settle", state, this.places, this.points, this.mould, bonds, this.list, this.form.long, STATIONS)
    this.open = 1
  }
}
