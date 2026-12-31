import type { View } from "../engine/camera"
import type { Device, Program } from "../engine/gl"
import type { Block, Kernel } from "../engine/kernel"
import type { Look } from "../engine/light"
import { clamp, multiply, type Vec3 } from "../engine/math"
import { MOST, numbers, STOCKS, type Numbers } from "./cutting"
import { FRAME_VERTEX, TOOL_FRAGMENT, TOOL_SHADOW } from "./lab"
import type { Frame, Scene } from "./scene"
import { Shop } from "./shop"
import { AROUND, BAR_FRAGMENT, BAR_SHADOW, BAR_VERTEX, CURL_FRAGMENT, CURL_VERTEX, CUTS, RINGS, WALL_FRAGMENT, WALL_SHADOW, WALL_VERTEX } from "./turnmetal"
import { base, chuck, column, disc, head, jaw, nose, ram, right, saddle, smallChuck, tool, UNIT } from "./turnparts"
import { across, along, BAR, DISC, DRILL, FACE, FAR, GAUGE, GROOVE, INSIDE, LOOSE, MILL, NONE, PARK, pivotOf, plan, POCKET, starts, STEPS, THREAD, tipOf, TOOLS, TURN, type Move, type Point, type Pose } from "./turnplan"

/** The middle of the machine stands over the middle of the floor. */
const HOME: Vec3 = [-33, 0, 8]
const FLOOR = -28.4
const REACH = 88
const HAND = STEPS.length
const CURLS = 170
const SPARKS = 60
/** Turns a second at which a spindle is drawn at most, so that its jaws never seem to stand still. */
const SEEN = 4.4
const TURN_AROUND = Math.PI * 2
/** Tools for cutting by hand. */
const BY_HAND = [TURN, GROOVE, DRILL]

const world = (x: number, y: number, z: number): Vec3 => [x * UNIT + HOME[0], y * UNIT + HOME[1], z * UNIT + HOME[2]]
const view = (yaw: number, pitch: number, distance: number, target: Vec3, spread: number): View => ({ yaw, pitch, distance, target: [target[0] + HOME[0], target[1] + HOME[1], target[2] + HOME[2]], spread })
const WHOLE = view(0.5, 0.27, 205, [32, 18, -8], 1.2)
const VIEWS = [
  view(0.5, 0.42, 58, [13, 1.5, 0], 0.95), view(0.55, 0.4, 48, [14, 1.5, 0], 0.95), view(0.4, 0.36, 40, [18, 1.5, 0], 0.95), view(0.5, 0.4, 56, [24, 1, 0], 1),
  view(0.5, 0.48, 46, [11, 2, 0], 0.95), view(0.12, 0.26, 42, [13, 2.6, 0], 0.95), view(0.28, 0.32, 66, [11, 1, 0], 1), view(-0.6, 0.36, 52, [64, 1, 0], 0.95),
]
const DONE = view(-0.42, 0.34, 46, [64, 0, 0], 0.95)
const CHANGE = view(0.6, 0.16, 92, [4, 42, -4], 0.8)
const BY_HAND_VIEW = view(0.3, 0.34, 64, [12, 2, 0], 1)

/** The turn that does `first` and then `then`, both as an axis times an angle. */
function joined(then: number[], first: number[]) {
  const [[p, a], [q, b]] = [then, first].map((v): [number[], number] => {
    const size = Math.hypot(...v) || 1e-9
    return [v.map((x) => (x / size) * Math.sin(size / 2)), Math.cos(size / 2)]
  })
  const w = a * b - p[0] * q[0] - p[1] * q[1] - p[2] * q[2]
  const v = [0, 1, 2].map((k) => a * q[k] + b * p[k] + p[(k + 1) % 3] * q[(k + 2) % 3] - p[(k + 2) % 3] * q[(k + 1) % 3])
  const size = Math.hypot(...v) || 1e-9
  return v.map((x) => (x / size) * 2 * Math.atan2(size, w))
}

type Curl = { p: number[]; v: number[]; turn: number[]; spin: number[]; wide: number; radius: number; long: number; wind: number; thick: number; heat: number; age: number; life: number }
type Cut = { o: number[]; a: number[]; t: number[] }
type Saved = { bar: Float32Array; cuts: Cut[]; thread: number[]; parted: boolean }

/** A machine that turns, mills and drills a bar into a shaft, then holds it by its other end to finish the back. */
export class Maker implements Scene {
  orbit = { yaw: WHOLE.yaw, pitch: WHOLE.pitch, distance: WHOLE.distance, nearest: 22, farthest: 330, low: 0.04, high: 1.45, drift: 0, fov: 0.55, spread: WHOLE.spread, target: WHOLE.target }
  surfaces = true
  bloom = 0.12
  grab = false
  programs: Program[]
  private bar: Block
  private rings: Block
  private texture: WebGLTexture
  private lines: WebGLTexture
  private grids: { buffer: WebGLBuffer; count: number }[] = []
  private wall!: { buffer: WebGLBuffer; count: number }
  private shop: Shop
  private frames: Program
  private frameShadow: Program
  private body: Program
  private bodyShadow: Program
  private walls: Program
  private wallShadow: Program
  private curl: Program
  private ribbons: ReturnType<Device["stream"]>
  private sparks: ReturnType<Device["stream"]>

  private moves: Move[] = []
  private saved: Saved[] = []
  private first: number[] = []
  private n = 0
  private t = 0
  private step = 0
  private told = -1
  private mistake = NONE
  private rate = 1
  private stale = true
  private cuts: Cut[] = []
  /** The cut that the tool makes now. */
  private open: Cut | null = null
  private thread = [99, 0, 0]
  private parted = false
  private pose: Pose = { pivot: PARK, tilt: 0 }
  private w = FAR
  private tool = TURN
  private angles = [0, 0]
  private speeds = [0, 0]
  private toolAngle = 0
  private toolSpeed = 0
  private disc = 0
  private grips = [0, 8]
  private gone = 0
  private count: Numbers = { turns: 0, feed: 0, force: 0, power: 0, rough: 0, wide: 0, thick: 0, hot: 0, limit: MOST.power }
  private power = 0
  private force = 0
  private heat = 0
  private shown = { turns: 0, feed: 0 }
  private past: number[][] = []
  private wait = 0
  private curls: Curl[] = []
  private hot: Curl[] = []
  private growing: Curl | null = null
  private chip = 0
  private crashed = ""
  private broken = false
  private shake = 0
  private hit: Vec3 = [0, 0, 0]
  private ended = 0
  private opened = 0
  private hand = { tool: TURN, tip: [-12, 46] as number[], angle: 0, down: false, full: false }
  private mark: { text: string; at: Vec3; age: number } | null = null

  constructor(private device: Device, private kernel: Kernel) {
    const { gl } = device
    this.frames = device.program(FRAME_VERTEX, TOOL_FRAGMENT)
    this.frameShadow = device.program(FRAME_VERTEX, TOOL_SHADOW)
    this.body = device.program(BAR_VERTEX, BAR_FRAGMENT)
    this.bodyShadow = device.program(BAR_VERTEX, BAR_SHADOW)
    this.walls = device.program(WALL_VERTEX, WALL_FRAGMENT)
    this.wallShadow = device.program(WALL_VERTEX, WALL_SHADOW)
    this.curl = device.program(CURL_VERTEX, CURL_FRAGMENT)
    this.programs = [this.frames, this.frameShadow, this.body, this.bodyShadow, this.walls, this.wallShadow, this.curl]
    this.shop = new Shop(device)
    this.bar = kernel.reserve(8192)
    this.rings = kernel.reserve(RINGS * 2)
    this.texture = device.texture(4096, 2, gl.R32F, gl.NEAREST)
    this.lines = device.texture(RINGS, 1, gl.RG32F, gl.NEAREST)
    this.ribbons = device.stream([4, 4, 4], 1)
    this.sparks = device.stream([4, 4, 4], 1)
  }

  private build() {
    const { device } = this
    const { gl } = device
    const list = (order: number[]) => {
      const buffer = gl.createBuffer()!
      device.bare()
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, buffer)
      gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, new Uint16Array(order), gl.STATIC_DRAW)
      return { buffer, count: order.length }
    }
    this.grids = [1, 2].map((by) => {
      const order: number[] = []
      for (let j = 1; j < RINGS; j++)
        for (let k = 0; k < AROUND; k += by) {
          const [a, b] = [(j - 1) * (AROUND + 1) + k, j * (AROUND + 1) + k]
          order.push(a, b, a + by, a + by, b, b + by)
        }
      return list(order)
    })
    const order: number[] = []
    for (const row of [0, 2])
      for (let i = 0; i < 50; i++) {
        const [a, b] = [row * 50 + i, row * 50 + ((i + 1) % 50)]
        order.push(a, a + 50, b, b, a + 50, b + 50)
      }
    this.wall = list(order)
    this.prepare()
  }

  /** Runs the whole plan once without drawing it and keeps how the bar looks when each step begins. */
  private prepare() {
    this.fresh()
    this.moves = plan()
    this.first = starts(this.moves)
    this.saved = []
    this.moves.forEach((move, n) => {
      if (this.first.includes(n)) this.saved.push(this.keep())
      this.apply(move, 0, move.time)
    })
  }

  private keep(): Saved {
    return { bar: this.kernel.floats(this.bar).slice(), cuts: this.cuts.map((cut) => ({ ...cut, t: [...cut.t], o: [...cut.o] })), thread: [...this.thread], parted: this.parted }
  }

  private fresh() {
    this.kernel.call("turning_fresh", this.bar, BAR.radius, BAR.front, BAR.back)
    Object.assign(this, { cuts: [], open: null, thread: [99, 0, 0], parted: false, stale: true, gone: 0 })
  }

  ahead() {
    const models: [string, () => number[]][] = [
      ["base", base], ["right", right], ["column", column], ["saddle", saddle], ["ram", ram], ["head", head], ["nose", nose], ["disc", disc],
      ["chuck", chuck], ["small", smallChuck], ["jaw chuck", jaw(38)], ["jaw small", jaw(34)],
      ...TOOLS.map((_, kind): [string, () => number[]] => [`tool ${kind}`, () => tool(kind)]),
    ]
    return models.some(([name, make]) => this.shop.store(name, make))
  }

  enter() {
    if (!this.grids.length) this.build()
  }

  /** Sets the machine to the start of a step. */
  private begin(step: number, mistake = NONE) {
    this.step = step
    this.mistake = mistake
    this.crashed = ""
    this.broken = false
    this.ended = 0
    this.rate = 1
    this.growing = null
    this.curls = []
    this.hot = []
    this.past = []
    this.power = this.force = this.heat = 0
    if (step === HAND) {
      this.fresh()
      this.hand = { ...this.hand, tip: [-12, 46], angle: 0, down: false, full: false }
      this.grips = [0, 8]
      this.w = FAR
      return
    }
    const { bar, cuts, thread, parted } = this.saved[step]
    this.kernel.floats(this.bar).set(bar)
    Object.assign(this, { cuts: cuts.map((cut) => ({ ...cut })), thread: [...thread], parted, open: null, stale: true })
    this.moves = plan(mistake)
    this.n = this.moves.findIndex((move) => move.step === step)
    this.t = 0
    const move = this.moves[this.n]
    this.tool = move.tool
    this.pose = move.pose(0)
    this.w = move.right(0)
    this.disc = (TOOLS[this.tool].place / 8) * TURN_AROUND
    this.grips = [0, step > 6 ? 0 : 8]
    if (move.left !== null) this.angles[0] = (move.left * Math.PI) / 180
  }

  act(key: string, frame: Frame) {
    if (key !== "again") return
    frame.fadeThen(() => {
      frame.report("mistake", NONE)
      this.begin(this.crashed || this.step === HAND ? this.step : 0)
      if (this.step !== HAND) frame.report("step", this.step)
      this.told = this.step
    })
  }

  /** Does to the metal what a move does between two times. Returns the volume in mm³. */
  private apply(move: Move, from: number, to: number) {
    if (move.parted && to >= move.time) this.parted = true
    const { work } = move
    if (!work) {
      this.open = null
      return 0
    }
    const [a, b] = [move.pose(from), move.pose(to)]
    const [p, q] = [tipOf(a.pivot, a.tilt, TOOLS[move.tool]), tipOf(b.pivot, b.tilt, TOOLS[move.tool])]
    this.stale = true
    if (work.kind === "turn") {
      const front = work.tool === 2 ? FAR + INSIDE : FACE
      return this.kernel.call("turning_sweep", this.bar, work.tool, front - p[0], p[1], front - q[0], q[1], work.finish) as number
    }
    if (work.kind === "thread") {
      const s = FACE - q[0]
      const before = from <= 0 ? this.thread[1] : this.thread[2]
      this.thread = [s, work.deep, before]
      if (to >= move.time) this.thread = [-9, work.deep, work.deep]
      const done = clamp(FACE - p[0], 0, 20) - clamp(s, 0, 20)
      return done * Math.PI * 23 * (work.deep ** 2 - before ** 2) * 0.29
    }
    const front = work.back ? FAR + INSIDE : FACE
    const angle = (work.turn * Math.PI) / 180
    const [c, s] = [Math.cos(angle), Math.sin(angle)]
    const local = ([x, y, z]: Point, place: boolean) => [(place ? front : 0) - x, y * c + z * s, z * c - y * s]
    const shank = local(along(b.tilt).map((value) => -value) as Point, false)
    if (!this.open) {
      this.open = { o: [...local(p, true), work.radius], a: [...shank, work.cone], t: [0, 0, 0, 0] }
      if (this.cuts.length < CUTS) this.cuts.push(this.open)
    }
    const { open } = this
    const now = local(q, true)
    const far = Math.hypot(...q.map((value, k) => value - p[k]))
    if (work.kind === "drill") open.o = [...now, work.radius]
    else open.t = [...now.map((value, k) => value - open.o[k]), 0]
    if (to >= move.time) this.open = null
    if (work.kind === "slot") return far * (Math.abs(now[0] - 57) < 9 ? 24 : 50)
    return this.within(now) || work.radius < 5 || work.cone === 0 ? far * Math.PI * work.radius ** 2 : 0
  }

  private within([s, u, v]: number[]) {
    const r = this.kernel.floats(this.bar)[Math.round(clamp((s + 5) / 0.05, 0, 4095))]
    return Math.hypot(u, v) < r
  }

  /** Radius of the bar where the tool is. */
  private radius(s: number) {
    return this.kernel.call("turning_widest", this.bar, s - 1, s + 1) as number
  }

  private spin(dt: number, move: Move | null, quick: number) {
    const goals = move ? [move.left, move.back] : [this.hand.tool === DRILL ? this.hand.angle : null, 0]
    const drawn = Math.min(SEEN, quick / 60 / 6) * TURN_AROUND
    goals.forEach((goal, i) => {
      const paced = i === 1 && goals[0] === null && goal === null && !this.parted
      if (this.crashed) this.speeds[i] *= Math.exp(-dt * (i ? 6 : 4))
      else if (paced) {
        const off = this.angles[0] - this.angles[1]
        const lag = off - Math.round(off / TURN_AROUND) * TURN_AROUND
        this.speeds[1] += clamp(this.speeds[0] + lag * 9 - this.speeds[1], -60 * dt, 60 * dt)
        if (this.grips[1] < 1) {
          this.angles[1] = this.angles[0]
          this.speeds[1] = this.speeds[0]
          return
        }
      } else if (goal === null) this.speeds[i] += clamp(-drawn - this.speeds[i], -45 * dt, 45 * dt)
      else {
        const to = (goal * Math.PI) / 180
        const off = to - this.angles[i]
        const lag = off - Math.round(off / TURN_AROUND) * TURN_AROUND
        const stiff = 20
        for (let k = 0; k < 4; k++) {
          const left = to - this.angles[i]
          const near = left - Math.round(left / TURN_AROUND) * TURN_AROUND
          this.speeds[i] += (near * stiff * stiff - 2 * stiff * this.speeds[i]) * (dt / 4)
          this.angles[i] += this.speeds[i] * (dt / 4)
        }
        if (Math.abs(lag) < 0.0004 && Math.abs(this.speeds[i]) < 0.02) this.angles[i] = to
        return
      }
      this.angles[i] += this.speeds[i] * dt
    })
  }

  /** Adds a chip that has left the tool. */
  private loose(curl: Curl) {
    if (this.curls.length < CURLS) this.curls.push(curl)
    else this.curls[Math.floor(Math.random() * CURLS)] = curl
  }

  private fly(dt: number) {
    for (const curl of this.curls) {
      curl.age += dt
      if (curl.v[1] === 0 && curl.age > 0.2) continue
      curl.v[1] -= 1962 * dt * 0.55
      for (const k of [0, 1, 2]) {
        curl.p[k] += curl.v[k] * dt
        curl.turn[k] += curl.spin[k] * dt
      }
      const x = (curl.p[0] - HOME[0]) / UNIT
      const z = (curl.p[2] - HOME[2]) / UNIT
      const ground = (Math.abs(z) < 51 && x > -30 && x < 400 ? -76.5 : Math.abs(z) < 68 ? -72 : z < 110 && z > -240 ? -80 : z < 130 ? -130 : -142) * UNIT + curl.radius * 0.6
      if (curl.p[1] < ground) {
        curl.p[1] = ground
        const still = Math.abs(curl.v[1]) < 60
        curl.v = still ? [0, 0, 0] : [curl.v[0] * 0.5, Math.abs(curl.v[1]) * 0.24, curl.v[2] * 0.5]
        curl.spin = curl.spin.map((value) => (still ? 0 : value * 0.4))
      }
    }
    this.curls = this.curls.filter((curl) => curl.age < curl.life)
    for (const spark of this.hot) {
      spark.age += dt
      spark.v[1] -= 700 * dt
      for (const k of [0, 1, 2]) spark.p[k] += spark.v[k] * dt
      spark.heat = Math.max(0, 1 - spark.age / spark.life)
      const size = Math.hypot(...spark.v) || 1
      spark.turn = [0, Math.asin(clamp(-spark.v[2] / size, -1, 1)), Math.atan2(spark.v[1], spark.v[0])]
    }
    this.hot = this.hot.filter((spark) => spark.age < spark.life)
  }

  /** Makes chips from the metal that a cut took off. */
  private shed(move: { tool: number }, dt: number, metal: number) {
    const stock = STOCKS[metal]
    const { teeth } = TOOLS[move.tool]
    const tip = tipOf(this.pose.pivot, this.pose.tilt, TOOLS[move.tool])
    const heat = clamp(((this.count.hot - 200) / 500) * (metal > 1 ? 1 : 0), 0, 1)
    if (!teeth) {
      const at = world(tip[0], tip[1], 0.4)
      const across_ = this.pose.tilt < -80 ? [0, 1] : [1, 0]
      const wide = clamp(this.count.wide * UNIT * 1.15, 0.09, 0.62)
      const radius = clamp(0.32 + this.count.thick * 1.9, 0.36, 0.9)
      if (!this.growing) this.growing = {
        p: at, v: [0, 0, 0], turn: this.pose.tilt < -80 ? joined([0.75 + Math.random() * 0.3, 0, 0], [0, 0, (Math.random() - 0.5) * 0.4]) : joined([0, 0.7 + Math.random() * 0.35, 0], [0, 0, Math.PI / 2 + (Math.random() - 0.5) * 0.4]), spin: [0, 0, 0], wide, radius, long: 0.01,
        wind: wide * 1.3 + 0.12, thick: 0.02, heat, age: 0, life: 3 + Math.random() * 2.5,
      }
      const curl = this.growing
      curl.p = [at[0] + across_[0] * wide * 0.4, at[1] + across_[1] * wide * 0.4 + 0.02, at[2] + 0.05]
      curl.long += Math.min(stock.speed, 200) * 0.075 * dt
      curl.turn = joined([0, 0, Math.sin(curl.long * 1.3) * dt * 0.9], curl.turn)
      if (curl.long > stock.chip * UNIT * (0.6 + 0.5 * curl.life / 5)) {
        curl.v = [4 + Math.random() * 14, 8 + Math.random() * 12, 26 + Math.random() * 26]
        curl.spin = [Math.random() * 5 - 2, Math.random() * 5 - 2, Math.random() * 5 - 2]
        this.loose(curl)
        this.growing = null
      }
      return
    }
    this.chip += dt * (move.tool === MILL ? 58 : 26)
    for (; this.chip > 1; this.chip--) {
      const drill = move.tool !== MILL
      const angle = Math.random() * TURN_AROUND
      const [d, e] = [along(this.pose.tilt), across(this.pose.tilt)]
      const up = drill ? 11 : 2
      const r = TOOLS[move.tool].wide * 0.6
      const start = world(...(tip.map((value, k) => value - d[k] * up + e[k] * Math.cos(angle) * r + (k === 2 ? Math.sin(angle) * r : 0)) as Point))
      const fast = drill ? 22 : 75
      this.loose({
        p: start, v: [0, 1, 2].map((k) => (e[k] * Math.cos(angle) + (k === 2 ? Math.sin(angle) : 0)) * fast * (0.6 + Math.random() * 0.7) - d[k] * (drill ? 45 : 30) * Math.random() + (k === 1 ? 12 : 0)),
        turn: [Math.random() * 6, Math.random() * 6, Math.random() * 6], spin: [0, 0, 0].map(() => (Math.random() - 0.5) * 22),
        wide: drill ? r * UNIT * 0.7 : 0.36, radius: drill ? r * UNIT * 0.32 : 0.24, long: drill ? 0.8 + Math.random() * 2 * (stock.chip > 50 ? 1.6 : 0.5) : 0.7 + Math.random() * 0.4,
        wind: drill ? r * UNIT * 0.5 : 0.06, thick: 0.02, heat, age: 0, life: 1.6 + Math.random() * 1.6,
      })
    }
  }

  private spray(at: Vec3, count: number, wide = 0) {
    for (let i = 0; i < count && this.hot.length < SPARKS; i++) {
      const [a, b] = [Math.random() * TURN_AROUND, Math.random() * TURN_AROUND]
      const fast = 40 + Math.random() * 90
      this.hot.push({
        p: [at[0], at[1] + Math.sin(a) * wide, at[2] + Math.cos(a) * wide], v: [Math.cos(b) * fast * 0.5, (0.3 + Math.random()) * fast, Math.sin(b) * fast * 0.8 + 25],
        turn: [0, 0, 0], spin: [0, 0, 0], wide: 0.07, radius: 900, long: 0.7 + Math.random() * 1.6, wind: 0, thick: 0, heat: 1, age: 0, life: 0.25 + Math.random() * 0.35,
      })
    }
  }

  private crash(frame: Frame, move: Move) {
    const loose = this.mistake === LOOSE
    const tip = tipOf(this.pose.pivot, this.pose.tilt, TOOLS[this.tool])
    this.hit = loose ? world(this.w + 6, 0, 0) : world(...tip)
    this.shake = 1
    this.crashed = {
      low: "The tool ran into the bar at full speed. Its path was set 13 mm too low.",
      short: "The drill hit the end of the bar. Its length was entered 11 mm too short.",
      loose: "The right jaws closed on a turning part. They must spin at the same speed first.",
    }[move.note] ?? "The tool hit the bar."
    if (loose) {
      this.kernel.call("turning_mark", this.bar, 27, 43.4, -2)
      this.spray(this.hit, SPARKS, 16 * UNIT)
      frame.sounds.crack(2600, 0.6, 0.9, "break")
    } else {
      this.broken = true
      if (move.note === "low") this.kernel.call("turning_sweep", this.bar, 1, FACE - tip[0] + 0.6, 21, FACE - tip[0] + 0.6, 20.3, -1)
      else this.kernel.call("turning_mark", this.bar, -0.1, 0.4, -1)
      this.spray(this.hit, SPARKS)
      this.loose({ p: [...this.hit], v: [40, 90, 60], turn: [1, 2, 0], spin: [18, 12, 9], wide: 0.6, radius: 1.4, long: 1.6, wind: 0, thick: 0.2, heat: 0, age: 0, life: 4 })
      frame.sounds.crack(700, 0.3, 1, "break")
    }
    frame.sounds.ring(1850, 0.003, 0.6, 0.12, false)
    this.stale = true
    this.growing = null
  }

  /** Where the pointer meets the upright plane through the spindles, in mm. */
  private under({ camera, pointer }: Frame) {
    const ray = camera.ray(pointer.x, pointer.y)
    const t = (HOME[2] - camera.eye[2]) / ray[2]
    if (t < 0) return null
    return [(camera.eye[0] + ray[0] * t - HOME[0]) / UNIT, (camera.eye[1] + ray[1] * t - HOME[1]) / UNIT]
  }

  press(frame: Frame) {
    this.grab = false
    if (this.step !== HAND) return
    const at = this.under(frame)
    this.grab = !!at && at[0] > -14 && at[0] < 175 && at[1] > -26 && at[1] < 150
  }

  click(frame: Frame) {
    const { camera, pointer } = frame
    const ray = camera.ray(pointer.x, pointer.y)
    const front = this.parted && this.step !== HAND ? [FAR + INSIDE, FACE] : [FACE]
    const list = this.kernel.floats(this.bar)
    for (let t = 0; t < 400; t += 0.12) {
      const [x, y, z] = [0, 1, 2].map((k) => (camera.eye[k] + ray[k] * t - HOME[k]) / UNIT)
      const r = Math.hypot(y, z)
      if (r > 23) continue
      for (const [i, face] of front.entries()) {
        const s = face - x
        if (s < -4 || s > 150 || (front.length > 1 && (i === 0) !== s < 74.5)) continue
        const cell = Math.round((s + 5) / 0.05)
        if (r > list[cell] || list[cell] < 1) continue
        const finish = list[4096 + cell]
        const look = finish > 0 ? `${((1000 * finish ** 2) / 25.6).toFixed(1)} µm rough` : finish < 0 ? "torn" : "raw bar"
        this.mark = { text: `${(list[cell] * 2).toFixed(1)} mm across, ${look}`, at: world(x, y, z), age: 0 }
        frame.sounds.ring(1850, 0.0022, 0.25)
        return
      }
    }
  }

  private byHand(frame: Frame, dt: number) {
    const { settings, pointer } = frame
    const { hand } = this
    const kind = BY_HAND[settings.edge]
    if (hand.tool !== kind) {
      hand.tool = kind
      hand.tip = [hand.tip[0], 60]
      frame.sounds.crack(900, 0.12, 0.25, "tick")
    }
    this.tool = kind
    const held = pointer.held && this.grab
    const place = held ? this.under(frame) : null
    const goal = place ? [clamp(FACE - place[0], -12, 84), clamp(place[1], kind === DRILL ? -12 : 3, 70)] : [hand.tip[0], Math.max(hand.tip[1], 46)]
    if (kind === DRILL && hand.down) goal[0] = hand.tip[0]
    const near = hand.tip[1] < this.radius(hand.tip[0]) + 2.5
    const stock = STOCKS[settings.metal]
    const fast = held && near ? 15 * Math.max(0.1, settings.feed / 100) : 170
    const run = Math.hypot(goal[0] - hand.tip[0], goal[1] - hand.tip[1])
    const share = Math.min(1, (fast * dt) / Math.max(run, 0.001))
    const next = hand.tip.map((value, k) => value + (goal[k] - value) * share)
    let gone = 0
    this.count = numbers(stock, { tool: kind, share: kind === DRILL ? 0.3 : 1, feed: 0.15 }, Math.max(2, hand.tip[1]), 1, settings.speed / 100, settings.feed / 100)
    if (kind === DRILL) {
      const inside = next[1] < this.radius(next[0])
      if (held && inside && !hand.down) {
        if (this.cuts.length >= CUTS) hand.full = true
        else {
          const angle = (hand.angle * Math.PI) / 180
          this.open = { o: [next[0], Math.cos(angle) * next[1], -Math.sin(angle) * next[1], 5], a: [0, Math.cos(angle), -Math.sin(angle), 0.6], t: [0, 0, 0, 0] }
          this.cuts.push(this.open)
        }
        hand.down = true
      }
      if (hand.down && this.open && next[1] < hand.tip[1]) {
        const angle = (hand.angle * Math.PI) / 180
        const deepest = Math.min(next[1], Math.hypot(this.open.o[1], this.open.o[2]) * Math.sign(this.open.o[1] * Math.cos(angle) - this.open.o[2] * Math.sin(angle)))
        if (next[1] <= deepest) {
          this.open.o = [next[0], Math.cos(angle) * next[1], -Math.sin(angle) * next[1], 5]
          gone = (hand.tip[1] - next[1]) * 78
        }
      }
      if (hand.down && next[1] > 26) {
        hand.down = false
        this.open = null
        hand.angle += 45
      }
      if (hand.full) next[1] = Math.max(next[1], 26)
    } else {
      gone = this.kernel.call("turning_sweep", this.bar, kind === GROOVE ? 1 : 0, hand.tip[0], hand.tip[1], next[0], next[1], clamp((Math.abs(next[0] - hand.tip[0]) / Math.max(dt, 0.001)) * 0.02, 0.07, 0.4)) as number
      if (gone > 0) this.stale = true
    }
    hand.tip = next
    this.pose = { pivot: pivotOf([FACE - next[0], next[1], 0], 0, TOOLS[kind]), tilt: 0 }
    const power = gone > 0 && dt > 0 ? ((gone / dt) * stock.force * 1.6) / 1e6 : 0
    this.count.power = power
    this.count.force = (power * 6e4) / Math.max(stock.speed, 1)
    this.gone += gone
    return gone
  }

  private follow(frame: Frame, dt: number) {
    const { settings } = frame
    const speed = settings.speed / 100
    const feed = settings.feed / 100
    const stock = STOCKS[settings.metal]
    let gone = 0
    let left = dt
    for (let guard = 0; guard < 12 && left > 1e-6 && this.n < this.moves.length && !this.crashed; guard++) {
      const move = this.moves[this.n]
      const slow = move.work ? speed * feed : 1
      let wanted = move.rate * slow
      if (move.work && !move.share) wanted = move.rate
      if (this.step === 6 && move.work?.kind === "turn" && move.time - this.t < 0.5) wanted *= 0.45
      this.rate += (wanted - this.rate) * (1 - Math.exp(-dt * 7))
      const rate = move.work ? this.rate : wanted
      const to = Math.min(move.time, this.t + left * rate, move.crash ? move.time * move.crash : Infinity)
      const { pivot, tilt } = move.pose(to)
      if (move.work) {
        const tip = tipOf(pivot, tilt, TOOLS[move.tool])
        const s = (move.step === 7 ? FAR + INSIDE : FACE) - tip[0]
        const deep = move.work.kind === "turn" && move.work.tool === 0 ? clamp(this.radius(s + 1.5) - tip[1], 0.05, 5) : move.work.kind === "slot" ? 3 : 1.2
        this.count = numbers(stock, move, Math.max(tip[1], 2), deep, speed, feed)
      }
      const cut = this.apply(move, this.t, to)
      gone += cut
      left -= rate > 0 ? (to - this.t) / rate : left
      this.t = to
      this.pose = { pivot, tilt }
      this.w = move.right(to)
      this.tool = move.tool
      if (move.work?.kind === "thread") {
        const s = FACE - tipOf(pivot, tilt, TOOLS[move.tool])[0]
        const goal = TURN_AROUND * (s / 2 - 0.5)
        const off = goal - this.angles[0]
        const lag = off - Math.round(off / TURN_AROUND) * TURN_AROUND
        this.angles[0] += s < 19.6 ? lag : lag * (1 - Math.exp(-dt * 30))
        this.speeds[0] = -SEEN * TURN_AROUND
      }
      if (move.crash && to >= move.time * move.crash - 1e-9) this.crash(frame, move)
      else if (this.t >= move.time) this.next(frame, move)
      if (rate <= 0) break
    }
    this.gone += gone
    return gone
  }

  private next(frame: Frame, move: Move) {
    const { sounds } = frame
    if (move.grip) sounds.crack(480, 0.14, 0.45, "tick")
    if (move.parted) {
      this.angles[1] = this.angles[0]
      this.speeds[1] = this.speeds[0]
      sounds.ring(2350, 0.0016, 0.55)
    }
    if (move.changing && !move.disc && move.time === 0.15) sounds.crack(620, 0.1, 0.35, "tick")
    this.n++
    this.t = 0
    const after = this.moves[this.n]
    if (!after?.work && this.growing) {
      this.growing.v = [6, 6, 24]
      this.growing.spin = [2, 1, -2]
      this.loose(this.growing)
      this.growing = null
    }
    if (!after) {
      this.ended = 0.001
      return
    }
    if (after.step !== this.step) {
      this.step = after.step
      this.told = this.step
      this.past = []
      frame.report("step", this.step)
    }
  }

  update(frame: Frame) {
    const { settings, dt, camera, sounds } = frame
    if (this.told < 0) {
      this.begin(settings.step, settings.mistake)
      this.told = settings.step
      camera.aim(WHOLE, true)
    }
    if (settings.step !== this.told) {
      this.told = settings.step
      frame.fadeThen(() => {
        this.begin(settings.step, this.mistake)
        this.opened = 9
        camera.aim(this.wanted(), true)
      })
    }
    if (settings.mistake !== this.mistake && this.step !== HAND) {
      this.mistake = settings.mistake
      if (this.mistake !== NONE) {
        const step = [0, 0, 3, 6][this.mistake]
        this.told = step
        frame.report("step", step)
        frame.fadeThen(() => {
          this.begin(step, settings.mistake)
          this.opened = 9
        })
      } else if (!this.crashed) this.moves = plan()
    }
    this.opened += dt
    const hand = this.step === HAND
    let gone = 0
    const move = hand ? null : (this.moves[Math.min(this.n, this.moves.length - 1)] ?? null)
    if (dt > 0) {
      if (hand) gone = this.byHand(frame, dt)
      else if (!this.ended) gone = this.follow(frame, dt)
      else {
        this.ended += dt
        if (settings.repeat && this.ended > 5) {
          this.ended = 0
          frame.fadeThen(() => {
            this.begin(0)
            this.told = 0
            frame.report("step", 0)
          })
        }
      }
    }
    const cutting = !!move?.work || gone > 0
    const running = !this.crashed && (hand ? this.hand.tool !== DRILL : (move?.left === null || (this.parted && move?.back === null)) && !this.ended)
    const quick = running ? (cutting ? this.count.turns : 1500) * (move?.work ? 1 : settings.speed / 100) : 0
    this.spin(dt, move, this.ended ? 150 : Math.max(quick, 1000))
    const drilling = !this.crashed && TOOLS[this.tool].teeth > 0 && !move?.changing && !this.ended
    this.toolSpeed += clamp((drilling ? 27 : 0) - this.toolSpeed, -70 * dt, 40 * dt)
    this.toolAngle += this.toolSpeed * dt
    const closed = move ? move.step > 6 || (move.step === 6 && (this.parted || this.moves.slice(this.first[6], this.n + 1).some((one) => one.grip))) : false
    this.grips[1] += ((closed ? 0 : 8) - this.grips[1]) * (1 - Math.exp(-dt * 16))
    const turned = (TOOLS[this.tool].place / 8) * TURN_AROUND
    if (!move?.changing || move.disc) {
      const next = move?.changing ? this.moves.slice(this.n).find((one) => one.tool !== this.tool)?.tool : undefined
      const goal = move?.changing && move.time === 0.45 && next !== undefined ? (TOOLS[next].place / 8) * TURN_AROUND : turned
      const off = goal - this.disc
      this.disc += (off - Math.round(off / TURN_AROUND) * TURN_AROUND) * (1 - Math.exp(-dt * 13))
    }
    if (gone > 0 && dt > 0) this.shed({ tool: this.tool }, dt, settings.metal)
    else if (hand && this.growing) {
      this.loose(Object.assign(this.growing, { v: [6, 6, 24], spin: [2, 1, -2] }))
      this.growing = null
    }
    this.fly(dt)
    this.shake *= Math.exp(-dt * 12)
    const busy = gone > 0 && dt > 0
    const ease = 1 - Math.exp(-dt * 9)
    this.power += ((busy ? this.count.power : 0) - this.power) * ease
    this.force += ((busy ? this.count.force : 0) - this.force) * ease
    this.heat += ((busy ? this.count.hot : 0) - this.heat) * ease
    this.shown.turns += (((drilling && cutting) || running ? (cutting ? this.count.turns : quick) : 0) - this.shown.turns) * ease
    this.shown.feed += ((busy ? this.count.feed : 0) - this.shown.feed) * ease
    if (this.mark && (this.mark.age += dt) > 3) this.mark = null
    if (dt > 0) {
      this.sing(sounds, frame)
      const wanted = this.wanted()
      if (this.shake > 0.01) camera.aim({ ...wanted, target: wanted.target.map((value) => value + (Math.random() - 0.5) * this.shake * 0.5) as Vec3 })
      else camera.aim(wanted)
    }
    this.send()
    this.wait -= dt
    if (this.wait > 0) return
    this.wait = 0.12
    this.tell(frame, move)
  }

  /** The view for what the machine does now. */
  private wanted(): View {
    if (this.step === HAND) return BY_HAND_VIEW
    if (this.crashed) return { ...VIEWS[this.step], target: this.hit, distance: VIEWS[this.step].distance * 0.8 }
    if (this.ended || this.n >= this.moves.length - 1) return DONE
    if (this.opened < 2.6) return WHOLE
    const move = this.moves[this.n]
    const seen = VIEWS[this.step]
    if (!move.changing) {
      if (this.step === 6 && this.parted) return { ...seen, distance: 100, target: [seen.target[0] + 16, seen.target[1], seen.target[2]] }
      return seen
    }
    if (this.step === 2 && move.tool !== THREAD && !this.moves.slice(this.first[2], this.n).some((one) => one.work)) return CHANGE
    return { ...seen, distance: seen.distance * 1.75, target: seen.target.map((value, k) => value + (CHANGE.target[k] - value) * 0.3) as Vec3 }
  }

  private sing(sounds: Frame["sounds"], frame: Frame) {
    const fast = this.crashed ? 0 : this.shown.turns
    const motor = Math.abs(this.speeds[0]) / (SEEN * TURN_AROUND) + this.toolSpeed / 40
    if (motor > 0.02) sounds.repeat("motor", 22050, 1.5, (out) => this.kernel.call("sound_motor", out, 22050, 92), 0.055 * Math.min(1, motor), 0, 2600, clamp(0.55 + Math.max(fast, 400) / 3400, 0.3, 2.4))
    const loud = Math.min(0.34, Math.sqrt(this.power) * 0.17)
    if (loud > 0.012) sounds.repeat("cutting", 22050, 2, (out) => this.kernel.call("sound_cutting", out, 22050, 5), loud, 0, clamp(7200 - this.count.thick * 11000, 2200, 9000), clamp(0.7 + this.count.turns / 9000 + frame.settings.metal * 0.05, 0.5, 1.8))
  }

  private send() {
    if (!this.stale) return
    this.stale = false
    const { gl } = this.device
    const [active] = [this.thread[1] > 0 || this.thread[2] > 0]
    this.kernel.call("turning_rings", this.bar, this.rings, active ? 0.3 : -9, active ? 20.6 : -9)
    this.device.upload(this.texture, 4096, 2, gl.RED, gl.FLOAT, this.kernel.floats(this.bar))
    this.device.upload(this.lines, RINGS, 1, gl.RG, gl.FLOAT, this.kernel.floats(this.rings))
  }

  private tell(frame: Frame, move: Move | null) {
    const { settings } = frame
    const stock = STOCKS[settings.metal]
    const kilo = this.power >= 0.995 ? `${this.power.toFixed(1)} kW` : `${Math.round(this.power * 1000)} W`
    const step = STEPS[Math.min(this.step, STEPS.length - 1)]
    if (frame.dt > 0) this.past.push([this.power, this.force])
    if (this.past.length > 90) this.past.shift()
    const over = this.count.power / this.count.limit
    const hand = this.step === HAND
    const title = this.crashed ? "Crashed" : this.ended ? "Finished" : hand ? "By hand" : move?.changing ? "Changing the tool" : step.title
    const status = this.crashed || this.ended ? title : over > 1 && this.power > 0.1 ? "Too much for the motor" : `${title}${this.power > 0.02 ? ` · ${kilo}` : ""}`
    const cutting = move?.work ? move.rate : 0
    const real = stock.speed / STOCKS[0].speed
    const facts = `${TOOLS[this.tool].name}\n${Math.round(this.shown.turns).toLocaleString("en")} turns a minute, ${Math.round(this.shown.feed).toLocaleString("en")} mm a minute\nPush ${Math.round(this.force).toLocaleString("en")} N${this.power > 0.02 ? `, chips about ${Math.round((20 + this.heat) / 10) * 10} °C` : ""}${cutting > 0 ? `\nShown at about ${(cutting / real).toFixed(1)} times real speed` : ""}`
    const tip = this.crashed ? `${this.crashed} Tap New bar.` : hand ? (this.hand.full ? "The bar is full of holes. Tap New bar." : "Drag the tool into the bar to cut it.") : this.ended ? "Your part is done. Tap it to measure it, or cut one by hand." : settings.feed === 0 && move?.work ? "Feed is at zero, so the tool waits." : move?.note && !move.crash ? move.note : undefined
    const readings = { speed: `${Math.round(this.shown.turns).toLocaleString("en")} rpm`, feed: `${Math.round(this.shown.feed).toLocaleString("en")} mm/min` }
    const common = { value: status, status, tip, readings, note: facts }
    if (settings.graph === 2) {
      const list = this.kernel.floats(this.bar)
      const points: number[] = []
      for (let i = 100; i <= 1540; i += 12) {
        const finish = list[4096 + i]
        points.push((i - 100) * 0.05, finish > 0 ? (1000 * finish * finish) / 25.6 : finish < 0 ? 12 : 6.3)
      }
      frame.curve({ points, axes: ["Roughness, µm", "From the front, mm"], ...common, about: this.crashed || "How rough the surface is along the part. A slow, thin last pass makes it smooth. A fast feed leaves a groove for every turn." })
      return
    }
    const which = settings.graph === 1 ? 1 : 0
    frame.curve({
      points: (this.past.length ? this.past : [[0, 0]]).flatMap((pair, i) => [(i - this.past.length + 1) * 0.12, pair[which]]), axes: [which ? "Push, N" : "Power, kW", "Seconds ago"], mark: 0, ...common,
      about: this.crashed || (which ? "The push on the edge of the tool. Thick chips and hard metal push harder." : `Power is the push on the tool times the cutting speed. This motor can give ${this.count.limit} kW.`),
    })
  }

  /** A frame from the way of the y axis and the x axis of a model, and its origin. */
  private frame(x: Point, y: Point, at: Vec3) {
    const z = [x[1] * y[2] - x[2] * y[1], x[2] * y[0] - x[0] * y[2], x[0] * y[1] - x[1] * y[0]]
    return new Float32Array([...x, 0, ...y, 0, ...z, 0, ...at, 1])
  }

  draw(frame: Frame) {
    const { gl } = this.device
    const { settings, light, tint, camera } = frame
    const stock = STOCKS[settings.metal]
    const { pivot, tilt } = this.pose
    const [d, e] = [along(tilt), across(tilt)]
    const less = e.map((value) => -value) as Point
    const reach = (far: number): Point => pivot.map((value, k) => value + d[k] * far) as Point
    const tip = tipOf(pivot, tilt, TOOLS[this.tool])
    const glow = this.heat > 620 && !this.broken ? this.heat - 120 : 20
    const flat = this.frame([1, 0, 0], [0, 1, 0], world(0, 0, 0))
    const still = (x: number, y: number, z: number) => this.frame([1, 0, 0], [0, 1, 0], world(x, y, z))
    const ring = (i: number, far: number): Point => [0, Math.cos(this.angles[i] + far), Math.sin(this.angles[i] + far)]
    const machine = (program: Program) => {
      const { shop } = this
      shop.set(program, "base", base, flat)
      shop.set(program, "right", right, still(this.w, 0, 0))
      shop.set(program, "column", column, still(pivot[0], 0, 0))
      shop.set(program, "saddle", saddle, still(pivot[0], pivot[1], 0))
      shop.set(program, "ram", ram, still(pivot[0], pivot[1], pivot[2]))
      shop.set(program, "head", head, this.frame(less, d, world(...pivot)))
      const [c, s] = [Math.cos(this.toolAngle), Math.sin(this.toolAngle)]
      const front: Point = [0, 0, 1]
      const twisted = less.map((value, k) => value * c + front[k] * s) as Point
      const spinning = TOOLS[this.tool].teeth > 0
      shop.set(program, "nose", nose, this.frame(spinning ? twisted : less, d, world(...pivot)))
      const parts = [["chuck", chuck, jaw(38), BAR.radius], ["small", smallChuck, jaw(34), 16]] as const
      parts.forEach(([name, make, hold, r], i) => {
        const y: Point = [i ? -1 : 1, 0, 0]
        const at = i ? this.w : 0
        shop.set(program, name, make, this.frame(ring(i, 0), y, world(at, 0, 0)))
        for (let k = 0; k < 3; k++) {
          const x = ring(i, (k * TURN_AROUND) / 3 + 0.52)
          const far = r + this.grips[i]
          shop.set(program, `jaw ${name}`, hold, this.frame(x, y, world(at, x[1] * far, x[2] * far)))
        }
      })
      const place = (n: number): Point => [0, -Math.cos((n / 8) * TURN_AROUND - this.disc), Math.sin((n / 8) * TURN_AROUND - this.disc)]
      const zero = place(0)
      shop.set(program, "disc", disc, this.frame(zero, [1, 0, 0], world(-50, DISC.y, DISC.z)))
      TOOLS.forEach((one, kind) => {
        if (kind === this.tool) return
        const x = place(one.place)
        shop.set(program, `tool ${kind}`, () => tool(kind), this.frame(x, [-1, 0, 0], world(POCKET.x, DISC.y + x[1] * DISC.radius, DISC.z + x[2] * DISC.radius)))
      })
      program.use({ uCelsius: glow })
      const kind = this.tool
      shop.set(program, `tool ${kind}${this.broken ? " broken" : ""}`, () => tool(kind, this.broken), this.frame(spinning ? twisted : less, d, world(...reach(GAUGE))))
      program.use({ uCelsius: 20 })
    }
    const list = new Float32Array(CUTS * 12)
    this.cuts.forEach(({ o, a, t }, i) => list.set([...o, ...a, ...t], i * 12))
    const solid = { uCuts: list, uCount: this.cuts.length, uThread: this.thread, uSplit: this.parted ? 74.5 : 200, uBase: frame.natural ? stock.color : STOCKS[0].color }
    const parts = this.parted
      ? [{ side: 1, angle: this.angles[0], front: FACE }, { side: -1, angle: this.angles[1], front: this.w + INSIDE }]
      : [{ side: -1, angle: this.angles[0], front: FACE }]
    const work = (bar: Program, wall: Program, grid: { buffer: WebGLBuffer; count: number }) => {
      for (const { side, angle, front } of parts) {
        const [c, s] = [Math.cos(angle) * UNIT, Math.sin(angle) * UNIT]
        const uPart = new Float32Array([-UNIT, 0, 0, 0, 0, c, s, 0, 0, -s, c, 0, ...world(front, 0, 0), 1])
        this.device.bare()
        bar.use({ uPart, uSide: side }).texture("uBar", 1, this.texture).texture("uRings", 2, this.lines)
        gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, grid.buffer)
        gl.drawElements(gl.TRIANGLES, grid.count, gl.UNSIGNED_SHORT, 0)
        if (!this.cuts.length) continue
        wall.use({ uPart, uSide: side }).texture("uBar", 1, this.texture)
        gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, this.wall.buffer)
        gl.drawElementsInstanced(gl.TRIANGLES, this.wall.count, gl.UNSIGNED_SHORT, 0, this.cuts.length)
      }
    }
    const flying = this.growing ? [...this.curls, this.growing] : this.curls
    const pack = (all: Curl[]) => new Float32Array(all.flatMap(({ p, turn, wide, radius, long, wind, thick, heat, age, life }) => {
      const size = Math.min(1, (life - age) * 2.5)
      return [...p, wide * size, ...turn, radius * Math.max(size, 0.05), long * size, wind * size, thick, heat]
    }))
    if (flying.length) this.ribbons.write(pack(flying))
    if (this.hot.length) this.sparks.write(pack(this.hot))
    const state = { uTint: tint, uCelsius: 20, uShow: 0 }
    const half = clamp(1.7 * camera.distance * camera.tangent * Math.max(1, camera.aspect * 0.75), 14, REACH)
    gl.enable(gl.DEPTH_TEST)
    light.shine(REACH, FLOOR, 0, (look, projection) => {
      const uMatrix = multiply(projection, look)
      this.shop.sight = uMatrix
      machine(this.frameShadow.use({ ...state, uMatrix }))
      this.wallShadow.use({ ...solid, uMatrix })
      work(this.bodyShadow.use({ ...solid, uMatrix }), this.wallShadow, this.grids[1])
    }, { at: this.orbit.target, half })
    frame.backdrop(0.5, true)
    gl.enable(gl.DEPTH_TEST)
    const show = (look: Look) => {
      const mirrored = look.eye[1] < FLOOR
      this.shop.sight = look.matrix
      const values = { ...state, ...look.world, uMatrix: look.matrix, uEye: look.eye }
      machine(light.bind(this.frames.use(values)))
      const near = { ...values, ...solid, uTip: world(...tip), uShank: world(...reach(GAUGE)), uHead: world(...reach(-60)) }
      light.bind(this.walls.use(near)).texture("uNoise", 0, frame.noise)
      light.bind(this.body.use(near)).texture("uNoise", 0, frame.noise)
      work(this.body, this.walls, this.grids[mirrored ? 1 : 0])
      if (flying.length) {
        light.bind(this.curl.use({ ...values, uBase: solid.uBase, uSpark: 0 }))
        this.ribbons.bind()
        gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 240, flying.length)
      }
      if (this.hot.length && !mirrored) {
        this.curl.use({ ...values, uSpark: 1 })
        this.sparks.bind()
        gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 240, this.hot.length)
      }
      this.device.bare()
    }
    light.floor(show, [84, 46])
    this.device.bare()
    show(light.look())
    if (this.mark) frame.label(this.mark.text, this.mark.at)
  }
}
