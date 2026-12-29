import { clamp, type Vec3 } from "../engine/math"
import type { Device, Program } from "../engine/gl"
import { HEAD, PALETTE, RANDOM } from "../engine/glsl"
import type { Block, Kernel } from "../engine/kernel"
import { pitch } from "./elements"
import type { Frame, Scene } from "./scene"

const CAPACITY = 4800
const COLUMNS = 160
const ROWS = 60
const DOTS = 110
const FEWEST = 44
const MELTING = [660, 650, 455]
const REACH = [3.02, 3.32, 3.2]

const CELLS: { name: string; a: number; c: number; bond: string; edges: Vec3[]; corner: Vec3 }[] = [
  { name: "Aluminium, face-centred cubic", a: 4.04958, c: 4.04958, bond: "2.86 Å", edges: [[1, 0, 0], [0, 0, 1]], corner: [4, 4, 4] },
  { name: "Magnesium, hexagonal", a: 3.20927, c: 5.21033, bond: "3.20 Å", edges: [[1, 0, 0], [0.5, 0, 0.8660254]], corner: [0, 2.5, 0] },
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
uniform float uTime, uHeat, uMelt, uPixels;
void atom(int i, out vec4 place, out vec4 motion) {
  ivec2 at = ivec2((i * 2) % ${COLUMNS}, (i * 2) / ${COLUMNS});
  place = texelFetch(uState, at, 0);
  motion = texelFetch(uState, at + ivec2(1, 0), 0);
}
vec3 element(float kind, vec3 p, float speed) {
  float wave = length(p) * 0.011 + (p.y + p.x * 0.6) * 0.0075 - uTime * 0.035;
  vec3 aluminium = tint(0.66 + wave);
  vec3 magnesium = tint(0.12 + wave);
  vec3 c = mix(aluminium, magnesium, kind);
  vec3 hot = tint(0.86 + speed * 0.02) * 1.6 + vec3(0.5, 0.12, 0.0);
  return mix(c, hot, clamp(uHeat * 0.35 + uMelt * 0.4, 0.0, 0.75));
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

const DOT_VERTEX = `${HEAD}${PALETTE}${RANDOM}${FETCH}
uniform float uAperture, uFocus, uRatio, uDots;
out vec3 vColor;
void main() {
  vec4 place, motion;
  atom(gl_InstanceID, place, motion);
  float k = float(gl_VertexID) + 0.5;
  float y = 1.0 - 2.0 * k / uDots;
  float ring = sqrt(1.0 - y * y);
  float turn = k * 2.39996323 + uTime * 0.35 + float(gl_InstanceID);
  vec3 n = vec3(cos(turn) * ring, y, sin(turn) * ring);
  float ripple = sin(dot(place.xyz, vec3(0.21, 0.17, 0.19)) * 1.4 - uTime * 2.2);
  float lift = 0.9 + 0.05 * ripple + (uMelt * 0.5 + uHeat * 0.12) * hash(k * 3.1 + float(gl_InstanceID)) ;
  vec3 p = place.xyz + n * lift * motion.w;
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
  vColor = c * (0.5 + 2.4 * sun + 2.2 * edge + 1.1 * max(ripple, 0.0)) * fade * (size * size) / (wide * wide);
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

const BOND_VERTEX = `${HEAD}${PALETTE}${RANDOM}${FETCH}
layout(location = 0) in uint aPair;
out vec3 vColor;
out vec2 vPlace;
out float vSeed;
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
  float size = min(ma.w, mb.w);
  p += across * side * 0.13 * size;
  gl_Position = size < 0.1 ? vec4(2.0, 2.0, 2.0, 1.0) : uMatrix * vec4(p, 1.0);
  vPlace = vec2(t, side);
  vSeed = hash(float(i) * 0.37 + float(j) * 1.91);
  float far = clamp(1.3 - (distance(uEye, p) - length(uEye)) / 45.0, 0.08, 1.4);
  vColor = mix(element(a.w, a.xyz, 0.0), element(b.w, b.xyz, 0.0), t) * far * (1.0 - uMelt * 0.6);
}`

const BOND_FRAGMENT = `${HEAD}
in vec3 vColor;
in vec2 vPlace;
in float vSeed;
out vec4 color;
uniform float uTime;
void main() {
  float core = 1.0 - vPlace.y * vPlace.y;
  float run = fract(uTime * (0.25 + 0.35 * vSeed) + vSeed * 7.0) * 3.0 - 0.5;
  float pulse = exp(-pow((vPlace.x - run) * 5.0, 2.0));
  color = vec4(vColor * core * (0.22 + 3.4 * pulse), 1.0);
}`

export class Atoms implements Scene {
  orbit = { yaw: 0.7, pitch: 0.42, distance: 114, nearest: 34, farthest: 220, low: -1.35, high: 1.35, drift: 0.09, fov: 0.72 }
  bloom = 0.42
  settle = 240
  programs: Program[]
  private body: Program
  private dots: Program
  private bonds: Program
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
  private made = 0
  private wait = 0
  private shown = -1
  private melt = 0
  private heat = 0
  private phase = 0
  private rest = 0
  private struck = 0

  constructor(private device: Device, private kernel: Kernel) {
    this.body = device.program(BODY_VERTEX, BODY_FRAGMENT)
    this.dots = device.program(DOT_VERTEX, DOT_FRAGMENT)
    this.bonds = device.program(BOND_VERTEX, BOND_FRAGMENT)
    this.lines = device.program(LINE_VERTEX, LINE_FRAGMENT)
    this.programs = [this.body, this.dots, this.bonds, this.lines]
  }

  enter() {
    const { kernel, device } = this
    const { gl } = device
    if (!this.state) {
      this.state = kernel.reserve(CAPACITY * 8)
      this.goal = kernel.reserve(CAPACITY * 4)
      this.grid = kernel.reserve(24 ** 3)
      this.next = kernel.reserve(CAPACITY)
      this.pairs = kernel.reserve(44000)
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
    this.kernel.call("atoms_kick", this.state, ...camera.eye, ...ray, 34, 7)
    this.struck = 0.9
    const [stiffness, density, loss] = [[70, 2.7, 0.0003], [45, 1.74, 0.006], [77, 2.06, 0.004]][this.shown]
    frame.sounds.ring(pitch(stiffness, density, 180, 10), loss, 0.8)
  }

  private load(structure: number) {
    const { kernel } = this
    const count = kernel.call("atoms_lattice", this.goal, structure)
    const goal = kernel.floats(this.goal)
    for (let i = count; i < CAPACITY; i++) goal[i * 4 + 3] = -1
    this.count = count
    this.extent = [0, 0, 0]
    for (let i = 0; i < count; i++) for (let k = 0; k < 3; k++) this.extent[k] = Math.max(this.extent[k], Math.abs(goal[i * 4 + k]))
    if (this.shown < 0) {
      const state = kernel.floats(this.state)
      for (let i = 0; i < CAPACITY; i++) {
        const alive = i < count
        for (let k = 0; k < 3; k++) state[i * 8 + k] = alive ? goal[i * 4 + k] * 1.12 : 0
        state[i * 8 + 3] = alive ? goal[i * 4 + 3] : 0
        state[i * 8 + 7] = alive ? 1 : 0
      }
    }
    this.shown = structure
  }

  update(frame: Frame) {
    const { settings, dt, time } = frame
    const { kernel, device } = this
    const { gl } = device
    if (this.shown < 0) this.load(settings.structure)
    if (this.shown !== settings.structure && this.phase === 0) this.phase = 1.5
    if (this.phase > 0) {
      this.phase -= dt
      if (this.phase <= 0) {
        this.phase = 0
        this.load(settings.structure)
        this.rest = 0
      }
    }
    const melting = MELTING[settings.structure]
    const liquid = settings.temperature > melting
    this.rest += dt
    if (settings.cycle && !liquid && this.rest > 11) {
      this.rest = 0
      frame.report("structure", (settings.structure + 1) % 3)
    }
    const wanted = this.phase > 0 || liquid ? 1 : 0
    const loose = Math.max(this.melt, Math.min(0.6, this.struck))
    this.melt = clamp(this.melt + Math.sign(wanted - this.melt) * dt * (wanted ? 1.6 : 0.75), 0, 1)
    this.orbit.distance += (114 * Math.max(1, this.extent[1] / 21.5) - this.orbit.distance) * Math.min(1, dt * 2)
    this.struck = Math.max(0, this.struck - dt)
    this.heat += (clamp(settings.temperature / melting, 0, 1.4) - this.heat) * Math.min(1, dt * 4)
    if (dt > 0 || !this.made) {
      if (--this.wait <= 0 || !this.made) {
        this.wait = loose > 0.02 ? 3 : 12
        const reach = this.melt > 0.5 ? 3 : REACH[this.shown]
        this.made = kernel.call("atoms_bonds", this.state, this.grid, this.next, this.pairs, reach)
        gl.bindBuffer(gl.ARRAY_BUFFER, this.buffer)
        gl.bufferSubData(gl.ARRAY_BUFFER, 0, kernel.words(this.pairs, this.made))
      }
      kernel.call("atoms_step", this.state, this.goal, { at: this.pairs.at, count: this.made }, dt, time, this.heat, loose)
      device.upload(this.texture, COLUMNS, ROWS, gl.RGBA, gl.FLOAT, kernel.floats(this.state))
    }
  }

  draw(frame: Frame) {
    const { device } = this
    const { gl } = device
    const { camera, settings } = frame
    frame.backdrop(1)
    const pixels = (0.5 * frame.height) / camera.tangent
    const shared = {
      uMatrix: camera.matrix, uView: camera.view, uProjection: camera.projection, uEye: camera.eye,
      uTint: frame.tint, uTime: frame.time, uHeat: this.heat, uMelt: this.melt, uPixels: pixels,
    }
    gl.enable(gl.DEPTH_TEST)
    gl.depthMask(true)
    device.bare()
    this.body.use(shared).texture("uState", 0, this.texture)
    gl.drawArrays(gl.POINTS, 0, CAPACITY)
    gl.depthMask(false)
    gl.enable(gl.BLEND)
    gl.blendFunc(gl.ONE, gl.ONE)
    if (settings.bonds) {
      this.bonds.use(shared).texture("uState", 0, this.texture)
      gl.bindVertexArray(this.array)
      gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, this.made)
      device.bare()
    }
    const dots = Math.max(FEWEST, Math.round(DOTS * frame.detail))
    this.dots.use({
      ...shared,
      uAperture: (settings.focus / 100) * 0.05 * frame.height,
      uFocus: camera.distance * 0.76,
      uRatio: frame.ratio,
      uDots: dots,
    }).texture("uState", 0, this.texture)
    gl.drawArraysInstanced(gl.POINTS, 0, dots, CAPACITY)
    if (settings.measure && this.phase === 0 && this.melt < 0.25) this.measure(frame)
    gl.disable(gl.BLEND)
    gl.depthMask(true)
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
    this.lines.use({ uMatrix: camera.matrix, uStrength: 0.8 * (1 - this.melt * 4) })
    gl.drawArrays(gl.LINES, 0, points.length / 3)
    device.bare()
    const size = (half: number) => (half * 2).toFixed(1) + " Å"
    const edges = cell.a === cell.c ? `a = ${cell.a.toFixed(2)} Å` : `a = ${cell.a.toFixed(2)} Å, c = ${cell.c.toFixed(2)} Å`
    frame.label(`${cell.name}\nUnit cell ${edges}\n${this.count.toLocaleString("en")} atoms, shortest bond ${cell.bond}`, flag)
    frame.label(size(w), [0, -h, z])
    frame.label(size(d), [x, -h, 0])
    frame.label(size(h), [x, 0, -z])
  }
}
