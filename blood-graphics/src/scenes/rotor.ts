import type { Device, Program } from "../engine/gl"
import { HEAD } from "../engine/glsl"
import type { Kernel } from "../engine/kernel"
import type { Look } from "../engine/light"
import { multiply, type Vec3 } from "../engine/math"
import { TOOL_FRAGMENT, TOOL_SHADOW, TOOL_VERTEX } from "./lab"
import { block, BRIGHT, circle, DARK, KNURL, put, screw, STRIPES, turned, YELLOW, type Model } from "./parts"
import { DISC, HELD, LONG, NODES, PLACES, Rotating } from "./rotating"
import type { Frame, Scene } from "./scene"
import { Shop } from "./shop"

/** One unit of the picture is 10 mm. */
const HALF = LONG * 50
const FLOOR = -27
const FASTEST = 12000
/** The picture shows the motion this many times slower. */
const SLOW = 60
/** Weight that a tap adds, in kg m, and how far from the axis it sits in m. */
const TAP = 1.5e-4
const RIM = 0.08
const SPRINGS = [3e6, 1.2e7, 5e7]

/** Draws a model whose axis is y along the shaft, which bends and turns. Without `uRigid` every ring follows the shaft at its own place. */
const VERTEX = `${HEAD}
layout(location = 0) in vec3 aPlace;
layout(location = 1) in vec3 aNormal;
layout(location = 2) in vec3 aLook;
uniform mat4 uMatrix;
uniform vec4 uBends[${NODES}];
uniform vec3 uPlace;
uniform float uTurn, uGrow, uRigid, uStill;
out vec3 vNormal, vWorld;
out vec2 vSpot;
flat out float vFinish;
void bend(float x, out vec2 move, out vec2 lean) {
  float at = clamp((x + ${HALF.toFixed(1)}) / ${((HALF * 2) / (NODES - 1)).toFixed(3)}, 0.0, ${NODES - 1}.0);
  int i = min(int(at), ${NODES - 2});
  float t = at - float(i), l = ${(LONG / (NODES - 1)).toFixed(4)};
  vec4 a = uBends[i], b = uBends[i + 1];
  float t2 = t * t, t3 = t2 * t;
  move = a.xy * (2.0 * t3 - 3.0 * t2 + 1.0) + a.zw * l * (t3 - 2.0 * t2 + t) + b.xy * (3.0 * t2 - 2.0 * t3) + b.zw * l * (t3 - t2);
  lean = (a.xy * (6.0 * t2 - 6.0 * t) + b.xy * (6.0 * t - 6.0 * t2)) / l + a.zw * (3.0 * t2 - 4.0 * t + 1.0) + b.zw * (3.0 * t2 - 2.0 * t);
}
void main() {
  float x = uPlace.x + aPlace.y;
  vec2 move = vec2(0.0), lean = vec2(0.0);
  if (uStill < 0.5) bend(uRigid > 0.5 ? uPlace.x : x, move, lean);
  move *= uGrow * 100.0;
  lean *= uGrow;
  vec2 r = aPlace.xz, n = aNormal.xz;
  vec3 p = vec3(x - dot(lean, r), r + move + lean * (uRigid > 0.5 ? aPlace.y : 0.0));
  vec3 m = vec3(aNormal.y - dot(lean, n), n + lean * aNormal.y);
  float c = cos(uTurn), s = sin(uTurn);
  mat2 turn = mat2(c, s, -s, c);
  p.yz = turn * p.yz;
  m.yz = turn * m.yz;
  vWorld = p + vec3(0.0, uPlace.yz);
  vNormal = m;
  vSpot = aLook.yz;
  vFinish = aLook.x;
  gl_Position = uMatrix * vec4(vWorld, 1.0);
}`

const shaft = (): Model => {
  const rings = 64
  const outline = Array.from({ length: rings + 1 }, (_, i): [number, number] => [1.5, HALF - (i / rings) * HALF * 2])
  return [...turned([[0, HALF], ...outline, [0, -HALF]], BRIGHT, 40)]
}

const spun = (model: Model, angle: number) => {
  const [c, s] = [Math.cos(angle), Math.sin(angle)]
  const out = [...model]
  for (let i = 0; i < out.length; i += 9) for (const k of [0, 3]) [out[i + k], out[i + k + 2]] = [out[i + k] * c - out[i + k + 2] * s, out[i + k] * s + out[i + k + 2] * c]
  return out
}

/** A wheel with a ring of blades, as in a turbine. */
const disc = (): Model => {
  const [r, h] = [DISC.radius * 100, DISC.thick * 50]
  const blade = put(block(1.5, 0.95, 0.2, 0.08, BRIGHT), r + 0.9, 0, 0)
  for (let i = 0; i < blade.length; i += 9) for (const k of [0, 3]) {
    const [y, z] = [blade[i + k + 1], blade[i + k + 2]]
    ;[blade[i + k + 1], blade[i + k + 2]] = [y * 0.82 - z * 0.57, y * 0.57 + z * 0.82]
  }
  return [
    ...turned([[0, 2.6], [2.8, 2.6, 0.3], [3.1, h + 0.3, 0.4], [r - 2.4, h * 0.55, 0.5], [r - 1.9, h, 0.2], [r, h, 0.2], [r, -h, 0.2], [r - 1.9, -h, 0.2], [r - 2.4, -h * 0.55, 0.5], [3.1, -h - 0.3, 0.4], [2.8, -2.6, 0.3], [0, -2.6]], BRIGHT),
    ...circle(8, 4.9, h * 0.72, 0.42),
    ...Array.from({ length: 36 }, (_, i) => spun(blade, (i / 36) * Math.PI * 2)).flat(),
  ]
}

const weight = (): Model => [...put(screw(0.75), RIM * 100 + 0.6, DISC.thick * 50, 0), ...put(turned([[0, 0.5], [1.15, 0.5, 0.12], [1.15, 0]], YELLOW, 28), RIM * 100 + 0.6, DISC.thick * 50, 0)]

const collar = (): Model => [
  ...turned([[1.7, 2], [4.6, 2, 0.4], [4.6, -2, 0.4], [1.7, -2]], DARK),
  ...turned([[1.55, 2.1], [2.7, 2.1, 0.15], [2.7, 1.6]], BRIGHT),
  ...turned([[2.7, -1.6], [2.7, -2.1, 0.15], [1.55, -2.1]], BRIGHT),
]

const motor = (): Model => [
  ...turned([[0, 10], [7, 10, 0.8], [7, -7, 0.8], [0, -7]], YELLOW),
  ...turned([[0, 11.2], [4.4, 11.2, 0.4], [4.4, 9]], DARK),
  ...[-5, -2.5, 0, 2.5, 5].flatMap((y) => turned([[6.9, y + 0.4], [7.6, y + 0.4, 0.15], [7.6, y - 0.4, 0.15], [6.9, y - 0.4]], DARK)),
]

const coupling = (): Model => turned([[0, 2.4], [2.5, 2.4, 0.2], [2.5, -2.4, 0.2], [0, -2.4]], KNURL)

const X = (node: number) => (node / (NODES - 1)) * HALF * 2 - HALF

const bed = (): Model => [
  ...put(block(64, 2.2, 17, 0.6, DARK), -7, FLOOR + 2.4, 0),
  ...put(block(64.3, 1, 17.3, 0.3, STRIPES), -7, FLOOR + 3.2, 0),
  ...HELD.flatMap((node) => [
    ...put(block(2.4, 8.6, 5, 0.5, DARK), X(node), -12.2, 0),
    ...put(block(4, 1.2, 9, 0.4, BRIGHT), X(node), FLOOR + 5.6, 0),
    ...[-7, 7].flatMap((z) => put(screw(0.8), X(node), FLOOR + 6.7, z)),
  ]),
  ...put(block(6.5, 7.2, 5.5, 0.5, DARK), -HALF - 14, -13.4, 0),
]

type Weight = { disc: number; x: number; y: number; made: boolean }

/** A shaft with discs that shakes when their weight is not even. */
export class Rotor implements Scene {
  orbit = { yaw: 0.5, pitch: 0.3, distance: 112, nearest: 45, farthest: 190, low: 0.03, high: 1.4, drift: 0.03, fov: 0.62, spread: 1.25, target: [-4, -7, 0] as Vec3 }
  surfaces = true
  bloom = 0.3
  programs: Program[]
  private turning: Program
  private turningShadow: Program
  private tools: Program
  private toolShadow: Program
  private shop: Shop
  private rotating: Rotating
  private weights: Weight[] = []
  private bends = new Float32Array(NODES * 4)
  private rpm = 0
  private angle = 0
  private made = ""
  private points: number[] = []
  private critical: number[] = []
  private wait = 0

  constructor(private device: Device, kernel: Kernel) {
    this.turning = device.program(VERTEX, TOOL_FRAGMENT)
    this.turningShadow = device.program(VERTEX, TOOL_SHADOW)
    this.tools = device.program(TOOL_VERTEX, TOOL_FRAGMENT)
    this.toolShadow = device.program(TOOL_VERTEX, TOOL_SHADOW)
    this.programs = [this.turning, this.turningShadow, this.tools, this.toolShadow]
    this.shop = new Shop(device)
    this.rotating = new Rotating(kernel)
  }

  enter() {
    this.made = ""
  }

  private uneven(disc: number): [number, number] {
    const here = this.weights.filter((weight) => weight.disc === disc)
    return [here.reduce((sum, { x }) => sum + x, 0), here.reduce((sum, { y }) => sum + y, 0)]
  }

  /** Every disc is a little uneven from the start, as real ones are. */
  private fresh(count: number) {
    this.weights = Array.from({ length: count }, (_, disc) => ({ disc, x: TAP * Math.cos(disc * 2.1), y: TAP * Math.sin(disc * 2.1), made: false }))
  }

  act(key: string, frame: Frame) {
    if (key !== "balance") return
    PLACES[frame.settings.discs].forEach((_, disc) => {
      const [x, y] = this.uneven(disc)
      if (Math.hypot(x, y) > 1e-7) this.weights.push({ disc, x: -x, y: -y, made: true })
    })
    this.made = this.made.split("|")[0] + "|new"
    frame.sounds.ring(2100, 0.004, 0.4)
  }

  click(frame: Frame) {
    const { camera, pointer, settings } = frame
    const ray = camera.ray(pointer.x, pointer.y)
    let nearest = Infinity
    let hit: Weight | null = null
    PLACES[settings.discs].forEach((node, disc) => {
      const t = (X(node) + (camera.eye[0] > X(node) ? 1 : -1) - camera.eye[0]) / ray[0]
      const [y, z] = [camera.eye[1] + ray[1] * t, camera.eye[2] + ray[2] * t]
      if (t < 0 || t > nearest || Math.hypot(y, z) > 13) return
      nearest = t
      const angle = Math.atan2(z, y) - this.angle
      hit = { disc, x: TAP * Math.cos(angle), y: TAP * Math.sin(angle), made: false }
    })
    if (!hit) return
    this.weights.push(hit)
    this.made = this.made.split("|")[0] + "|new"
    frame.sounds.ring(1250, 0.002, 0.7)
  }

  update(frame: Frame) {
    const { settings, dt } = frame
    const { rotating } = this
    const discs = PLACES[settings.discs]
    const made = [settings.discs, settings.bearings, settings.damping].join()
    if (this.made !== made) {
      if (this.weights.some(({ disc }) => disc >= discs.length) || new Set(this.weights.map(({ disc }) => disc)).size !== discs.length) this.fresh(discs.length)
      this.made = made
      rotating.load({ discs, weights: discs.map((_, i) => this.uneven(i)), stiff: SPRINGS[settings.bearings], damping: settings.damping * 60 })
      this.points = []
      for (let rpm = 0; rpm <= FASTEST; rpm += 60) this.points.push(rpm, rotating.widest(rpm))
      this.critical = []
      for (let i = 3; i + 2 < this.points.length; i += 2)
        if (this.points[i] > this.points[i - 2] && this.points[i] >= this.points[i + 2] && this.points[i] > 3) this.critical.push(this.points[i - 1])
      this.wait = 0
    }
    if (dt <= 0) return
    const gap = settings.speed - this.rpm
    this.rpm += Math.sign(gap) * Math.min(Math.abs(gap), 1500 * dt)
    this.angle = (this.angle + (this.rpm / 60 / SLOW) * Math.PI * 2 * dt) % (Math.PI * 2)
    const now = rotating.at(this.rpm)
    const ease = 1 - Math.exp(-dt * 5)
    for (let i = 0; i < now.length; i++) this.bends[i] += (now[i] - this.bends[i]) * ease
    this.wait -= dt
    if (this.wait > 0) return
    this.wait = 0.1
    let widest = 0
    for (let n = 0; n < NODES; n++) widest = Math.max(widest, Math.hypot(this.bends[n * 4], this.bends[n * 4 + 1]) * 1e6)
    const near = this.critical.some((speed) => Math.abs(speed - this.rpm) < 250)
    const status = this.rpm < 30 ? "Standing still" : widest < 4 ? "Runs smoothly" : near ? "At a critical speed" : widest > 60 ? "Shakes hard" : "Shakes a little"
    const round = (value: number) => Math.round(value).toLocaleString("en")
    frame.curve({
      points: this.points, axes: ["Movement, µm", "Turns per minute"], mark: Math.round(this.rpm / 60), value: `${status} · ${round(widest)} µm`, status,
      note: `${round(this.rpm)} turns/min\nMoves ${round(widest)} µm from its middle${this.critical.length ? `\nCritical at ${this.critical.map(round).join(" and ")}` : ""}`,
      about: "At a critical speed every push of the uneven weight comes in step with the swing of the shaft. Above it the heavy side turns inwards and the shaft calms down.",
      tip: near ? "Speed up past this point, or press Balance." : undefined,
    })
  }

  /** How many times larger the movement is drawn, less when it is wide. */
  private grow(show: number) {
    let widest = 0
    for (let n = 0; n < NODES; n++) widest = Math.max(widest, Math.hypot(this.bends[n * 4], this.bends[n * 4 + 1]))
    const wide = widest * show * 100
    return wide > 0.0001 ? show * ((3.6 * Math.tanh(wide / 3.6)) / wide) : show
  }

  draw(frame: Frame) {
    const { gl } = this.device
    const { settings, light, tint } = frame
    const discs = PLACES[settings.discs]
    const grow = this.grow(settings.grow)
    const state = { uTint: tint, uShow: 0, uCelsius: 20, uTurn: 0, uBends: this.bends, uGrow: grow }
    const turning = (program: Program) => {
      const { shop, angle } = this
      program.use({ uRigid: 0, uStill: 0 })
      shop.put(program, "shaft", shaft, [0, 0, 0], angle)
      program.use({ uRigid: 1 })
      discs.forEach((node) => shop.put(program, "disc", disc, [X(node), 0, 0], angle))
      program.use({ uStill: 1 })
      HELD.forEach((node) => shop.put(program, "collar", collar, [X(node), 0, 0]))
      shop.put(program, "motor", motor, [-HALF - 15, 0, 0])
      shop.put(program, "coupling", coupling, [-HALF - 2, 0, 0], angle)
    }
    const heavy = (program: Program) => {
      program.use({ uRigid: 1, uStill: 0 })
      for (const { disc, x, y } of this.weights) if (disc < discs.length) this.shop.put(program, "weight", weight, [X(discs[disc]), 0, 0], this.angle + Math.atan2(y, x))
    }
    gl.enable(gl.DEPTH_TEST)
    light.shine(64, FLOOR, 0.1, (view, projection) => {
      const uMatrix = multiply(projection, view)
      turning(this.turningShadow.use({ ...state, uMatrix }))
      this.shop.put(this.toolShadow.use({ ...state, uMatrix }), "bed", bed, [0, 0, 0])
    })
    frame.backdrop(0.55, true)
    gl.enable(gl.DEPTH_TEST)
    const show = (look: Look) => {
      const values = { ...state, ...look.world, uMatrix: look.matrix, uEye: look.eye }
      const program = light.bind(this.turning.use(values))
      turning(program)
      heavy(program)
      this.shop.put(light.bind(this.tools.use(values)), "bed", bed, [0, 0, 0])
      this.device.bare()
    }
    light.floor(show, [74, 25])
    this.device.bare()
    show(light.look())
  }
}

