import type { Block, Kernel } from "../engine/kernel"
import { METALS, softening, springing } from "./alloys.ts"
import { Body, CUP, FLAT, GLASS, SLANT, TIRED, TORN, type Form } from "./body.ts"

export type Machine = Pick<Kernel, "reserve" | "call" | "floats" | "words">

const POINTS = 5000
const BONDS = 38000
const TOOLS = 4
/** How far a crack gets through a bar that hangs together. */
const HINGE = 0.5
/** How much more a neck narrows than the grid of points can show. */
const NARROW = 0.5
const SHARDS = 70
const PIECES = 48
/** Gravity in units per second squared on screen, about 160 times weaker than real because time runs slower. */
const GRAVITY = 60
const FIRM = 0.12
/** Yield stretch of a bond for aged 6061, and the stress in MPa that one unit of load per area stands for. */
const YIELD = 0.022
export const SCALE = 24000

export const TESTS = ["Pull", "Crush", "Bend", "Twist", "Dent", "Impact", "Fatigue"]
export const [PULL, CRUSH, BEND, TWIST, DENT, IMPACT, FATIGUE] = [0, 1, 2, 3, 4, 5, 6]
const SHAPE = [0, 1, 2, 0, 4, 3, 0]
const PULL_AREA = Math.PI * 3.25 ** 2
const CRUSH_AREA = Math.PI * 6.3 ** 2
const GAUGE = 24
const FORMS: Form[] = [
  { long: 21, bar: false, size: [3.3, 3.3] }, { long: 8, bar: false, size: [6.3, 6.3] }, { long: 21, bar: true, size: [2.9, 3.6] },
  { long: 21, bar: false, size: [3.3, 3.3] }, { long: 4.3, bar: false, size: [10.5, 10.5] }, { long: 18, bar: true, size: [3.6, 3.6] },
  { long: 21, bar: false, size: [3.3, 3.3] },
]
/** Ticks that a crack needs to cross each specimen. Glass always breaks at once. */
const SPLITTING = [9, 1, 26, 44, 1, 30, 60]
/** The points keep this distance from a tool, so tools are shown this much closer. */
const GAP = 0.45
/** Height of the floor in every test. */
export const FLOOR = [-25.7, -10.6, -17, -25.7, -6.85, -14, -25.7]

/** Furthest movement in units (or radians for the twist) and movement in each step. One unit is one millimetre. */
const TRAVEL = [11, 3.8, 13, 7, 3, 16, 1]
const PACE = [0.0016, 0.0016, 0.0028, 0.0014, 0.0014, 0.11, 0.0022]
export const AXES = [
  ["Stress, MPa", "Stretch, %"], ["Stress, MPa", "Squeeze, %"], ["Load, kN", "Travel, mm"], ["Torque, N·m", "Angle, °"],
  ["Load, kN", "Depth, mm"], ["Load, kN", "Travel, mm"], ["Stress, MPa", "Stretch, %"],
]

/** Runs one specimen through one test. Holds everything except the drawing. */
export class Rig {
  private state: Block
  private speed: Block
  private force: Block
  private pairs: Block
  private bonds: Block
  private counts: Block
  private toolbox: Block
  private out: Block
  private law: Block
  private home: Block
  private parent: Block
  private local: Block
  private bodies: Block
  private torn = 0
  private shards = new Float32Array(SHARDS * 7)
  /** Extra distance that the upper grip moves after a break, so that the gap can be seen. */
  private apart = 0
  /** The smooth shape of the specimen. */
  body: Body
  /** Horizontal value of the curve at the moment the specimen gave way. */
  gave = 0
  /** Number of glass splinters and of separate pieces. */
  chips = 0
  pieces = 0
  /** Speed of the hardest knock of a piece in the last step. */
  knock = 0
  count = 0
  made = 0
  test = 0
  metal = 0
  travel = 0
  ticks = 0
  load = 0
  peak = 0
  broken = 0
  cycles = 0
  energy = 0
  /** The highest temperature that the specimen has had. */
  hottest = 20
  failed = false
  finished = false
  private way = 1
  private swing = 0
  private turned = 0
  private drop = 0

  private machine: Machine

  constructor(machine: Machine) {
    this.machine = machine
    this.state = machine.reserve(POINTS * 8)
    this.speed = machine.reserve(POINTS * 4)
    this.force = machine.reserve(POINTS * 4)
    this.pairs = machine.reserve(BONDS)
    this.bonds = machine.reserve(BONDS * 4)
    this.counts = machine.reserve(8)
    this.home = machine.reserve(POINTS * 8)
    this.body = new Body(machine)
    this.parent = machine.reserve(POINTS)
    this.local = machine.reserve(POINTS * 4)
    this.bodies = machine.reserve(PIECES * 24)
    this.toolbox = machine.reserve(TOOLS * 8)
    this.out = machine.reserve(8)
    this.law = machine.reserve(6)
  }

  begin(test: number, metal: number) {
    const { machine } = this
    machine.floats(this.state).fill(0)
    machine.call("lab_build", SHAPE[test], this.state, this.speed, this.pairs, this.bonds, this.counts)
    ;[this.count, this.made] = machine.words(this.counts)
    machine.floats(this.home).fill(1)
    Object.assign(this, { pieces: 0, chips: 0, knock: 0, torn: 0, gave: 0, apart: 0 })
    Object.assign(this, { test, metal, travel: 0, ticks: 0, load: 0, peak: 0, broken: 0, cycles: 0, energy: 0, hottest: 20, failed: false, finished: false, way: 1, turned: 0, swing: 0 })
    this.drop = PACE[IMPACT]
    this.place(0)
    this.struck = null
    this.body.begin(FORMS[test], machine.floats(this.state, this.count * 8), this.count)
    if (FORMS[test].bar) this.body.aim(0, this.style, this.links)
  }

  private get whole() {
    return { at: this.state.at, count: this.count * 8 }
  }

  private get joints() {
    return [{ at: this.pairs.at, count: this.made }, { at: this.bonds.at, count: this.made * 4 }] as const
  }

  private get links() {
    return this.machine.words(this.pairs, this.made)
  }

  private get ties() {
    return this.machine.floats(this.bonds, this.made * 4)
  }

  private get glass() {
    return METALS[this.metal].snap === 0
  }

  /** Soft metals neck into a cup and a cone. Strong 7075 and magnesium shear off at a slant. */
  private get style() {
    if (this.glass) return GLASS
    if (FORMS[this.test].bar) return TORN
    if (this.test === TWIST) return FLAT
    if (this.test === FATIGUE) return TIRED
    return /7075|Mg/.test(METALS[this.metal].name) ? SLANT : CUP
  }

  /** Works out the smooth shape for the next picture. */
  wrap() {
    const points = this.machine.floats(this.state, this.count * 8)
    this.body.follow(points, this.test === PULL && !this.glass ? NARROW : 0)
    if (this.test === IMPACT) this.body.straighten()
    this.body.carry(points)
    this.fold()
  }

  /** Bends the bar as far as the nose has come down, because the points of the simulation give way too much under it. */
  private fold() {
    if (!FORMS[this.test].bar || this.pieces) return
    const tools = this.shown
    this.body.fold(tools[2] - tools[4], tools[4], [tools[17], tools[18] + tools[20]], this.test === IMPACT ? 0.3 : 0.12, this.test === IMPACT ? 3 : 5)
  }

  /** Splinters of glass: place and size. */
  get loose() {
    const out = new Float32Array(this.chips * 4)
    for (let i = 0; i < this.chips; i++) out.set([this.shards[i * 7], this.shards[i * 7 + 1], this.shards[i * 7 + 2], this.shards[i * 7 + 6]], i * 4)
    return out
  }

  private scatter() {
    const { body, test } = this
    const middle = [0, 1, 2].map((k) => (body.halves[0][12 + k] + body.halves[1][12 + k]) / 2)
    for (let i = 0; i < SHARDS; i++) {
      const [a, b, c, d, e, f] = Array.from({ length: 6 }, () => Math.random() * 2 - 1)
      const spot = FORMS[test].bar ? [body.cut + a * 0.5, b * 3, c * 3] : [b * 2.6, body.cut + a * 0.5 + this.travel / 2, c * 2.6]
      this.shards.set([...spot.map((value, k) => value + (k === 1 ? middle[k] * 0.5 : 0)), d * 13 + spot[0] * 2, e * 9 + 5, f * 13 + spot[2] * 2, 0.07 + 0.2 * Math.random() ** 3], i * 7)
    }
    this.chips = SHARDS
  }

  private fall(dt: number) {
    const { shards } = this
    const level = FLOOR[this.test]
    for (let at = 0; at < this.chips * 7; at += 7) {
      shards[at + 4] -= GRAVITY * dt
      for (let k = 0; k < 3; k++) shards[at + k] += shards[at + 3 + k] * dt
      if (shards[at + 1] > level + shards[at + 6]) continue
      shards[at + 1] = level + shards[at + 6]
      shards[at + 4] = shards[at + 4] < -5 ? shards[at + 4] * -0.3 : 0
      shards[at + 3] *= 0.75
      shards[at + 5] *= 0.75
    }
  }

  get points() {
    return this.machine.floats(this.state)
  }

  get tools() {
    return this.machine.floats(this.toolbox)
  }

  get limit() {
    return this.machine.floats(this.law)[1]
  }

  get furthest() {
    return TRAVEL[this.test]
  }

  get grip() {
    return this.apart + (this.test === PULL ? this.travel : this.test === FATIGUE ? this.swing : 0)
  }

  get angle() {
    return this.turned
  }

  private place(speed: number) {
    const { test, travel } = this
    const tools = this.tools
    tools.fill(0)
    if (test === CRUSH) tools.set([3, 0, 8.55 - travel, 0, 11, 0, -speed, 0, 4, 0, -8.5, 0, 11, 0, 0, 0])
    if (test === BEND) tools.set([1, 0, 6.35 - travel, 0, 3, 0, -speed, 0, 1, -15, -5.3, 0, 2, 0, 0, 0, 1, 15, -5.3, 0, 2, 0, 0, 0])
    if (test === DENT) tools.set([2, 0, 9.8 - travel, 0, 5, 0, -speed, 0, 4, 0, -4.75, 0, 13, 0, 0, 0])
    if (test === IMPACT) tools.set([1, 0, 9 - travel, 0, 2.2, 0, -speed, 0, 1, -13, -5.75, 0, 1.7, 0, 0, 0, 1, 13, -5.75, 0, 1.7, 0, 0, 0])
    if (this.pieces) tools.set(this.shown)
  }

  /** The tools where they touch the surface. The simulation keeps the points themselves a little away from them. */
  get shown() {
    const tools = this.tools.slice()
    for (let i = 0; i < TOOLS; i++) {
      const kind = tools[i * 8]
      if (kind) tools[i * 8 + 1 + 1] += kind === 4 || (kind === 1 && i > 0) ? GAP : -GAP
    }
    return tools
  }

  /** The nose when the crack began: its place, its radius and a mark for the surface shader. */
  struck: number[] | null = null

  /** Whether the specimen has given way but still hangs together. */
  private get tearing() {
    return this.failed && !this.pieces && !this.tough && this.test !== CRUSH && this.test !== DENT
  }

  /** Whether the bar stays in one piece: it cracks on the stretched side and hangs together at the other. */
  private get tough() {
    return !this.glass && (this.test === BEND || (this.test === IMPACT && METALS[this.metal].stretch > 20))
  }

  /** The most damaged height of a twisted or tired bar. */
  private weakest() {
    const pairs = this.links
    const bonds = this.ties
    const layer = Math.SQRT1_2
    const damage = new Array<number>(40).fill(0)
    for (let n = 0; n < this.made; n++) {
      const at = Math.floor((this.body.rest(pairs[n] & 0xffff)[0] + this.body.rest(pairs[n] >>> 16)[0]) / 2 / layer) + 20
      if (Math.abs(at - 20) < 12) damage[at] += bonds[n * 4 + 1] >= 1000 ? 5 : bonds[n * 4 + 1]
    }
    return (damage.indexOf(Math.max(...damage)) - 19.5) * layer
  }

  /** Starts a crack, lets it grow and splits the specimen once the crack has crossed it. */
  private rip(rate: number) {
    const { body, test, machine } = this
    if (test === CRUSH || test === DENT || this.pieces) return
    const bar = FORMS[test].bar
    const points = machine.floats(this.state, this.count * 8)
    const natural = bar ? body.weakened(this.ties) : 0
    if (this.glass && natural > 0.05) this.failed = true
    if (!this.failed && !(test === IMPACT && natural > 0.05)) return
    if (this.failed && !this.torn) this.gave = this.reach
    if (!body.cracked) {
      this.wrap()
      if (!bar) body.aim(test === PULL && !this.glass ? body.thinnest : this.weakest(), this.style, this.links)
      body.crack(points)
      const nose = this.shown
      this.struck = bar ? [nose[1], nose[2], nose[4], 1] : null
    }
    if (this.failed) this.torn++
    const grown = this.torn / (this.glass ? 2 : SPLITTING[test])
    const most = this.tough ? HINGE : 1
    if (body.open < most) body.grow(Math.min(most, Math.max(grown, natural * 1.15)), this.links, this.ties)
    body.carry(points)
    this.fold()
    if (body.open < 1) return
    body.settle(points, this.ties)
    this.pieces = machine.call("pieces_split", this.whole, this.speed, ...this.joints, this.parent, this.local, this.bodies, rate)
    this.failed = true
    if (this.glass) this.scatter()
  }

  /** Crushing gets extra hardening, because a regular crystal of points weakens as it flattens. */
  private obey(celsius: number) {
    const metal = METALS[this.metal]
    const glass = metal.snap === 0
    this.hottest = Math.max(this.hottest, celsius)
    const soft = softening(metal, celsius, this.hottest)
    const spring = springing(metal, celsius)
    const stiff = (FIRM * metal.stiffness * spring) / 69
    const hold = ((YIELD * metal.yield) / 276) * soft * (69 / metal.stiffness / spring)
    const crushed = this.test === CRUSH || this.test === DENT ? 12 : this.test === BEND ? 1.8 : 1
    const long = glass ? 1 : 1 + 0.9 * (1 - soft)
    this.machine.floats(this.law).set([
      stiff, glass ? hold * 4 : hold, metal.harden + (this.test === CRUSH && !glass ? 1.2 : 0), metal.wear * long * crushed, glass ? hold * 2.2 : metal.snap * long * crushed, 0.06,
    ])
  }

  /** Advances the test by `steps`. `goal` is the wanted travel in hand control, or null to run by itself. */
  step(steps: number, celsius: number, goal: number | null) {
    const { machine, test } = this
    const rate = test === IMPACT ? 60 : 300
    this.knock = 0
    this.obey(celsius)
    const pace = PACE[test] * Math.min(1, (this.ticks + 8) / 60)
    this.ticks++
    let move = pace
    if (test === IMPACT) move = this.travel < TRAVEL[IMPACT] ? this.drop : 0
    else if (test === FATIGUE) {
      const reach = Math.max(0.35, GAUGE * YIELD * (METALS[this.metal].yield / 276) * (69 / METALS[this.metal].stiffness) * 1.15)
      if (this.swing > reach) this.way = -1
      if (this.swing < -reach) {
        if (this.way < 0) this.cycles++
        this.way = 1
      }
      move = this.failed ? pace : pace * this.way
    } else if (goal !== null) move = Math.max(-pace * 1.6, Math.min(pace * 1.6, (goal - this.travel) / steps))
    else if (this.travel >= TRAVEL[test] && !this.tearing) move = 0
    if (this.finished && test !== IMPACT && goal === null) move = 0
    if (this.pieces && test !== IMPACT && test !== BEND) {
      move = 0
      if (this.apart < 4.5) this.apart += pace * steps * 2
    }
    if (test === FATIGUE) this.swing += move * steps
    else this.travel = Math.max(0, this.travel + move * steps)
    if (test === TWIST) this.turned = this.travel
    this.place(move)
    const lift = test === PULL || test === FATIGUE ? move : 0
    const turn = test === TWIST ? move : 0
    const state = this.whole
    if (this.pieces) {
      const tools = this.tools
      for (let i = 0; i < TOOLS; i++) for (let k = 5; k < 8; k++) tools[i * 8 + k] *= rate
      const parts = Math.max(1, Math.round((steps / rate) * 120))
      for (let i = 0; i < parts; i++)
        this.knock = Math.max(this.knock, machine.call("pieces_step", state, this.speed, this.local, this.bodies, this.home, this.toolbox, FLOOR[test], GRAVITY, (this.apart < 4.5 ? pace * 2 : 0) * rate, steps / rate / parts))
      this.fall(steps / rate)
      this.load *= 0.8
      this.finished = true
      return
    }
    machine.call(
      "lab_step", state, this.speed, this.force, ...this.joints,
      this.toolbox, this.out, this.law, lift, turn, test === IMPACT ? 0.00004 : 0, steps,
    )
    const out = machine.floats(this.out)
    this.broken = out[2]
    const raw = test === PULL || test === FATIGUE ? (out[0] / PULL_AREA) * SCALE
      : test === CRUSH ? (out[4] / CRUSH_AREA) * SCALE
      : test === TWIST ? (out[1] * SCALE) / 1000
      : (out[4] * SCALE) / 1000
    this.load += (raw - this.load) * (test === IMPACT ? 0.4 : test === CRUSH ? 0.05 : 0.14)
    this.peak = Math.max(this.peak, Math.abs(this.load))
    if (test === IMPACT) {
      this.drop = Math.max(0, this.drop - (out[4] * steps) / 1500)
      this.energy = 1 - (this.drop / PACE[IMPACT]) ** 2
      this.finished = this.travel >= TRAVEL[IMPACT] || this.drop < 0.002
      this.failed ||= this.broken > 400
      this.rip(rate)
      return
    }
    if (test !== CRUSH && test !== DENT && !this.finished && this.peak > 0 && this.broken > 60 && Math.abs(this.load) < this.peak * 0.22) {
      if (test !== FATIGUE || this.ticks % 20 === 0) this.failed = true
    }
    if ((this.failed && !this.tearing) || (test !== FATIGUE && this.travel >= TRAVEL[test] && !this.tearing) || this.cycles >= 40) this.finished = true
    this.rip(rate)
  }

  /** The force on the machine in kN, or the torque in N·m. */
  get measured() {
    return this.test === PULL || this.test === FATIGUE ? (this.load * PULL_AREA) / 1000 : this.test === CRUSH ? (this.load * CRUSH_AREA) / 1000 : this.load
  }

  /** The horizontal value of the curve. */
  get reach() {
    const { test } = this
    if (test === PULL) return (this.travel / GAUGE) * 100
    if (test === FATIGUE) return (this.swing / GAUGE) * 100
    if (test === CRUSH) return (Math.max(0, this.travel) / 16.1) * 100
    if (test === TWIST) return (this.travel * 180) / Math.PI
    return this.travel
  }

  /** The point of the specimen that a ray meets first. */
  aimed(eye: readonly number[], ray: readonly number[]) {
    const { points } = this
    let [found, first] = [-1, Infinity]
    for (let i = 0; i < this.count; i++) {
      const away = [0, 1, 2].map((k) => points[i * 8 + k] - eye[k])
      const along = away[0] * ray[0] + away[1] * ray[1] + away[2] * ray[2]
      const aside = away[0] ** 2 + away[1] ** 2 + away[2] ** 2 - along * along
      if (aside < 0.8 && along + aside < first) [found, first] = [i, along + aside]
    }
    return found
  }

  /** Strikes the specimen along a ray. */
  hit(eye: readonly number[], ray: readonly number[]) {
    const state = this.whole
    if (this.pieces) return this.machine.call("pieces_knock", state, this.speed, this.local, this.bodies, eye[0], eye[1], eye[2], ray[0], ray[1], ray[2], 22)
    return this.machine.call("lab_hit", state, this.speed, eye[0], eye[1], eye[2], ray[0], ray[1], ray[2], 0.3, 1.7)
  }
}
