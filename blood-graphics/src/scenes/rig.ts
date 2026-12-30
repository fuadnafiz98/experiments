import type { Block, Kernel } from "../engine/kernel"
import { METALS, softening } from "./alloys.ts"

export type Machine = Pick<Kernel, "reserve" | "call" | "floats" | "words">

const POINTS = 5000
const BONDS = 38000
const TOOLS = 4
const PLACES = 61 ** 3
const CELLS = 24000
const FACES = 60000
const CORNERS = 48000
const CHIPS = 2000
const PIECES = 48
/** Gravity in units per second squared on screen, about 160 times weaker than real because time runs slower. */
const GRAVITY = 60
/** Values for each corner of the surface. */
export const CORNER = 16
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
  private frame: Block
  private sums: Block
  private grid: Block
  private cubes: Block
  private faces: Block
  private alive: Block
  private skin: Block
  private crumbs: Block
  private parent: Block
  private local: Block
  private bodies: Block
  private sides = 0
  private seen = 0
  private tear = 1
  private torn = 0
  private cut = 0
  /** Horizontal value of the curve at the moment the specimen gave way. */
  gave = 0
  /** Number of corners of the surface, of loose chips and of separate pieces. */
  corners = 0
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
    this.frame = machine.reserve(POINTS * 9)
    this.sums = machine.reserve(POINTS * 15)
    this.grid = machine.reserve(PLACES)
    this.cubes = machine.reserve(PLACES)
    this.faces = machine.reserve(FACES * 6)
    this.alive = machine.reserve(CELLS)
    this.skin = machine.reserve(CORNERS * CORNER)
    this.crumbs = machine.reserve(CHIPS * 4)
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
    machine.call("skin_build", SHAPE[test], this.whole, this.home, this.frame, this.grid, this.cubes, this.faces, this.alive, this.counts)
    this.sides = machine.words(this.counts)[2]
    Object.assign(this, { pieces: 0, knock: 0, seen: 0, tear: 1, torn: 0, gave: 0 })
    Object.assign(this, { test, metal, travel: 0, ticks: 0, load: 0, peak: 0, broken: 0, cycles: 0, energy: 0, failed: false, finished: false, way: 1, turned: 0, swing: 0 })
    this.drop = PACE[IMPACT]
    this.place(0)
    this.wrap()
  }

  private get whole() {
    return { at: this.state.at, count: this.count * 8 }
  }

  private get joints() {
    return [{ at: this.pairs.at, count: this.made }, { at: this.bonds.at, count: this.made * 4 }] as const
  }

  /** Works out the surface of the specimen and its loose chips. */
  wrap() {
    const { machine } = this
    this.corners = machine.call(
      "skin_wrap", SHAPE[this.test], this.whole, this.home, this.frame, this.sums, ...this.joints, this.grid, this.cubes,
      { at: this.faces.at, count: this.sides * 6 }, this.alive, this.skin, this.crumbs, this.counts,
    )
    this.chips = machine.words(this.counts)[4]
  }

  get surface() {
    return this.machine.floats(this.skin, this.corners * CORNER)
  }

  get loose() {
    return this.machine.floats(this.crumbs, this.chips * 4)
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
    return this.test === PULL ? this.travel : this.test === FATIGUE ? this.swing : 0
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
  }

  /** Whether the metal has given way but its last threads still hold. They tear quickly, because they carry the whole load. */
  private get tearing() {
    return this.failed && !this.pieces && this.torn < 200 && this.test !== CRUSH && this.test !== DENT
  }

  /** Lets a flat crack grow from the surface to the middle at the most damaged height, as in twisted and tired bars. */
  private crack() {
    const pairs = this.machine.words(this.pairs, this.made)
    const bonds = this.machine.floats(this.bonds, this.made * 4)
    const home = this.machine.floats(this.home)
    const layer = Math.SQRT1_2
    if (this.torn === 1) {
      const damage = new Array<number>(40).fill(0)
      for (let n = 0; n < this.made; n++) {
        const low = home[(pairs[n] & 0xffff) * 8 + 1]
        const high = home[(pairs[n] >>> 16) * 8 + 1]
        const at = Math.floor((low + high) / 2 / layer) + 20
        if (Math.abs(at - 20) < 14) damage[at] += bonds[n * 4 + 1] >= 1000 ? 5 : bonds[n * 4 + 1]
      }
      this.cut = (damage.indexOf(Math.max(...damage)) - 19.5) * layer
    }
    const whole = 3.6 * (1 - this.torn / 40)
    for (let n = 0; n < this.made; n++) {
      const a = (pairs[n] & 0xffff) * 8
      const b = (pairs[n] >>> 16) * 8
      if ((home[a + 1] - this.cut) * (home[b + 1] - this.cut) < 0 && Math.hypot(home[a] + home[b], home[a + 2] + home[b + 2]) / 2 >= whole) bonds[n * 4 + 1] = 1000
    }
  }

  /** Crushing gets extra hardening, because a regular crystal of points weakens as it flattens. */
  private obey(celsius: number) {
    const metal = METALS[this.metal]
    const glass = metal.snap === 0
    const soft = glass ? 1 : softening(celsius)
    const stiff = (FIRM * metal.stiffness) / 69
    const hold = ((YIELD * metal.yield) / 276) * soft * (69 / metal.stiffness)
    const crushed = this.test === CRUSH || this.test === DENT ? 12 : this.test === BEND ? 1.8 : 1
    if (this.tearing) {
      if (!this.torn++) this.gave = this.reach
      if (this.test === TWIST || this.test === FATIGUE) this.crack()
      else this.tear = Math.max(0.3, this.tear * 0.93)
    }
    const long = glass ? 1 : 1 + 0.9 * (1 - soft)
    this.machine.floats(this.law).set([
      stiff, glass ? hold * 4 : hold, metal.harden + (this.test === CRUSH && !glass ? 1.2 : 0), metal.wear * long * crushed * this.tear, (glass ? hold * 2.2 : metal.snap * long * crushed) * this.tear, 0.06,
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
    if (this.pieces && test === TWIST) move = 0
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
        this.knock = Math.max(this.knock, machine.call("pieces_step", state, this.speed, this.local, this.bodies, this.home, this.toolbox, FLOOR[test], GRAVITY, lift * rate, steps / rate / parts))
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
    if (this.broken > 60 && this.broken !== this.seen && test !== CRUSH && test !== DENT && (this.failed || test === BEND || test === IMPACT)) {
      this.seen = this.broken
      this.pieces = machine.call("pieces_split", state, this.speed, ...this.joints, this.parent, this.local, this.bodies, rate)
      if (this.pieces) this.failed = true
    }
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
      return
    }
    if (test !== CRUSH && test !== DENT && !this.finished && this.peak > 0 && this.broken > 60 && Math.abs(this.load) < this.peak * 0.22) {
      if (test !== FATIGUE || this.ticks % 20 === 0) this.failed = true
    }
    if ((this.failed && !this.tearing) || (test !== FATIGUE && this.travel >= TRAVEL[test] && !this.tearing) || this.cycles >= 40) this.finished = true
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

  /** Strikes the specimen along a ray. */
  hit(eye: readonly number[], ray: readonly number[]) {
    const state = this.whole
    if (this.pieces) return this.machine.call("pieces_knock", state, this.speed, this.local, this.bodies, eye[0], eye[1], eye[2], ray[0], ray[1], ray[2], 22)
    return this.machine.call("lab_hit", state, this.speed, eye[0], eye[1], eye[2], ray[0], ray[1], ray[2], 0.3, 1.7)
  }
}
