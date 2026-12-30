import type { Device, Program } from "../engine/gl"
import { HEAD, PALETTE, RANDOM } from "../engine/glsl"
import type { Block, Kernel } from "../engine/kernel"
import { LIGHT, type Look } from "../engine/light"
import { clamp, multiply, type Vec3 } from "../engine/math"
import { TOOL_FRAGMENT, TOOL_SHADOW, TOOL_VERTEX } from "./lab"
import { block, BRIGHT, DARK, put, screw, STRIPES, turned, YELLOW, type Model } from "./parts"
import type { Frame, Scene } from "./scene"
import { Shop } from "./shop"
import { BLOCK, pace, plan, STOCK, STOCKS, TOOLS } from "./toolpath"

const CELLS = 240
/** Values next to each other in a row of the drawn grid, with one more on each side for the walls. */
const WIDE = CELLS + 2
const HAND = 3
const CHIPS = 150
const FLOOR = -34

/** One unit of the picture is 2 mm. The outer ring of the grid drops to the bottom and makes the walls. */
const BLOCK_VERTEX = `${HEAD}
uniform sampler2D uHeights;
uniform mat4 uMatrix;
out vec3 vWorld, vNormal;
out float vHigh;
float high(ivec2 p) { return texelFetch(uHeights, clamp(p, ivec2(0), ivec2(${CELLS - 1})), 0).r; }
void main() {
  ivec2 p = ivec2(gl_VertexID % ${WIDE}, gl_VertexID / ${WIDE}) - 1;
  ivec2 q = clamp(p, ivec2(0), ivec2(${CELLS - 1}));
  float h = high(q);
  vHigh = h;
  vec2 lean = vec2(high(q + ivec2(1, 0)) - high(q - ivec2(1, 0)), high(q + ivec2(0, 1)) - high(q - ivec2(0, 1)));
  vNormal = vec3(-lean.x, 1.0, -lean.y);
  vec2 xz = (vec2(q) - ${(CELLS - 1) / 2}) * ${(BLOCK / 2 / (CELLS - 1)).toFixed(6)};
  vWorld = vec3(xz.x, p == q ? h * 0.5 : -${(STOCK / 2).toFixed(1)}, xz.y);
  gl_Position = uMatrix * vec4(vWorld, 1.0);
}`

const BLOCK_FRAGMENT = `${HEAD}${PALETTE}${RANDOM}${LIGHT}
in vec3 vWorld, vNormal;
in float vHigh;
out vec4 color;
uniform vec3 uEye, uBase;
uniform sampler2D uNoise;
void main() {
  vec3 v = normalize(uEye - vWorld);
  vec3 face = normalize(cross(dFdx(vWorld), dFdy(vWorld)));
  face *= sign(dot(face, v));
  vec3 n = normalize(mix(normalize(vNormal), face, smoothstep(0.8, 0.45, face.y)));
  float wall = smoothstep(0.55, 0.3, face.y);
  float raw = max(step(-0.01, vHigh) * step(0.5, face.y), step(29.9, max(abs(vWorld.x), abs(vWorld.z))) * wall);
  float grain = texture(uNoise, vec2(vWorld.x * 0.02, vWorld.z * 0.9)).r - 0.5;
  float saw = texture(uNoise, vec2((vWorld.x + vWorld.z) * 0.012, vWorld.y * 0.35 + vWorld.z * 0.2 * step(0.5, face.y))).g - 0.5;
  vec3 base = uBase * mix(1.0, 0.56, raw);
  n = normalize(n + vec3(0.0, saw * 0.35, saw * 0.3) * raw + vec3(0.0, 0.0, grain * 0.1) * (1.0 - raw));
  vec3 streak = mix(vec3(0.0, 0.0, 0.07), vec3(0.0, 0.05, 0.0), wall);
  vec3 c = steel(base, mix(0.17 + grain * 0.06, 0.42, raw), vWorld, n, v, streak);
  c = mix(c, surface(base, 0.5, vWorld, n, v) * 0.8, 0.25 + 0.4 * raw);
  color = vec4(c, 1.0);
}`

/** A chip is a small curled strip. */
const CHIP_VERTEX = `${HEAD}
layout(location = 0) in vec4 aPlace;
layout(location = 1) in vec4 aTurn;
uniform mat4 uMatrix;
out vec3 vWorld, vNormal;
void main() {
  float t = float(gl_VertexID / 2) / 9.0, side = float(gl_VertexID % 2) - 0.5;
  float a = t * (3.2 + aTurn.w * 2.5), r = aPlace.w * (0.75 + 0.35 * t);
  vec3 p = vec3(cos(a) * r, side * aPlace.w * 1.3 + t * aPlace.w * 0.8, sin(a) * r);
  vec3 n = vec3(cos(a), 0.0, sin(a));
  vec3 k = normalize(aTurn.xyz);
  float g = length(aTurn.xyz), c = cos(g), s = sin(g);
  p = p * c + cross(k, p) * s + k * dot(k, p) * (1.0 - c);
  vNormal = n * c + cross(k, n) * s + k * dot(k, n) * (1.0 - c);
  vWorld = aPlace.xyz + p;
  gl_Position = uMatrix * vec4(vWorld, 1.0);
}`

const CHIP_FRAGMENT = `${HEAD}${PALETTE}${LIGHT}
in vec3 vWorld, vNormal;
out vec4 color;
uniform vec3 uEye, uBase;
void main() {
  vec3 v = normalize(uEye - vWorld);
  vec3 n = normalize(vNormal);
  n *= sign(dot(n, v) + 0.0001);
  color = vec4(steel(uBase, 0.2, vWorld, n, v, vec3(0.0)), 1.0);
}`

/** A cutter with grooves that wind around it, with its tip on the origin. */
function cutter(radius: number, long: number, teeth: number, ball: boolean): Model {
  const model: Model = []
  const [around, up] = [60, 30]
  const at = (i: number, j: number) => {
    const angle = (i / around) * Math.PI * 2
    const y = (j / up) ** (ball ? 1.6 : 1) * long
    const wave = (((angle * teeth) / (Math.PI * 2) + (y * 0.42 * teeth) / (radius * Math.PI * 2)) % 1 + 1) % 1
    const groove = y < long * 0.72 ? 1 - 0.42 * Math.exp(-(((wave - 0.3) / 0.2) ** 2)) - 0.1 * wave : 1
    const r = groove * (ball && y < radius ? Math.sqrt(Math.max(0, radius ** 2 - (radius - y) ** 2)) : radius)
    return [Math.cos(angle) * r, y, Math.sin(angle) * r]
  }
  const lean = (i: number, j: number) => {
    const [a, b] = [at(i - 1, j), at(i + 1, j)]
    const [c, d] = [at(i, Math.max(0, j - 1)), at(i, Math.min(up, j + 1))]
    const [e, f] = [b.map((x, k) => x - a[k]), d.map((x, k) => x - c[k])]
    const n = [f[1] * e[2] - f[2] * e[1], f[2] * e[0] - f[0] * e[2], f[0] * e[1] - f[1] * e[0]]
    const size = Math.hypot(...n) || 1
    return n.map((x) => x / size)
  }
  const add = (i: number, j: number) => model.push(...at(i, j), ...lean(i, j), BRIGHT, i, j)
  for (let j = 0; j < up; j++)
    for (let i = 0; i < around; i++) for (const [a, b] of [[0, 0], [1, 0], [1, 1], [0, 0], [1, 1], [0, 1]]) add(i + a, j + b)
  if (!ball)
    for (let i = 0; i < around; i++)
      for (const p of [at(i + 1, 0), at(i, 0), [0, 0.2, 0]]) model.push(...p, 0, -1, 0, DARK, 0, 0)
  return model
}

const holder = (): Model => [
  ...turned([[0, 9], [4.6, 9, 0.4], [5.6, 2.5, 0.4], [4.4, 0, 0.5], [0, 0]], BRIGHT),
  ...turned([[0, 13], [8, 13, 0.5], [8, 9, 0.5], [0, 9]], DARK),
  ...turned([[0, 36], [10, 36, 0.6], [10, 13.4, 0.6], [0, 13.4]], YELLOW),
  ...turned([[0, 60], [13, 60, 0.6], [13, 36.2, 0.6], [0, 36.2]], DARK),
]

const vise = (): Model => {
  const jaw = (way: number) => [
    ...put(block(3.4, 7.5, 27, 0.4, BRIGHT), way * 33.6, -16.5, 0),
    ...put(block(4, 9, 30, 0.7, DARK), way * 41.2, -18, 0),
    ...[-20, 0, 20].flatMap((z) => put(screw(1.5), way * 41.2, -9, z)),
  ]
  return [
    ...jaw(1), ...jaw(-1),
    ...put(block(52, 3.4, 27, 0.6, DARK), 0, -23.6, 0),
    ...put(block(52.3, 1.1, 27.3, 0.3, STRIPES), 0, -26.4, 0),
    ...put(block(60, 2.8, 36, 0.6, BRIGHT), 0, FLOOR + 3, 0),
  ]
}

type Chip = { p: number[]; v: number[]; turn: number[]; spin: number[]; size: number; age: number; curl: number }

/** A milling machine that cuts a planned path, or follows the pointer. */
export class Milling implements Scene {
  orbit = { yaw: 0.6, pitch: 0.62, distance: 142, nearest: 60, farthest: 230, low: 0.12, high: 1.5, drift: 0.02, fov: 0.62, spread: 1.4, target: [0, -4, 0] as Vec3 }
  surfaces = true
  bloom = 0.3
  settle = 700
  grab = false
  programs: Program[]
  private body: Program
  private bodyShadow: Program
  private tools: Program
  private toolShadow: Program
  private chip: Program
  private shop: Shop
  private heights: Block
  /** Whether the block has changed since its heights went to the graphics card. */
  private stale = true
  private shape: Block
  private texture: WebGLTexture
  private grids: { buffer: WebGLBuffer; count: number }[] = []
  private strips: ReturnType<Device["stream"]>
  private chips: Chip[] = []
  private paths = new Map<number, Float32Array>()
  private made = ""
  private step = 1
  private at = [-6, 0, 12]
  private last: number[] | null = null
  private turn = 0
  private busy = 0
  private power = 0
  private volume = 0
  private real = 0
  private history: number[] = []
  private wait = 0
  private hum = 0

  constructor(private device: Device, private kernel: Kernel) {
    const { gl } = device
    this.body = device.program(BLOCK_VERTEX, BLOCK_FRAGMENT)
    this.bodyShadow = device.program(BLOCK_VERTEX, TOOL_SHADOW)
    this.tools = device.program(TOOL_VERTEX, TOOL_FRAGMENT)
    this.toolShadow = device.program(TOOL_VERTEX, TOOL_SHADOW)
    this.chip = device.program(CHIP_VERTEX, CHIP_FRAGMENT)
    this.programs = [this.body, this.bodyShadow, this.tools, this.toolShadow, this.chip]
    this.shop = new Shop(device)
    this.heights = kernel.reserve(CELLS * CELLS)
    this.shape = kernel.reserve(CELLS * CELLS)
    this.texture = device.texture(CELLS, CELLS, gl.R32F, gl.NEAREST)
    this.strips = device.stream([4, 4], 1)
  }

  private build() {
    const { device } = this
    const { gl } = device
    this.grids = [1, 2].map((step) => {
      const lines = [0, ...Array.from({ length: Math.ceil(CELLS / step) }, (_, i) => 1 + i * step), CELLS, CELLS + 1].filter((value, i, all) => value !== all[i - 1])
      const order: number[] = []
      for (let j = 1; j < lines.length; j++)
        for (let i = 1; i < lines.length; i++) {
          const [a, b, c, d] = [[i - 1, j - 1], [i, j - 1], [i - 1, j], [i, j]].map(([x, y]) => lines[y] * WIDE + lines[x])
          order.push(a, c, b, b, c, d)
        }
      const buffer = gl.createBuffer()!
      device.bare()
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, buffer)
      gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, new Uint32Array(order), gl.STATIC_DRAW)
      return { buffer, count: order.length }
    })
  }

  enter() {
    this.last = null
    if (!this.grids.length) this.build()
  }

  private path(part: number) {
    let path = this.paths.get(part)
    if (!path) {
      this.kernel.call("mill_shape", part, this.shape)
      path = plan((x, y, tool) => this.kernel.call("mill_drop", this.shape, x, y, tool.width / 2, tool.ball) as number)
      this.paths.set(part, path)
    }
    return path
  }

  private fresh() {
    this.kernel.floats(this.heights).fill(0)
    this.stale = true
    this.step = 1
    this.at = [-6, 0, 12]
    this.volume = this.real = this.power = 0
    this.history = []
    this.chips = []
  }

  act(key: string, frame: Frame) {
    if (key === "reset") frame.fadeThen(() => this.fresh())
  }

  /** The place on the block under the pointer in mm, at the height of its top. */
  private under({ camera, pointer }: Frame) {
    const ray = camera.ray(pointer.x, pointer.y)
    const t = -camera.eye[1] / ray[1]
    if (t < 0) return null
    const [x, y] = [(camera.eye[0] + ray[0] * t) * 2 + BLOCK / 2, (camera.eye[2] + ray[2] * t) * 2 + BLOCK / 2]
    return Math.min(x, y) > -14 && Math.max(x, y) < BLOCK + 14 ? [x, y] : null
  }

  click(frame: Frame) {
    const place = this.under(frame)
    if (!place || frame.settings.part === HAND) return
    const volume = this.cut([...place, 2], [...place, -14], 0)
    this.throw([...place, -2], 40)
    if (volume > 0) frame.sounds.crack(1900, 0.16, 0.35, "tick")
  }

  private cut(from: number[], to: number[], tool: number) {
    const { width, ball } = TOOLS[tool]
    const volume = this.kernel.call("mill_sweep", this.heights, ...from, ...to, width / 2, ball) as number
    this.volume += volume
    this.stale = true
    return volume
  }

  private throw(at: number[], count: number) {
    for (let i = 0; i < count; i++) {
      const angle = this.turn + Math.random() * 1.6
      const fast = 25 + Math.random() * 60
      const chip = {
        p: [(at[0] - BLOCK / 2) / 2 + Math.cos(angle) * 2, at[2] / 2 + 0.6, (at[1] - BLOCK / 2) / 2 + Math.sin(angle) * 2],
        v: [Math.cos(angle) * fast, 20 + Math.random() * 50, Math.sin(angle) * fast],
        turn: [Math.random() * 6, Math.random() * 6, Math.random() * 6], spin: [0, 0, 0].map(() => (Math.random() - 0.5) * 24),
        size: 0.35 + Math.random() * 0.45, age: 0, curl: Math.random(),
      }
      if (this.chips.length < CHIPS) this.chips.push(chip)
      else this.chips[Math.floor(Math.random() * CHIPS)] = chip
    }
  }

  private fly(dt: number) {
    for (const chip of this.chips) {
      chip.age += dt
      chip.v[1] -= 190 * dt
      for (const k of [0, 1, 2]) {
        chip.p[k] += chip.v[k] * dt
        chip.turn[k] += chip.spin[k] * dt
      }
      const [x, , z] = chip.p
      const over = Math.max(Math.abs(x), Math.abs(z)) < 30
      const ground = (over ? 0 : Math.abs(x) < 60 && Math.abs(z) < 36 ? FLOOR + 5.8 : FLOOR) + 0.25
      if (chip.p[1] < ground && (!over || chip.p[1] > -3)) {
        chip.p[1] = ground
        chip.v = [chip.v[0] * 0.45, Math.abs(chip.v[1]) * 0.28, chip.v[2] * 0.45]
        chip.spin = chip.spin.map((value) => value * 0.4)
      }
    }
    this.chips = this.chips.filter((chip) => chip.age < 2.6)
  }

  update(frame: Frame) {
    const { settings, dt, pointer } = frame
    const made = [settings.part].join()
    if (made !== this.made) {
      this.made = made
      this.fresh()
    }
    const hand = settings.part === HAND
    this.grab = hand
    if (dt > 0) this.turn += dt * 21
    const stock = STOCKS[settings.metal]
    let tool = hand ? settings.tool : 0
    let gone = 0
    let spent = 0
    let status = ""
    const start = this.volume
    if (hand && dt > 0) {
      const place = pointer.active ? this.under(frame) : null
      const { feed } = pace(stock, TOOLS[tool])
      const goal = place ? [...place, pointer.held ? -settings.depth : 5] : [this.at[0], this.at[1], 12]
      const from = this.last ?? [goal[0], goal[1], 12]
      const run = Math.hypot(goal[0] - from[0], goal[1] - from[1])
      const share = Math.min(1, (520 * dt) / Math.max(run, 0.001))
      const to = [from[0] + (goal[0] - from[0]) * share, from[1] + (goal[1] - from[1]) * share, from[2] + clamp(goal[2] - from[2], -90 * dt, 140 * dt)]
      if (Math.min(from[2], to[2]) < 0) this.cut(from, to, tool)
      gone = Math.hypot(...to.map((value, k) => value - from[k]))
      spent = gone / feed
      this.last = to
      this.at = to
      status = this.at[2] < 0 ? "Cutting" : "Press on the block to cut"
    } else if (!hand && dt > 0) {
      this.last = null
      const path = this.path(settings.part)
      let left = dt * settings.speed
      for (let count = 0; count < 260 && left > 0 && this.step * 4 < path.length; count++) {
        const i = this.step * 4
        tool = path[i + 3]
        const to = [path[i], path[i + 1], path[i + 2]]
        const far = Math.hypot(...to.map((value, k) => value - this.at[k]))
        const { feed } = pace(stock, TOOLS[tool])
        const change = path[i - 1] !== tool
        const fast = this.power > 1 ? feed : feed * 3
        const most = Math.min(left * fast, 5)
        const share = change || far < 0.0001 ? 1 : Math.min(1, most / far)
        const next = this.at.map((value, k) => value + (to[k] - value) * share)
        if (!change) this.cut(this.at, next, tool)
        left -= (far * share) / fast
        spent += (far * share) / fast
        gone += far * share
        this.at = next
        if (share === 1) this.step++
      }
      const done = this.step * 4 >= path.length
      if (!done) tool = path[this.step * 4 + 3]
      else {
        this.at = [this.at[0], this.at[1], Math.min(60, this.at[2] + dt * 60)]
        tool = 1
      }
      const share = Math.round((this.step * 400) / path.length)
      status = done ? "Finished" : `${tool ? "Finishing" : "Roughing"}, ${share}%`
    }
    if (dt <= 0) return
    this.busy = tool
    const chips = this.volume - start
    const now = spent > 0 ? (chips / spent) * stock.energy : 0
    this.power += (now - this.power) * (1 - Math.exp(-dt * 7))
    this.real += spent
    if (chips > 0.5) this.throw(this.at, Math.min(5, 1 + Math.floor(chips / 60)) * (Math.random() < dt * 45 ? 1 : 0))
    this.fly(dt)
    this.hum -= dt
    if (chips > 1 && this.hum < 0) {
      this.hum = 0.13
      frame.sounds.crack(tool ? 3200 : 1500, 0.15, Math.min(0.12, 0.03 + this.power * 0.0001), null)
    }
    const { gl } = this.device
    if (this.stale) this.device.upload(this.texture, CELLS, CELLS, gl.RED, gl.FLOAT, this.kernel.floats(this.heights))
    this.stale = false
    this.wait -= dt
    if (this.wait > 0) return
    this.wait = 0.12
    this.history.push(this.power)
    if (this.history.length > 120) this.history.shift()
    const { turns, feed } = pace(stock, TOOLS[tool])
    const kilo = this.power >= 1000 ? `${(this.power / 1000).toFixed(1)} kW` : `${Math.round(this.power)} W`
    frame.curve({
      points: this.history.flatMap((value, i) => [(i - this.history.length + 1) * 0.12, value]), axes: ["Power, W", "Seconds ago"], value: `${status} · ${kilo}`, status, mark: 0,
      note: `${TOOLS[tool].name}, ${Math.round(turns).toLocaleString("en")} turns/min\n${Math.round(feed * 60).toLocaleString("en")} mm/min, ${kilo}\n${(this.volume / 1000).toFixed(0)} cm³ cut away${hand ? "" : ` in ${Math.floor(this.real / 60)} min ${Math.round(this.real % 60)} s of machine time`}`,
      about: "Power is the volume of metal cut each second times the energy that the metal needs. Hard metals need more energy and a slower tool.",
    })
  }

  draw(frame: Frame) {
    const { gl } = this.device
    const { settings, light, tint } = frame
    const state = { uTint: tint, uBase: frame.natural ? STOCKS[settings.metal].color : [0.86, 0.87, 0.89], uTurn: 0, uShow: 0, uCelsius: 20 }
    const cell = (frame.height * BLOCK) / 2 / CELLS / (2 * frame.camera.tangent * frame.camera.distance)
    const near = this.grids[frame.detail > 0.45 && cell > 2 ? 0 : 1]
    const body = (program: Program, grid = this.grids[1]) => {
      this.device.bare()
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, grid.buffer)
      program.texture("uHeights", 1, this.texture)
      gl.drawElements(gl.TRIANGLES, grid.count, gl.UNSIGNED_INT, 0)
    }
    const { width, teeth, ball } = TOOLS[this.busy]
    const tip: Vec3 = [(this.at[0] - BLOCK / 2) / 2, this.at[2] / 2, (this.at[1] - BLOCK / 2) / 2]
    const machine = (program: Program) => {
      this.shop.put(program, "vise", vise, [0, 0, 0])
      this.shop.put(program, `cutter ${this.busy}`, () => cutter(width / 4, 17, teeth, !!ball), tip, this.turn)
      this.shop.put(program, "holder", holder, [tip[0], tip[1] + 16, tip[2]], this.turn)
    }
    const flying = new Float32Array(this.chips.flatMap(({ p, turn, size, age, curl }) => [...p, size * Math.min(1, (2.6 - age) * 2), ...turn, curl]))
    if (this.chips.length) this.strips.write(flying)
    gl.enable(gl.DEPTH_TEST)
    light.shine(58, FLOOR, 0.1, (view, projection) => {
      const uMatrix = multiply(projection, view)
      body(this.bodyShadow.use({ ...state, uMatrix }))
      machine(this.toolShadow.use({ ...state, uMatrix }))
    })
    frame.backdrop(0.55, true)
    gl.enable(gl.DEPTH_TEST)
    const show = (look: Look) => {
      const values = { ...state, ...look.world, uMatrix: look.matrix, uEye: look.eye }
      body(light.bind(this.body.use(values)).texture("uNoise", 0, frame.noise), look.eye[1] > FLOOR ? near : undefined)
      machine(light.bind(this.tools.use(values)))
      if (this.chips.length) {
        light.bind(this.chip.use(values))
        this.strips.bind()
        gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 20, this.chips.length)
      }
      this.device.bare()
    }
    light.floor(show, [66, 42])
    this.device.bare()
    show(light.look())
  }
}

