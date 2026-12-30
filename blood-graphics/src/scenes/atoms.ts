import type { Vec3 } from "../engine/math"
import type { Device, Program } from "../engine/gl"
import { HEAD, PALETTE } from "../engine/glsl"
import type { Look } from "../engine/light"
import { BALL, BALL_SHADOW, BALL_SIZE } from "../engine/metal"
import type { Block, Kernel } from "../engine/kernel"
import { pitch } from "./elements"
import type { Frame, Scene } from "./scene"

const CAPACITY = 4800
const PAIRS = 100000
const COLUMNS = 160
const ROWS = 60
const DOTS = 110
const FEWEST = 44
const MELTING = [660, 650, 455]
const REACH = [3.45, 3.8, 3.6]
/** Where the simulated crystals melt, in kelvin. They are tiny and mostly surface, so they melt sooner than real metal. */
const SOFTENS = [720, 510, 400]
/** Bond lengths and cut-offs of the potential in angstroms, for Al-Al, Al-Mg and Mg-Mg pairs. They give the measured cells. */
export const REST = [2.8351, 3.024, 3.2134, 4.75, 4.85, 4.95]
const STEP = 0.004
const SKIN = 0.8
/** Picoseconds that pass in one second at full speed. */
const PACE = 0.5

const CELLS: { name: string; a: number; c: number; bond: string; edges: Vec3[]; corner: Vec3 }[] = [
  { name: "Aluminium, face-centred cubic", a: 4.04958, c: 4.04958, bond: "2.86 Å", edges: [[1, 0, 0], [0, 0, 1]], corner: [3, 3, 3] },
  { name: "Magnesium, hexagonal", a: 3.20927, c: 5.21033, bond: "3.20 Å", edges: [[1, 0, 0], [0.5, 0, 0.8660254]], corner: [0, 2, 0] },
  { name: "Mg17Al12, body-centred cubic", a: 10.544, c: 10.544, bond: "2.64 Å", edges: [[1, 0, 0], [0, 0, 1]], corner: [-0.5, 1.5, -0.5] },
]

const LINE_VERTEX = `${HEAD}
layout(location = 0) in vec3 aPlace;
uniform mat4 uMatrix;
void main() { gl_Position = uMatrix * vec4(aPlace, 1.0); }`

const LINE_FRAGMENT = `${HEAD}
out vec4 color;
uniform float uStrength;
void main() { color = vec4(vec3(0.75, 0.95, 1.0) * uStrength, 1.0); }`

const FETCH = `
uniform sampler2D uState;
uniform mat4 uMatrix, uView;
uniform vec3 uEye;
uniform float uPixels;
void atom(int i, out vec4 place, out vec4 motion) {
  ivec2 at = ivec2((i * 2) % ${COLUMNS}, (i * 2) / ${COLUMNS});
  place = texelFetch(uState, at, 0);
  motion = texelFetch(uState, at + ivec2(1, 0), 0);
}
vec3 element(float kind, vec3 p, float speed) {
  float shade = length(p) * 0.012 + (p.y + p.x * 0.6) * 0.008;
  vec3 c = mix(tint(0.66 + shade), tint(0.12 + shade), kind);
  vec3 hot = tint(0.86) * 1.5 + vec3(0.6, 0.2, 0.05);
  return mix(c, hot, smoothstep(9.0, 34.0, speed) * 0.85);
}`

const BODY_VERTEX = `${HEAD}${PALETTE}${FETCH}
out vec3 vColor;
out vec3 vCentre;
out float vRadius;
uniform mat4 uProjection;
void main() {
  vec4 place, motion;
  atom(gl_VertexID, place, motion);
  float radius = 0.8 * motion.w;
  vec4 view = uView * vec4(place.xyz, 1.0);
  vCentre = view.xyz;
  vRadius = radius;
  vColor = element(place.w, place.xyz, length(motion.xyz));
  gl_Position = motion.w < 0.02 ? vec4(2.0, 2.0, 2.0, 1.0) : uProjection * view;
  gl_PointSize = 2.0 * radius * uPixels / max(-view.z, 0.1) + 1.0;
}`

const BODY_FRAGMENT = `${HEAD}
in vec3 vColor;
in vec3 vCentre;
in float vRadius;
out vec4 color;
uniform mat4 uProjection;
void main() {
  vec2 q = gl_PointCoord * 2.0 - 1.0;
  q.y = -q.y;
  float r2 = dot(q, q);
  if (r2 > 1.0) discard;
  vec3 n = vec3(q, sqrt(1.0 - r2));
  vec4 clip = uProjection * vec4(vCentre + n * vRadius * 0.94, 1.0);
  gl_FragDepth = clip.z / clip.w * 0.5 + 0.5;
  float rim = pow(1.0 - n.z, 2.6);
  float key = max(dot(n, normalize(vec3(-0.5, 0.75, 0.6))), 0.0);
  float shine = pow(max(dot(reflect(vec3(0.0, 0.0, -1.0), n), normalize(vec3(-0.5, 0.75, 0.6))), 0.0), 40.0);
  color = vec4(vColor * (0.02 + key * 0.05 + rim * 0.42) + shine * 0.25, 1.0);
}`

const BALL_VERTEX = `${HEAD}${PALETTE}${FETCH.replace("uniform float uPixels;\n", "")}${BALL_SIZE}
out vec3 vColor, vCentre, vGlow;
out float vRadius;
uniform mat4 uProjection;
void main() {
  vec4 place, motion;
  atom(gl_VertexID, place, motion);
  float speed = length(motion.xyz);
  vec4 view = uView * vec4(place.xyz, 1.0);
  vCentre = view.xyz;
  vRadius = mix(1.28, 1.44, place.w) * motion.w;
  vColor = element(place.w, place.xyz * 0.22, speed) * 0.85 + 0.04;
  vGlow = tint(0.86) * smoothstep(14.0, 44.0, speed) * 0.7;
  gl_Position = motion.w < 0.02 ? vec4(2.0, 2.0, 2.0, 1.0) : uProjection * view;
  gl_PointSize = ballSize(vRadius, -view.z);
}`

const DOT_VERTEX = `${HEAD}${PALETTE}${FETCH}
uniform float uAperture, uFocus, uRatio, uDots;
out vec3 vColor;
void main() {
  vec4 place, motion;
  atom(gl_InstanceID, place, motion);
  float k = float(gl_VertexID) + 0.5;
  float y = 1.0 - 2.0 * k / uDots;
  float ring = sqrt(1.0 - y * y);
  float turn = k * 2.39996323 + float(gl_InstanceID);
  vec3 n = vec3(cos(turn) * ring, y, sin(turn) * ring);
  vec3 p = place.xyz + n * 0.95 * motion.w;
  vec3 toward = normalize(uEye - p);
  float facing = dot(n, toward);
  vec4 view = uView * vec4(p, 1.0);
  float depth = -view.z;
  float blur = abs(depth - uFocus) / depth * uAperture;
  float size = clamp(0.085 * sqrt(${DOTS}.0 / uDots) * uPixels / depth, 0.9 * uRatio, 5.0 * uRatio);
  float wide = size + blur;
  gl_Position = facing < 0.02 || motion.w < 0.05 ? vec4(2.0, 2.0, 2.0, 1.0) : uMatrix * vec4(p, 1.0);
  gl_PointSize = wide;
  float sun = max(dot(n, normalize(vec3(-0.45, 0.8, 0.4))), 0.0);
  float edge = pow(1.0 - facing, 2.0);
  float fade = clamp(1.35 - (depth - uFocus) / 60.0, 0.15, 1.5);
  vec3 c = element(place.w, p, length(motion.xyz));
  vColor = c * (0.5 + 2.4 * sun + 2.2 * edge) * fade * (size * size) / (wide * wide);
}`

const DOT_FRAGMENT = `${HEAD}
in vec3 vColor;
out vec4 color;
void main() {
  vec2 q = gl_PointCoord * 2.0 - 1.0;
  float r = dot(q, q);
  if (r > 1.0) discard;
  color = vec4(vColor * smoothstep(1.0, 0.55, r), 1.0);
}`

const BOND_VERTEX = `${HEAD}${PALETTE}${FETCH}
layout(location = 0) in uint aPair;
out vec3 vColor;
out float vSide;
uniform float uReach;
void main() {
  vec4 a, b, ma, mb;
  int i = int(aPair & 65535u);
  int j = int(aPair >> 16u);
  atom(i, a, ma);
  atom(j, b, mb);
  float t = float(gl_VertexID >> 1);
  float side = float(gl_VertexID & 1) * 2.0 - 1.0;
  vec3 along = b.xyz - a.xyz;
  vec3 p = a.xyz + along * mix(0.24, 0.76, t);
  vec3 across = normalize(cross(along, uEye - p));
  float size = min(ma.w, mb.w) * smoothstep(uReach, uReach * 0.94, length(along));
  p += across * side * 0.13 * size;
  gl_Position = size < 0.1 ? vec4(2.0, 2.0, 2.0, 1.0) : uMatrix * vec4(p, 1.0);
  vSide = side;
  float far = clamp(1.3 - (distance(uEye, p) - length(uEye)) / 45.0, 0.08, 1.4);
  float tight = clamp((uReach - length(along)) / (uReach * 0.16), 0.0, 1.8);
  vColor = mix(element(a.w, a.xyz, length(ma.xyz)), element(b.w, b.xyz, length(mb.xyz)), t) * far * tight * tight;
}`

const BOND_FRAGMENT = `${HEAD}
in vec3 vColor;
in float vSide;
out vec4 color;
void main() { color = vec4(vColor * (1.0 - vSide * vSide) * 0.75, 1.0); }`

export class Atoms implements Scene {
  orbit = { yaw: 0.7, pitch: 0.42, distance: 92, nearest: 28, farthest: 220, low: -1.35, high: 1.35, drift: 0.09, fov: 0.72 }
  bloom = 0.42
  settle = 60
  programs: Program[]
  private body: Program
  private dots: Program
  private bonds: Program
  private balls: Program
  private shadow: Program
  private lines: Program
  private lineBuffer!: WebGLBuffer
  private lineArray!: WebGLVertexArrayObject
  private extent: Vec3 = [0, 0, 0]
  private count = 0
  private state!: Block
  private goal!: Block
  private grid!: Block
  private next!: Block
  private pairs!: Block
  private texture!: WebGLTexture
  private buffer!: WebGLBuffer
  private array!: WebGLVertexArrayObject
  private near!: Block
  private work!: Block
  private force!: Block
  private rest!: Block
  private out!: Block
  private made = 0
  private close = 0
  private wait = 0
  private slack = 0
  private left = 0
  private cost = 0.6
  private shown = -1
  private kelvin = 293
  private hours = 0
  private touched = false
  private leaving = false
  private told = 0

  constructor(private device: Device, private kernel: Kernel) {
    this.body = device.program(BODY_VERTEX, BODY_FRAGMENT)
    this.dots = device.program(DOT_VERTEX, DOT_FRAGMENT)
    this.bonds = device.program(BOND_VERTEX, BOND_FRAGMENT)
    this.lines = device.program(LINE_VERTEX, LINE_FRAGMENT)
    this.balls = device.program(BALL_VERTEX, BALL)
    this.shadow = device.program(BALL_VERTEX, BALL_SHADOW)
    this.programs = [this.body, this.dots, this.bonds, this.lines, this.balls, this.shadow]
  }

  enter() {
    const { kernel, device } = this
    const { gl } = device
    if (!this.state) {
      this.state = kernel.reserve(CAPACITY * 8)
      this.goal = kernel.reserve(CAPACITY * 4)
      this.grid = kernel.reserve(24 ** 3)
      this.next = kernel.reserve(CAPACITY)
      this.pairs = kernel.reserve(26000)
      this.near = kernel.reserve(PAIRS)
      this.work = kernel.reserve(PAIRS * 5)
      this.force = kernel.reserve(CAPACITY * 4)
      this.rest = kernel.reserve(6)
      this.out = kernel.reserve(3)
      kernel.floats(this.rest).set(REST)
      this.texture = device.texture(COLUMNS, ROWS, gl.RGBA32F, gl.NEAREST)
      this.buffer = gl.createBuffer()
      this.array = gl.createVertexArray()
      gl.bindVertexArray(this.array)
      gl.bindBuffer(gl.ARRAY_BUFFER, this.buffer)
      gl.bufferData(gl.ARRAY_BUFFER, this.pairs.count * 4, gl.DYNAMIC_DRAW)
      gl.enableVertexAttribArray(0)
      gl.vertexAttribIPointer(0, 1, gl.UNSIGNED_INT, 0, 0)
      gl.vertexAttribDivisor(0, 1)
      this.lineBuffer = gl.createBuffer()
      this.lineArray = gl.createVertexArray()
      gl.bindVertexArray(this.lineArray)
      gl.bindBuffer(gl.ARRAY_BUFFER, this.lineBuffer)
      gl.enableVertexAttribArray(0)
      gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 0, 0)
      gl.bindVertexArray(null)
    }
  }

  click(frame: Frame) {
    const { camera, pointer } = frame
    const ray = camera.ray(pointer.x, pointer.y)
    if (!this.kernel.call("atoms_kick", this.atoms, ...camera.eye, ...ray, 85, 4)) return
    this.touched = true
    this.hours = 0
    const [stiffness, density, loss] = [[70, 2.7, 0.0003], [45, 1.74, 0.006], [77, 2.06, 0.004]][this.shown]
    frame.sounds.ring(pitch(stiffness, density, 180, 10), loss, 0.8)
  }

  act(_key: string, frame: Frame) {
    this.leave(frame)
  }

  private leave(frame: Frame) {
    if (this.leaving) return
    this.leaving = true
    frame.fadeThen(() => this.load(frame.settings))
  }

  private get atoms() {
    return { at: this.state.at, count: this.count * 8 }
  }

  private get forces() {
    return { at: this.force.at, count: this.count * 4 }
  }

  /** The temperature of the simulation that stands for a real one, so that both melt at the same setting. */
  private wanted(settings: Record<string, number>) {
    return ((settings.temperature + 273) * SOFTENS[settings.structure]) / (MELTING[settings.structure] + 273)
  }

  private load(settings: Record<string, number>) {
    const { kernel } = this
    const count = this.count = kernel.call("atoms_lattice", this.goal, settings.structure)
    const goal = kernel.floats(this.goal)
    this.extent = [0, 0, 0]
    for (let i = 0; i < count; i++) for (let k = 0; k < 3; k++) this.extent[k] = Math.max(this.extent[k], Math.abs(goal[i * 4 + k]))
    const state = kernel.floats(this.state)
    state.fill(0)
    for (let i = 0; i < count; i++) {
      state.set(goal.subarray(i * 4, i * 4 + 4), i * 8)
      state[i * 8 + 7] = 1
    }
    this.shown = settings.structure
    this.kelvin = this.wanted(settings)
    kernel.call("atoms_warm", this.atoms, Math.min(this.kelvin, SOFTENS[this.shown] * 0.95) * 2, Math.floor(Math.random() * 1e6))
    this.list()
    kernel.call("atoms_forces", this.atoms, this.forces, this.close4, this.work, this.rest)
    this.wait = this.hours = this.left = 0
    this.touched = this.leaving = false
    this.orbit.distance = 92 * Math.max(1, this.extent[1] / 17.5)
  }

  private get close4() {
    return { at: this.near.at, count: this.close }
  }

  private pair(out: Block, reach: number) {
    return this.kernel.call("atoms_bonds", this.atoms, this.grid, { at: this.next.at, count: this.count }, out, reach)
  }

  private list() {
    const made = this.pair({ at: this.near.at, count: PAIRS - 4 }, REST[5] + SKIN)
    this.close = Math.ceil(made / 4) * 4
    this.kernel.words(this.near).fill(0, made, this.close)
    this.slack = 0
  }

  update(frame: Frame) {
    const { settings, dt } = frame
    const { kernel, device } = this
    const { gl } = device
    if (this.shown < 0) this.load(settings)
    if (this.shown !== settings.structure) this.leave(frame)
    this.hours += dt
    if (settings.cycle && !this.touched && !this.leaving && settings.temperature < MELTING[this.shown] && this.hours > 14) {
      this.hours = 0
      frame.report("structure", (settings.structure + 1) % 3)
    }
    const out = kernel.floats(this.out)
    if (dt > 0 && !this.leaving) {
      this.kelvin += (this.wanted(settings) - this.kelvin) * Math.min(1, dt * 2)
      this.left = Math.min(this.left + (dt * PACE * settings.speed) / 100 / STEP, Math.max(1, Math.floor((4 + 3 * frame.detail) / this.cost)))
      const steps = Math.floor(this.left)
      this.left -= steps
      const start = performance.now()
      for (let i = 0; i < steps; i++) {
        if (this.slack > SKIN * 0.45) this.list()
        kernel.call("atoms_step", this.atoms, this.forces, this.close4, this.work, this.rest, this.out, STEP, this.kelvin, 0.006)
        this.slack += kernel.floats(this.out)[2] * STEP
      }
      if (steps) this.cost += ((performance.now() - start) / steps - this.cost) * 0.1
    }
    if (!settings.bonds || settings.look !== 1) this.wait = 0
    else if (--this.wait <= 0) {
      this.wait = 4
      this.made = this.pair(this.pairs, REACH[this.shown])
      gl.bindBuffer(gl.ARRAY_BUFFER, this.buffer)
      gl.bufferSubData(gl.ARRAY_BUFFER, 0, kernel.words(this.pairs, this.made))
    }
    device.upload(this.texture, COLUMNS, ROWS, gl.RGBA, gl.FLOAT, kernel.floats(this.state))
    if (!Number.isFinite(out[0])) this.leave(frame)
    this.told += dt
    if (this.told > 0.25) {
      this.told = 0
      const real = (out[0] / SOFTENS[this.shown]) * (MELTING[this.shown] + 273) - 273
      this.reading = `${Math.round(real / 10) * 10} °C`
    }
  }

  private reading = ""

  draw(frame: Frame) {
    const { device } = this
    const { gl } = device
    const { camera, settings } = frame
    if (settings.look !== 0) frame.backdrop(1)
    const pixels = (0.5 * frame.height) / camera.tangent
    const shared = {
      uMatrix: camera.matrix, uView: camera.view, uProjection: camera.projection, uEye: camera.eye,
      uTint: frame.tint, uPixels: pixels, uReach: REACH[this.shown],
    }
    gl.enable(gl.DEPTH_TEST)
    gl.depthMask(true)
    device.bare()
    if (settings.look === 0) this.metal(frame, pixels)
    else {
      this.body.use(shared).texture("uState", 0, this.texture)
      gl.drawArrays(gl.POINTS, 0, this.count)
    }
    gl.depthMask(false)
    gl.enable(gl.BLEND)
    gl.blendFunc(gl.ONE, gl.ONE)
    if (settings.bonds && settings.look === 1) {
      this.bonds.use(shared).texture("uState", 0, this.texture)
      gl.bindVertexArray(this.array)
      gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, this.made)
      device.bare()
    }
    const dots = Math.max(FEWEST, Math.round(DOTS * frame.detail))
    if (settings.look === 1) this.dots.use({
      ...shared,
      uAperture: (settings.focus / 100) * 0.05 * frame.height,
      uFocus: camera.distance * 0.76,
      uRatio: frame.ratio,
      uDots: dots,
    }).texture("uState", 0, this.texture)
    if (settings.look === 1) gl.drawArraysInstanced(gl.POINTS, 0, dots, this.count)
    if (settings.measure && !this.touched && settings.temperature <= MELTING[this.shown]) this.measure(frame)
    gl.disable(gl.BLEND)
    gl.depthMask(true)
  }

  private metal(frame: Frame, pixels: number) {
    const { gl } = this.device
    const { light, camera, tint } = frame
    const state = { uTint: tint, uRough: 0.36 }
    const [w, h, d] = this.extent
    light.shine(Math.hypot(w, h, d) * 1.12 + 5, -h - 5, 0.14, (view, projection, size) => {
      this.shadow.use({ ...state, uView: view, uProjection: projection, uPixels: size, uFlat: 1 }).texture("uState", 0, this.texture)
      gl.drawArrays(gl.POINTS, 0, this.count)
    })
    frame.backdrop(0.55, true)
    gl.enable(gl.DEPTH_TEST)
    const show = (look: Look) => {
      light.bind(this.balls.use({ ...state, ...look.space, uView: look.view, uProjection: camera.projection, uPixels: pixels, uFlat: 0 })).texture("uState", 0, this.texture)
      gl.drawArrays(gl.POINTS, 0, this.count)
    }
    light.floor(show)
    this.device.bare()
    show(light.look())
  }

  private measure(frame: Frame) {
    const { device } = this
    const { gl } = device
    const { camera } = frame
    const cell = CELLS[this.shown]
    const [w, h, d] = this.extent
    const sx = camera.eye[0] < 0 ? -1 : 1
    const sz = camera.eye[2] < 0 ? -1 : 1
    const gap = 4
    const points: number[] = []
    const line = (a: Vec3, b: Vec3) => void points.push(...a, ...b)
    const ruler = (a: Vec3, b: Vec3, tick: Vec3) => {
      line(a, b)
      for (let i = 0; i <= 10; i++) {
        const size = i % 10 === 0 ? 1.6 : i === 5 ? 1 : 0.5
        const at = a.map((value, k) => value + ((b[k] - value) * i) / 10) as Vec3
        line(at, at.map((value, k) => value + tick[k] * size) as Vec3)
      }
    }
    const x = sx * (w + gap)
    const z = sz * (d + gap)
    ruler([-w, -h, z], [w, -h, z], [0, 0, -sz])
    ruler([x, -h, -d], [x, -h, d], [-sx, 0, 0])
    ruler([x, -h, -z], [x, h, -z], [-sx, 0, 0])
    const place = (u: number, v: number, t: number): Vec3 => [
      cell.a * (cell.corner[0] + u * cell.edges[0][0] + v * cell.edges[1][0]),
      cell.c * (cell.corner[1] + t),
      cell.a * (cell.corner[2] + u * cell.edges[0][2] + v * cell.edges[1][2]),
    ]
    for (const i of [0, 1])
      for (const j of [0, 1]) {
        line(place(0, i, j), place(1, i, j))
        line(place(i, 0, j), place(i, 1, j))
        line(place(i, j, 0), place(i, j, 1))
      }
    const top = place(0.5, 0.5, 1)
    const flag: Vec3 = [top[0], h + 13, top[2]]
    line(top, flag)
    device.bare()
    gl.bindVertexArray(this.lineArray)
    gl.bindBuffer(gl.ARRAY_BUFFER, this.lineBuffer)
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(points), gl.DYNAMIC_DRAW)
    gl.disable(gl.DEPTH_TEST)
    this.lines.use({ uMatrix: camera.matrix, uStrength: 0.8 })
    gl.drawArrays(gl.LINES, 0, points.length / 3)
    device.bare()
    const size = (half: number) => (half * 2).toFixed(1) + " Å"
    const edges = cell.a === cell.c ? `a = ${cell.a.toFixed(2)} Å` : `a = ${cell.a.toFixed(2)} Å, c = ${cell.c.toFixed(2)} Å`
    frame.label(`${cell.name}\nUnit cell ${edges}\n${this.count.toLocaleString("en")} atoms, shortest bond ${cell.bond}, ${this.reading}`, flag)
    frame.label(size(w), [0, -h, z])
    frame.label(size(d), [x, -h, 0])
    frame.label(size(h), [x, 0, -z])
  }
}
