import beam from "../meshes/beam.bin?url"
import wrench from "../meshes/wrench.bin?url"
import bracket from "../meshes/bracket.bin?url"
import rod from "../meshes/rod.bin?url"
import type { Orbit } from "../engine/camera"
import type { Device, Program } from "../engine/gl"
import type { Kernel } from "../engine/kernel"
import type { Look } from "../engine/light"
import { multiply, type Vec3 } from "../engine/math"
import { METALS } from "./alloys"
import { arrow, Cover, css, free, pin, RAINBOW, STOPS, VIRIDIS, Wire } from "./cover"
import { TOOL_FRAGMENT, TOOL_SHADOW, TOOL_VERTEX } from "./lab"
import { block, BRIGHT, cut, DARK, put, screw, STRIPES, THREAD, turned, wall, type Model } from "./parts"
import type { Frame, Scene } from "./scene"
import { Shop } from "./shop"
import { meshes, outlines, Tetra } from "./tetra"

/** One unit of the picture is 2 mm. */
const UNIT = 0.5
const BUDGET = 9
const POISSON = 0.33
const [STRESS, MOVEMENT, MESH, SWING] = [0, 1, 2, 3]
/** The strength that the full loads are made for, in MPa. */
const USUAL = 276

/** Turns a model that stands on y so that it stands on x. */
const lean = (model: Model): Model => model.map((_, i) => {
  const k = i % 9
  return k === 0 || k === 3 ? model[i + 1] : k === 1 || k === 4 ? -model[i - 1] : model[i]
})

const stand = (x: number, y: number, floor: number): Model => [
  ...put(block(13, 1.6, 13, 0.4, DARK), x, floor + 1.6, -9),
  ...put(block(13.06, 0.7, 13.06, 0.06, STRIPES), x, floor + 1.7, -9),
  ...put(block(6, (y - floor) / 2 + 3, 2.6, 0.5, DARK), x, (y + floor) / 2 + 2, -13),
  ...[-10, 10].flatMap((a) => [-18, 0].flatMap((b) => put(screw(0.9), x + a, floor + 3.2, b))),
]

const hexagon = (radius: number, half: number, lean: number, finish: number) =>
  cut(Array.from({ length: 6 }, (_, i) => {
    const angle = -(i / 6) * Math.PI * 2 + lean
    return [Math.cos(angle) * radius, Math.sin(angle) * radius, 0.25] as [number, number, number]
  }), half, 0.2, finish)

type Part = {
  name: string; shift: Vec3; floor: number; reach: number; distance: number; load: number
  /** Where the arrow points at, in mm, and how far it keeps away. */
  tip: Vec3; off: number
  fixed: () => Model
}

/** The parts with their full loads in kN, and what holds them. */
const PARTS: Part[] = [
  { name: "Beam", shift: [-30, 6, 0], floor: -24, reach: 50, distance: 135, load: 3.1, tip: [120, 0, 0], off: 6.5, fixed: () => wall() },
  {
    name: "Wrench", shift: [-37, 5, 0], floor: -27, reach: 60, distance: 160, load: 0.55, tip: [150, 0, 0], off: 8.5,
    fixed: () => [
      ...hexagon(5.12, 3.4, -Math.PI / 12, BRIGHT),
      ...put(turned([[0, 3.2], [2.6, 3.2, 0.3], [2.6, -13]], THREAD, 48), 0, 0, 3, 1),
      ...stand(0, 0, -32),
    ],
  },
  {
    name: "Bracket", shift: [-20, -14, 0], floor: -23, reach: 50, distance: 135, load: 6.6, tip: [72, 8, 0], off: 0.6,
    fixed: () => [
      ...put(block(1.6, 26, 17, 0.4, DARK), -1.6, 17, 0),
      ...put(block(1.66, 0.8, 17.06, 0.06, STRIPES), -1.6, 41.6, 0),
      ...put(block(9, 1.5, 19, 0.4, DARK), -4, -7.5, 0),
      ...[[60, -15], [60, 15], [22, -15], [22, 15]].flatMap(([y, z]) => put(lean(screw(2.4)), 4, y * UNIT, z * UNIT)),
    ],
  },
  {
    name: "Rod", shift: [-30, 6, 0], floor: -28, reach: 56, distance: 145, load: 3.4, tip: [120, 0, 0], off: 8,
    fixed: () => [...put(turned([[0, 8], [8.92, 8, 0.4], [8.92, -8, 0.4], [0, -8]], BRIGHT), 0, 0, 0, 1), ...stand(0, 0, -34)],
  },
]

/** Solid parts that bend under a load, solved with finite elements in three dimensions. */
export class Tester implements Scene {
  orbit: Orbit = { yaw: 0.55, pitch: 0.32, distance: 135, nearest: 35, farthest: 300, low: -0.4, high: 1.4, drift: 0.02, fov: 0.55, spread: 0.95 }
  surfaces = true
  bloom = 0.1
  settle = 90
  programs: Program[]
  private device: Device
  private tetra: Tetra
  private cover: Cover
  private wire: Wire
  private shop: Shop
  private tool: Program
  private toolShadow: Program
  private free: Program[]
  private load = meshes([beam, wrench, bracket, rod])
  private work: Generator<void> | null = null
  private part = -1
  private ready = false
  private fresh = true
  private told = ""
  private time = 0
  private wait = 0
  private pull = 0
  private turn = 0
  private sway = 0
  private mode = 0
  private much: number[] = []
  /** Nodes away from the clamps, where the stress can be trusted. */
  private open: number[] = []
  private hot = 0
  private share = 0
  private most = 1
  private grow = 1
  private spot: number | null = null

  constructor(device: Device, kernel: Kernel) {
    this.device = device
    this.tetra = Tetra.open(kernel)
    this.cover = new Cover(device)
    this.wire = new Wire(device)
    this.shop = new Shop(device)
    this.tool = device.program(TOOL_VERTEX, TOOL_FRAGMENT)
    this.toolShadow = device.program(TOOL_VERTEX, TOOL_SHADOW)
    this.free = free(device)
    this.programs = [...this.cover.programs, this.wire.program, this.tool, this.toolShadow, ...this.free]
  }

  enter() {
    this.part = -1
    this.told = ""
  }

  private prepare(part: number) {
    this.part = part
    this.ready = false
    this.work = null
    this.spot = null
    this.mode = 0
    this.pull = 0
    const { shift, floor, distance } = PARTS[part]
    Object.assign(this.orbit, { distance, target: [0, (shift[1] + floor) * 0.12, 0] })
  }

  private solved() {
    const { mesh, skin } = this.tetra
    this.work = null
    this.ready = true
    this.fresh = true
    this.told = ""
    this.cover.begin(this.tetra)
    this.wire.set(outlines(this.tetra))
    const held = [...mesh.held, ...mesh.loaded].map((node) => mesh.places.subarray(node * 3, node * 3 + 3))
    this.open = []
    skin.nodes.forEach((node, i) => {
      const at = mesh.places.subarray(node * 3, node * 3 + 3)
      if (held.every((other) => Math.hypot(at[0] - other[0], at[1] - other[1], at[2] - other[2]) > 4)) this.open.push(i)
    })
  }

  private place(node: number): Vec3 {
    const { mesh, skin, moved } = this.tetra
    const { shift } = PARTS[this.part]
    const at = skin.nodes[node] * 3
    return [0, 1, 2].map((k) => (mesh.places[at + k] + moved[node * 4 + k] * this.grow) * UNIT + shift[k]) as Vec3
  }

  click(frame: Frame) {
    if (!this.ready) return
    if (frame.settings.view === SWING) {
      this.mode = (this.mode + 1) % 6
      this.time = 0
      this.told = ""
      frame.sounds.ring(Math.min(9000, Math.max(120, this.pitch(frame, this.mode))), 0.0015, 0.8)
      return
    }
    const { camera, pointer } = frame
    const ray = camera.ray(pointer.x, pointer.y)
    let best = Infinity
    let found = -1
    for (let node = 0; node < this.tetra.skin.nodes.length; node++) {
      const [x, y, z] = this.place(node).map((value, k) => value - camera.eye[k])
      const along = x * ray[0] + y * ray[1] + z * ray[2]
      const away = Math.hypot(x - ray[0] * along, y - ray[1] * along, z - ray[2] * along)
      const score = away > 2 ? Infinity : along + away * 4
      if (score < best) [best, found] = [score, node]
    }
    this.spot = found < 0 ? null : found
    this.told = ""
    this.fresh = true
    if (found >= 0) frame.sounds.crack(5200, 0.02, 0.12, "tick")
  }

  private pitch(frame: Frame, mode: number) {
    const metal = METALS[frame.settings.metal]
    return Math.sqrt((this.tetra.squares[mode] * metal.stiffness * 1e3) / (metal.density * 1e-9)) / (Math.PI * 2)
  }

  update(frame: Frame) {
    const { settings, dt } = frame
    if (this.part !== settings.part) this.prepare(settings.part)
    if (!this.ready) {
      const mesh = this.load(this.part)
      if (mesh) this.work ??= this.tetra.solve(mesh, POISSON)
      const start = performance.now()
      while (this.work && performance.now() - start < BUDGET) if (this.work.next().done) this.solved()
      if (!this.ready) {
        const done = Math.round((this.work ? this.tetra.done : 0) * 100)
        frame.curve({ points: [0, 0], axes: ["Force, kN", "Movement, mm"], value: "", status: `Solving, ${done}%`, note: "", about: "The part is cut into thousands of curved pieces, and the forces on all of them are balanced." })
        return
      }
    }
    const { tetra } = this
    const part = PARTS[this.part]
    const metal = METALS[settings.metal]
    const swing = settings.view === SWING
    const ease = dt > 0 ? 1 - Math.exp(-dt * 9) : 1
    const wanted = (settings.load / 100) * part.load * (metal.yield / USUAL)
    const [pull, turn] = [this.pull, this.turn]
    this.pull += (wanted - this.pull) * ease
    this.turn += (settings.turn - this.turn) * ease
    if (Math.abs(this.pull - wanted) < 1e-4) this.pull = wanted
    if (Math.abs(this.turn - settings.turn) < 0.01) this.turn = settings.turn
    this.time += dt
    this.sway = swing ? Math.sin(this.time * (3.4 + this.mode * 0.8)) * Math.min(1, this.time * 2) : 0
    const stiff = metal.stiffness * 1e3
    const key = [settings.metal, settings.view, settings.grow, settings.graph, this.mode, this.spot].join()
    if (pull !== this.pull || turn !== this.turn || key !== this.told) this.fresh = true
    if (!this.fresh && !(swing && dt > 0)) return
    const angle = (this.turn / 180) * Math.PI
    const way = [Math.sin(angle), -Math.cos(angle), 0]
    this.much = swing
      ? tetra.squares.map((_, m) => (m === this.mode ? 1 : 0))
      : tetra.steady(way.map((value) => (value * this.pull * 1e3) / stiff))
    tetra.bend(this.much)
    const { moved } = tetra
    let far = 0
    for (let i = 0; i < moved.length; i += 4) far = Math.max(far, Math.hypot(moved[i], moved[i + 1], moved[i + 2]))
    let top = 0
    for (const node of this.open) if (moved[node * 4 + 3] > top) [top, this.hot] = [moved[node * 4 + 3], node]
    this.grow = swing ? (settings.grow * 0.55) / far : settings.grow
    this.cover.update(tetra, swing ? this.grow * this.sway : this.grow)
    this.share = (top * stiff) / metal.yield
    this.most = swing ? far : settings.view === MOVEMENT ? Math.max(far, 1e-9) : metal.yield / stiff
    this.wait -= dt
    if (this.fresh || this.wait < 0) this.tell(frame, far, top * stiff)
    if (this.wait < 0) this.wait = 0.5
    if (key === this.told && pull === this.pull && turn === this.turn) this.fresh = false
    this.told = key
  }

  private tell(frame: Frame, far: number, top: number) {
    const { settings } = frame
    const { tetra, part } = this
    const metal = METALS[settings.metal]
    const stiff = metal.stiffness * 1e3
    const grams = (tetra.weight * metal.density) / 1e3
    const size = `${(tetra.mesh.parts.length / 10).toLocaleString("en")} pieces, ${(tetra.mesh.places.length).toLocaleString("en")} unknowns`
    const swing = settings.view === SWING
    const readings = { load: `${this.pull.toFixed(2)} kN`, turn: `${Math.round(this.turn)}°` }
    const first = this.pitch(frame, 0)
    const share = Math.round(this.share * 100)
    const status = swing ? `Swings ${this.pitch(frame, this.mode).toFixed(0)} times a second` : this.pull < 0.001 ? "No load" : this.share >= 1 ? `Bends for good, at ${share}%` : `Safe, at ${share}% of its limit`
    const tip = swing ? "Tap the part for its next way to swing, and listen." : this.share >= 1 ? "Lower Load, or choose a stronger material." : undefined
    const colors = settings.view === STRESS || settings.view === MESH ? { stops: css(RAINBOW), low: "0", high: `${metal.yield} MPa, yields` } : { stops: css(VIRIDIS), low: "Still", high: swing ? "Moves most" : `${far.toFixed(3)} mm` }
    const common = { value: status, status, tip, colors, readings }
    if (swing || settings.graph === 1) {
      const points: number[] = []
      const last = this.pitch(frame, 5) * 1.15
      const heavy = (metal.density * 1e-9)
      for (let i = 0; i <= 260; i++) {
        const hertz = (last * i) / 260
        const w = (hertz * Math.PI * 2) ** 2 * heavy
        let [real, off] = [0, 0]
        for (let m = 0; m < tetra.squares.length; m++) {
          const square = tetra.squares[m] * stiff
          const push = tetra.drives[m][1] ** 2 + tetra.drives[m][2] ** 2
          const [a, b] = [square - w, square * 0.03]
          real += (push * a) / (a * a + b * b)
          off += (push * b) / (a * a + b * b)
        }
        points.push(hertz, Math.log10(1 + Math.hypot(real, off) * 1e6))
      }
      frame.curve({
        points, axes: ["Movement, log", "Pushes per second, Hz"], mark: swing ? this.pitch(frame, this.mode) : 0, ...common,
        about: "Pushed in step with one of these peaks, a part swings far more than under a steady load. Machines must stay away from them.",
        note: `Peaks at ${[0, 1, 2, 3].map((mode) => this.pitch(frame, mode).toFixed(0)).join(", ")} Hz\n${grams.toFixed(0)} g of ${metal.name}`,
      })
      return
    }
    const limit = this.share > 0 ? this.pull / this.share : 0
    const theory = part === 0 && Math.abs(this.turn % 180) < 1 ? `\nBeam theory ${((this.pull * 1e3 * 120 ** 3) / (3 * stiff * (20 ** 4 / 12))).toFixed(3)} mm` : ""
    const here = this.spot === null ? "" : `\nTapped point ${(tetra.moved[this.spot * 4 + 3] * stiff).toFixed(0)} MPa`
    frame.curve({
      points: [0, 0, far, this.pull], axes: ["Force, kN", "Movement, mm"], ...common,
      also: limit ? [{ name: "Until it yields", points: [0, 0, (far * limit) / this.pull, limit] }] : [],
      about: this.pull < 0.001 ? "Raise Load to push on the part." : `It moves ${far.toFixed(far < 0.1 ? 3 : 2)} mm and springs back, because the solver assumes that it never yields. The picture shows this ${settings.grow} times larger.`,
      note: `Highest stress ${top.toFixed(0)} of ${metal.yield} MPa${here}${theory}\nFirst swing ${first.toFixed(0)} Hz, ${grams.toFixed(0)} g\n${size}`,
    })
  }

  draw(frame: Frame) {
    const { gl } = this.device
    const { settings, light, tint } = frame
    const part = PARTS[Math.max(0, this.part)]
    const swing = settings.view === SWING
    const ghost = settings.view === MESH
    const grow = swing ? this.grow * this.sway : this.grow
    const state = {
      uTint: tint, uShift: part.shift, uUnit: UNIT, uGrow: grow, uMost: this.most, uMesh: settings.mesh, uGhost: 0, uCelsius: 20,
      uShow: settings.view === MOVEMENT || swing ? 1 : 0, uStops: settings.view === MOVEMENT || swing ? STOPS.viridis : STOPS.rainbow,
    }
    const angle = (this.turn / 180) * Math.PI
    const along: Vec3 = [Math.sin(angle), -Math.cos(angle), 0]
    const strong = Math.min(1, (this.pull / part.load) * (USUAL / METALS[settings.metal].yield))
    const tools = (program: Program) => this.shop.put(program, `fixed ${this.part}`, part.fixed, part.shift)
    const arrows = (program: Program) => {
      if (!this.ready || this.pull < 0.001 || swing) return
      const { moved } = this.tetra
      const loaded = this.tetra.mesh.loaded
      const middle = [0, 0, 0]
      let count = 0
      this.tetra.skin.nodes.forEach((node, i) => {
        if (node !== loaded[0] && node !== loaded[loaded.length >> 1]) return
        for (let k = 0; k < 3; k++) middle[k] += moved[i * 4 + k]
        count++
      })
      const size = 0.7 + 0.5 * strong
      const off = this.part === 2 ? part.off : part.off + 0.6
      const place = part.tip.map((value, k) => (value + (middle[k] / Math.max(1, count)) * grow) * UNIT + part.shift[k] - along[k] * off) as Vec3
      program.use({ uAlong: along, uSize: size })
      this.shop.put(program, "arrow", arrow, place)
      if (this.part === 3) {
        program.use({ uAlong: [0, 0, 1], uSize: 4.5 })
        this.shop.put(program, "pin", pin(), place.map((value, k) => value + along[k] * off) as Vec3)
      }
    }
    gl.enable(gl.DEPTH_TEST)
    light.shine(part.reach, part.floor, 0.12, (view, projection) => {
      const uMatrix = multiply(projection, view)
      if (this.ready) this.cover.draw({ ...state, uMatrix })
      tools(this.toolShadow.use({ ...state, uMatrix }))
      arrows(this.free[1].use({ ...state, uMatrix }))
    })
    frame.backdrop(0.55, true)
    gl.enable(gl.DEPTH_TEST)
    const show = (look: Look, main = false) => {
      const values = { ...state, ...look.world, uMatrix: look.matrix, uEye: look.eye }
      tools(light.bind(this.tool.use(values)))
      arrows(light.bind(this.free[0].use(values)))
      if (!this.ready) return this.device.bare()
      if (ghost) {
        gl.enable(gl.BLEND)
        gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA)
        gl.depthMask(false)
        this.cover.draw({ ...values, uGhost: 1 }, (program) => light.bind(program))
        gl.depthMask(true)
        gl.disable(gl.BLEND)
      } else this.cover.draw(values, (program) => light.bind(program))
      if (main && (swing || this.pull > 0.001)) this.wire.draw({ uMatrix: look.matrix, uSize: [frame.width, frame.height], uShift: part.shift, uUnit: UNIT, uWidth: 0.9 * frame.ratio, uPaint: [0.5, 0.56, 0.66, 0.5] })
      this.device.bare()
    }
    light.floor(show, [part.reach, 28])
    this.device.bare()
    show(light.look(), true)
    if (!this.ready || swing || this.pull < 0.001) return
    const lift = (node: number) => {
      const at = this.place(node)
      return [at[0], at[1] + 5, at[2]] as Vec3
    }
    if (settings.view !== MOVEMENT) frame.label(`Weakest spot: ${Math.round(this.share * 100)}%`, lift(this.hot))
    if (this.spot !== null) frame.label(settings.view === MOVEMENT ? `${Math.hypot(...this.tetra.moved.subarray(this.spot * 4, this.spot * 4 + 3)).toFixed(3)} mm` : `Here: ${Math.round((this.tetra.moved[this.spot * 4 + 3] * METALS[settings.metal].stiffness * 1e3))} MPa`, lift(this.spot))
  }
}
