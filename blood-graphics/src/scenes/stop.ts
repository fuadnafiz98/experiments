import stop from "../meshes/stop.bin?url"
import type { Orbit } from "../engine/camera"
import type { Device, Program } from "../engine/gl"
import { HEAD } from "../engine/glsl"
import type { Kernel } from "../engine/kernel"
import type { Look } from "../engine/light"
import { multiply, type Vec3 } from "../engine/math"
import { Cover, css, FREE_VERTEX, RAINBOW, STOPS, VIRIDIS, Wire } from "./cover"
import { BUMPERS, crash, STEEL, TICK, type Crash } from "./crash"
import { TOOL_FRAGMENT, TOOL_SHADOW, TOOL_VERTEX } from "./lab"
import { block, BLACK, BRIGHT, DARK, put, screw, STRIPES, YELLOW, type Model } from "./parts"
import type { Frame, Scene } from "./scene"
import { Shop } from "./shop"
import { meshes, outlines, Tetra } from "./tetra"

const UNIT = 0.45
const SHIFT: Vec3 = [0, -8, 0]
const FLOOR = -40
const BUDGET = 9
/** The front of the stop and the thickness of the urethane, in mm. */
const [FRONT, SOFT] = [-18, 6]
/** Seconds of the approach and of the rest afterwards, and milliseconds of the blow shown in one second. */
const [COMING, RESTING, PACE] = [1.3, 1.4, 0.75]
const BOX = [54, 28, 50]

const GLASS = `${HEAD}
in vec3 vNormal, vWorld;
out vec4 color;
uniform vec3 uEye;
void main() {
  float rim = 1.0 - abs(dot(normalize(vNormal), normalize(uEye - vWorld)));
  color = vec4(vec3(0.16, 0.22, 0.3) * (0.1 + 0.5 * rim * rim), 0.12 + 0.2 * rim);
}`

const base = (): Model => [
  ...put(block(27, 2, 17, 0.5, DARK), 0, FLOOR + 2, 0),
  ...put(block(27.06, 0.8, 17.06, 0.06, STRIPES), 0, FLOOR + 2, 0),
  ...[-23, 23].flatMap((x) => [-13, 13].flatMap((z) => put(screw(1.1), x, FLOOR + 4, z))),
]
const rail = (): Model => [
  ...put(block(1.3, 1.5, 58, 0.3, DARK), 0, 0, 0),
  ...put(block(0.45, 0.35, 58, 0.15, BRIGHT), 0, 1.6, 0),
  ...[-50, 0].flatMap((z) => put(block(1.4, 16, 1.4, 0.4, DARK), 0, -16, z)),
]
const crate = (): Model => block(BOX[0] * UNIT, BOX[1] * UNIT, BOX[2] * UNIT, 0.4, BLACK)
const pad = (): Model => block(20 * UNIT, 8 * UNIT, 0.5, 0.12, YELLOW)

/** A parcel on a belt runs into a stop. The blow is solved with finite elements in three dimensions. */
export class Stop implements Scene {
  orbit: Orbit = { yaw: 2.05, pitch: 0.26, distance: 138, nearest: 45, farthest: 330, low: -0.1, high: 1.4, drift: 0.015, fov: 0.55, spread: 0.85, target: [0, 0, 0] }
  surfaces = true
  bloom = 0.1
  settle = 60
  programs: Program[]
  private gl: WebGL2RenderingContext
  private tetra: Tetra
  private cover: Cover
  private wire: Wire
  private edges: Wire
  private shop: Shop
  private tool: Program
  private toolShadow: Program
  private glass: Program
  private load = meshes([stop])
  private work: Generator<void> | null = null
  private ready = false
  private crashes: Crash[] = []
  private made = ""
  /** The bumper and the moment whose stresses come next. */
  private next = [0, 0]
  private rods: number[] = []
  private others: number[] = []
  private clock = 0
  private moment = -1
  private struck = false
  private most = 1
  private wait = 0
  private told = ""

  constructor(device: Device, kernel: Kernel) {
    this.tetra = Tetra.open(kernel)
    this.cover = new Cover(device)
    this.wire = new Wire(device)
    this.edges = new Wire(device)
    this.shop = new Shop(device)
    this.tool = device.program(TOOL_VERTEX, TOOL_FRAGMENT)
    this.toolShadow = device.program(TOOL_VERTEX, TOOL_SHADOW)
    this.glass = device.program(FREE_VERTEX, GLASS)
    this.programs = [...this.cover.programs, this.wire.program, this.tool, this.toolShadow, this.glass]
    this.gl = device.gl
    const [x, y, z] = BOX
    const corners = [[-x, -y], [x, -y], [x, y], [-x, y]]
    this.edges.set(Float32Array.from(corners.flatMap(([a, b], i) => {
      const [c, d] = corners[(i + 1) % 4]
      return [a, b, -z, c, d, -z, a, b, z, c, d, z, a, b, -z, a, b, z]
    })))
  }

  enter() {
    this.ready = false
    this.work = null
    this.made = ""
    this.told = ""
  }

  act() {
    this.clock = 0
    this.struck = false
  }

  click() {
    this.act()
  }

  private solved() {
    const { mesh, skin } = this.tetra
    this.work = null
    this.ready = true
    this.cover.begin(this.tetra)
    this.wire.set(outlines(this.tetra))
    this.rods = []
    this.others = []
    skin.nodes.forEach((node, i) => {
      const y = mesh.places[node * 3 + 1]
      if (y > 0.5 && y < 28) this.rods.push(i)
      else if (y > 47) this.others.push(i)
    })
  }

  /** The highest stresses of one more moment. */
  private look() {
    const [which, at] = this.next
    const one = this.crashes[which]
    if (!one) return false
    if (at >= one.shares.length) {
      this.next = [which + 1, 0]
      return true
    }
    this.tetra.bend(one.shares[at])
    const { moved } = this.tetra
    const highest = (nodes: number[]) => nodes.reduce((top, node) => Math.max(top, moved[node * 4 + 3]), 0) * STEEL.stiffness
    one.rods.push(highest(this.rods))
    one.top.push(highest(this.others))
    this.next = [which, at + 4]
    return true
  }

  update(frame: Frame) {
    const { settings, dt } = frame
    if (!this.ready) {
      const mesh = this.load(0)
      if (mesh) this.work ??= this.tetra.solve(mesh, STEEL.poisson)
      const start = performance.now()
      while (this.work && performance.now() - start < BUDGET) if (this.work.next().done) this.solved()
      if (!this.ready) {
        frame.curve({ points: [0, 0], axes: ["Force, kN", "Time, ms"], value: "", status: `Solving, ${Math.round((this.work ? this.tetra.done : 0) * 100)}%`, note: "", about: "The stop is cut into 3,000 curved pieces. The solver looks for the ways in which they swing together." })
        return
      }
    }
    const made = [settings.speed, settings.weight].join()
    if (made !== this.made) {
      this.made = made
      this.crashes = BUMPERS.map((_, i) => crash(this.tetra, settings.speed, settings.weight, i))
      this.next = [0, 0]
      this.act()
    }
    const start = performance.now()
    while (performance.now() - start < 4 && this.look());
    const one = this.crashes[settings.bumper]
    const long = (one.shares.length - 1) * TICK * 1e3
    this.clock += dt * settings.slow
    if (this.clock > COMING + long / PACE + RESTING) this.act()
    const now = Math.min(long, Math.max(0, this.clock - COMING) * PACE)
    if (this.clock > COMING && !this.struck) {
      this.struck = true
      frame.sounds.ring(settings.bumper ? 420 : 1900, settings.bumper ? 0.05 : 0.004, Math.min(1, one.most / 5000))
    }
    this.moment = now
    const at = (now / 1e3) / TICK
    const [i, t] = [Math.min(one.shares.length - 1, Math.floor(at)), at % 1]
    const j = Math.min(one.shares.length - 1, i + 1)
    this.tetra.bend(one.shares[i].map((value, m) => value * (1 - t) + one.shares[j][m] * t))
    this.cover.update(this.tetra, settings.grow)
    this.wait -= dt
    const key = [settings.graph, settings.view, settings.bumper, made, this.next[0] > 1].join()
    if (this.wait > 0 && key === this.told) return
    this.wait = 0.08
    this.told = key
    this.tell(frame, one, i)
  }

  private tell(frame: Frame, one: Crash, i: number) {
    const { settings } = frame
    const known = this.next[0] > 1
    const other = this.crashes[1 - settings.bumper]
    const peak = ({ rods }: Crash) => rods.reduce((top, value) => Math.max(top, value), 0)
    const [mine, theirs] = [peak(one), peak(other)]
    this.most = known ? Math.max(mine, theirs, 1) : 250
    const line = (values: number[], step: number, scale: number) => values.filter((_, k) => k % step === 0).flatMap((value, k) => [k * step * (values === one.force || values === other.force ? 1 : 4) * TICK * 1e3, value * scale])
    const force = one.force[i]
    const readings = { speed: `${settings.speed} m/min`, weight: `${settings.weight} kg` }
    const time = `${this.moment.toFixed(2)} ms`
    const coming = this.clock < COMING
    const status = coming ? "The parcel is coming" : force > 0 ? `Pushes with ${(force / 1000).toFixed(1)} kN` : this.moment > one.end * 1e3 ? `Over after ${(one.end * 1e3).toFixed(1)} ms` : "Bounced off for a moment"
    const name = BUMPERS[1 - settings.bumper].name
    const compare = `${BUMPERS[settings.bumper].name}: ${(one.most / 1000).toFixed(1)} kN${known ? `, rods ${mine.toFixed(0)} MPa` : ""}, ${(one.end * 1e3).toFixed(1)} ms\n${name}: ${(other.most / 1000).toFixed(1)} kN${known ? `, rods ${theirs.toFixed(0)} MPa` : ""}, ${(other.end * 1e3).toFixed(1)} ms`
    const colors = settings.view === 0 ? { stops: css(RAINBOW), low: "0", high: `${this.most.toFixed(0)} MPa` } : { stops: css(VIRIDIS), low: "Still", high: "Moves most" }
    const common = { value: status, status, colors, readings, mark: this.moment, note: `${time} after the first touch\n${compare}` }
    if (settings.graph === 1) {
      frame.curve({
        ...common, points: line(one.rods, 1, 1), axes: ["Highest stress, MPa", "Time, ms"],
        also: [{ name: "In the stop itself", points: line(one.top, 1, 1) }, { name: `Rods with ${name.toLowerCase()}`, points: line(other.rods, 1, 1) }],
        about: "The rods bend where they leave the body, so the stress gathers there. The stop itself is hardly loaded.",
      })
      return
    }
    frame.curve({
      ...common, points: line(one.force, 3, 0.001), axes: ["Force, kN", "Time, ms"], also: [{ name: name, points: line(other.force, 3, 0.001) }],
      about: settings.bumper ? "Urethane gives way, so the blow is longer and softer." : "Steel on steel rattles: the stop swings away from the parcel and back, many times in one blow.",
    })
  }

  draw(frame: Frame) {
    const { gl } = this
    const { settings, light, tint } = frame
    const one = this.crashes[settings.bumper]
    const soft = settings.bumper === 1
    const state = {
      uTint: tint, uShift: SHIFT, uUnit: UNIT, uGrow: settings.grow, uMost: settings.view ? this.reach() : this.most / STEEL.stiffness, uMesh: settings.mesh, uGhost: 0, uCelsius: 20,
      uShow: settings.view, uStops: settings.view ? STOPS.viridis : STOPS.rainbow,
    }
    const at = Math.min(one ? one.parcel.length - 1 : 0, Math.floor(this.moment / 1e3 / TICK))
    const moved = one ? one.parcel[at] * settings.grow : 0
    const squeeze = one && soft ? Math.min(SOFT * 0.7, (one.force[at] / BUMPERS[1].stiff) * settings.grow) : 0
    const away = Math.max(0, COMING - this.clock) * 62
    const front = FRONT - (soft ? SOFT : 0) + moved - away
    const parcel: Vec3 = [0, 82 * UNIT + SHIFT[1], (front - BOX[2]) * UNIT + SHIFT[2]]
    const tools = (program: Program) => {
      this.shop.put(program, "base", base, [0, 0, 0])
      for (const x of [-52, 52]) this.shop.put(program, `rail ${x}`, rail, [x * UNIT, (82 - BOX[1]) * UNIT + SHIFT[1] - 2, -40])
      if (soft) this.shop.put(program, "pad", pad, [0, 80 * UNIT + SHIFT[1], (FRONT + (one?.force[at] ? moved - squeeze : 0) - (SOFT - squeeze) * 0.5) * UNIT])
    }
    const crates = (program: Program) => this.shop.put(program, "crate", crate, parcel)
    gl.enable(gl.DEPTH_TEST)
    light.shine(58, FLOOR, 0.1, (view, projection) => {
      const uMatrix = multiply(projection, view)
      if (this.ready) this.cover.draw({ ...state, uMatrix })
      const program = this.toolShadow.use({ ...state, uMatrix, uTurn: 0 })
      tools(program)
      crates(program)
    })
    frame.backdrop(0.55, true)
    gl.enable(gl.DEPTH_TEST)
    const show = (look: Look) => {
      const values = { ...state, ...look.world, uMatrix: look.matrix, uEye: look.eye }
      tools(light.bind(this.tool.use(values)))
      if (this.ready) this.cover.draw(values, (program) => light.bind(program))
      gl.enable(gl.BLEND)
      gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA)
      gl.depthMask(false)
      crates(this.glass.use({ uMatrix: look.matrix, uEye: look.eye, uAlong: [0, 1, 0], uSize: 1 }))
      gl.depthMask(true)
      gl.disable(gl.BLEND)
      const line = { uMatrix: look.matrix, uSize: [frame.width, frame.height], uUnit: UNIT }
      this.edges.draw({ ...line, uShift: parcel, uWidth: 1.1 * frame.ratio, uPaint: [0.55, 0.66, 0.8, 0.8] })
    }
    light.floor(show, [52, 52])
    show(light.look())
    if (one && this.moment > 0 && settings.view === 0) {
      let [best, top] = [this.rods[0], 0]
      const { moved: all, skin, mesh } = this.tetra
      for (const node of this.rods) if (all[node * 4 + 3] > top) [best, top] = [node, all[node * 4 + 3]]
      const place = skin.nodes[best] * 3
      if (top * STEEL.stiffness > 15) frame.label(`${(top * STEEL.stiffness).toFixed(0)} MPa`, [mesh.places[place] * UNIT + SHIFT[0] + 6, mesh.places[place + 1] * UNIT + SHIFT[1] + 3, mesh.places[place + 2] * UNIT + SHIFT[2]])
    }
  }

  /** The farthest movement of the moment, held steady so that the colours do not flicker. */
  private far = 0.01
  private reach() {
    if (!this.ready) return 1
    const { moved } = this.tetra
    let far = 0
    for (let i = 0; i < moved.length; i += 4) far = Math.max(far, Math.hypot(moved[i], moved[i + 1], moved[i + 2]))
    return (this.far = Math.max(far, this.far * 0.995, 1e-4))
  }
}
