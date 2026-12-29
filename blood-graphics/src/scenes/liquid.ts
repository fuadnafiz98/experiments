import type { Device, Program } from "../engine/gl"
import { HEAD, PALETTE } from "../engine/glsl"
import type { Block, Kernel } from "../engine/kernel"
import type { Vec3 } from "../engine/math"
import type { Frame, Scene } from "./scene"

const ROWS = 97
const COLUMNS = 192
const PAIRS = 63

/**
 * Values near the melting point: surface tension in N/m, density in kg/m3 and viscosity in mPa s.
 * `color` is what the metal reflects and `glow` is the light it gives off at that heat.
 */
export const MELTS = [
  { name: "Aluminium", tension: 0.87, density: 2375, viscosity: 1.3, color: [0.91, 0.92, 0.92], glow: [0.05, 0.004, 0] },
  { name: "Magnesium", tension: 0.56, density: 1590, viscosity: 1.25, color: [0.88, 0.88, 0.87], glow: [0.05, 0.004, 0] },
  { name: "Copper", tension: 1.3, density: 7990, viscosity: 4, color: [0.95, 0.6, 0.46], glow: [0.75, 0.13, 0.02] },
  { name: "Iron", tension: 1.87, density: 7030, viscosity: 5.5, color: [0.56, 0.57, 0.58], glow: [2.4, 0.85, 0.2] },
  { name: "Gallium", tension: 0.71, density: 6080, viscosity: 2, color: [0.78, 0.82, 0.88], glow: [0, 0, 0] },
  { name: "Mercury", tension: 0.485, density: 13530, viscosity: 1.53, color: [0.75, 0.75, 0.76], glow: [0, 0, 0] },
]

/** The slowest swing of a free drop: Rayleigh's angular rate and Lamb's damping rate. `size` is the radius in mm. */
export function swinging(metal: number, size: number) {
  const { tension, density, viscosity } = MELTS[metal]
  const radius = size / 1000
  return { rate: Math.sqrt((8 * tension) / (density * radius ** 3)), fade: (5 * viscosity) / 1000 / density / radius ** 2 }
}

const VERTEX = `${HEAD}
layout(location = 0) in vec3 aPlace;
layout(location = 1) in vec3 aNormal;
uniform mat4 uMatrix;
uniform vec3 uMove;
out vec3 vPlace, vNormal;
void main() {
  vPlace = aPlace + uMove;
  vNormal = aNormal;
  gl_Position = uMatrix * vec4(vPlace, 1.0);
  gl_PointSize = 2.0;
}`

const FRAGMENT = `${HEAD}${PALETTE}
in vec3 vPlace, vNormal;
out vec4 color;
uniform sampler2D uNoise;
uniform vec3 uEye;
uniform float uFilm;
uniform vec3 uMetal, uHeat;
vec3 room(vec3 d) {
  float a = atan(d.z, d.x);
  float haze = textureLod(uNoise, vec2(a / 6.2831853, d.y * 0.4), 0.0).r;
  vec3 c = tint(0.05 + d.y * 0.4 + haze * 0.5) * (0.04 + 0.3 * smoothstep(-0.3, 0.8, d.y) + 0.25 * haze * haze);
  float strip = smoothstep(0.88, 0.97, sin(a * 3.0 + d.y * 1.5)) * smoothstep(0.95, 0.35, abs(d.y));
  c += tint(0.3 + a * 0.16) * strip * 3.2;
  c += vec3(4.0, 3.8, 3.6) * smoothstep(0.8, 0.93, d.y);
  c += tint(0.85) * 0.6 * smoothstep(-0.55, -0.95, d.y);
  return c;
}
void main() {
  vec3 n = normalize(vNormal);
  vec3 v = normalize(uEye - vPlace);
  float facing = clamp(dot(n, v), 0.0, 1.0);
  vec3 r = reflect(-v, n);
  vec3 film = tint(facing * 1.35 + n.y * 0.3);
  vec3 body = mix(uMetal, film * 1.5, uFilm);
  float rim = pow(1.0 - facing, 4.0);
  vec3 c = room(r) * mix(body, vec3(1.2), rim);
  c += film * (0.05 + 0.35 * rim) * uFilm;
  c += uHeat * (0.7 + 0.3 * facing);
  color = vec4(min(c, vec3(6.0)), 1.0);
}`

const POINT_FRAGMENT = `${HEAD}${PALETTE}
in vec3 vPlace, vNormal;
out vec4 color;
void main() { color = vec4(tint(vPlace.y * 0.5 + 0.6) * 1.8, 1.0); }`

export class Liquid implements Scene {
  orbit = { yaw: 0.3, pitch: 0.2, distance: 4.4, nearest: 2.2, farthest: 8, low: -1.3, high: 1.3, drift: 0.04, fov: 0.72 }
  bloom = 0.22
  programs: Program[]
  private surface: Program
  private points: Program
  private table!: Block
  private swing!: Block
  private vertices!: Block
  private buffer!: WebGLBuffer
  private array!: WebGLVertexArrayObject
  private indices = 0
  private frame?: { width: number; height: number; buffer: WebGLFramebuffer; stores: WebGLRenderbuffer[] }
  private place: Vec3 = [0, 0, 0]
  private motion: Vec3 = [0, 0, 0]
  private quiet = 9
  private clock = 0
  private curve: number[] = []
  private told = ""
  private last = 0

  constructor(private device: Device, private kernel: Kernel) {
    this.surface = device.program(VERTEX, FRAGMENT)
    this.points = device.program(VERTEX, POINT_FRAGMENT)
    this.programs = [this.surface, this.points]
  }

  enter() {
    this.last = 0
    if (this.table) return
    const { kernel, device } = this
    const { gl } = device
    this.table = kernel.reserve(ROWS * PAIRS * 2)
    this.swing = kernel.reserve(PAIRS * 4)
    this.vertices = kernel.reserve(ROWS * COLUMNS * 6)
    kernel.call("liquid_table", this.table)
    const list = new Uint16Array((ROWS - 1) * COLUMNS * 6)
    for (let j = 0; j < ROWS - 1; j++)
      for (let i = 0; i < COLUMNS; i++) {
        const [a, b] = [j * COLUMNS + i, j * COLUMNS + ((i + 1) % COLUMNS)]
        list.set([a, b, a + COLUMNS, b, b + COLUMNS, a + COLUMNS], this.indices)
        this.indices += 6
      }
    this.array = gl.createVertexArray()
    gl.bindVertexArray(this.array)
    this.buffer = gl.createBuffer()
    gl.bindBuffer(gl.ARRAY_BUFFER, this.buffer)
    gl.bufferData(gl.ARRAY_BUFFER, this.vertices.count * 4, gl.DYNAMIC_DRAW)
    for (const slot of [0, 1]) {
      gl.enableVertexAttribArray(slot)
      gl.vertexAttribPointer(slot, 3, gl.FLOAT, false, 24, slot * 12)
    }
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, gl.createBuffer())
    gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, list, gl.STATIC_DRAW)
    gl.bindVertexArray(null)
  }

  /** The point of the round drop under the pointer, or its edge when the pointer is beside it. */
  private under(frame: Frame) {
    const { camera, pointer } = frame
    const ray = camera.ray(pointer.x, pointer.y)
    const eye = camera.eye.map((value, k) => value - this.place[k])
    const b = eye[0] * ray[0] + eye[1] * ray[1] + eye[2] * ray[2]
    const h = b * b - (eye[0] ** 2 + eye[1] ** 2 + eye[2] ** 2) + 1
    const t = -b - Math.sqrt(Math.max(0, h))
    const spot = eye.map((value, k) => value + ray[k] * t)
    const size = Math.hypot(...spot)
    return { spot: spot.map((value) => value / size) as Vec3, on: h > 0 }
  }

  private poke(spot: Vec3, strength: number, width: number, rate: number) {
    this.kernel.call("liquid_push", this.swing, ...spot, strength * rate, width)
    spot.forEach((value, k) => (this.motion[k] += value * strength * rate * 0.05))
  }

  click(frame: Frame) {
    const { spot, on } = this.under(frame)
    if (!on) return
    const { rate } = this.slowed(frame)
    this.poke(spot, -0.28, 0.3, rate)
    this.quiet = 0
  }

  private slowed(frame: Frame) {
    const { rate, fade } = swinging(frame.settings.metal, frame.settings.size)
    return { real: rate, rate: rate / frame.settings.slow, fade: fade / frame.settings.slow }
  }

  update(frame: Frame) {
    const { kernel, device } = this
    const { gl } = device
    const { pointer, settings, dt } = frame
    const { real, rate, fade } = this.slowed(frame)
    if (dt > 0) {
      this.quiet += dt
      if (pointer.active) {
        const { spot, on } = this.under(frame)
        if (on) this.poke(spot, 0.75 * dt * rate, 0.4, rate)
        this.quiet = 0
      } else if (settings.poke && this.quiet > 7) {
        const [a, y] = [Math.random() * 6.283, Math.random() * 1.6 - 0.8]
        const ring = Math.sqrt(1 - y * y)
        this.poke([Math.cos(a) * ring, y, Math.sin(a) * ring], -0.28, 0.3, rate)
        this.quiet = 0
      }
      kernel.call("liquid_step", this.swing, dt, rate * rate, fade)
      for (let k = 0; k < 3; k++) {
        this.motion[k] = (this.motion[k] - this.place[k] * rate * rate * 0.08 * dt) * Math.exp(-dt * 0.4)
        this.place[k] += this.motion[k] * dt
      }
      this.clock += (dt / settings.slow) * 1000
    }
    kernel.call("liquid_surface", this.table, this.swing, this.vertices)
    const surface = kernel.floats(this.vertices)
    gl.bindBuffer(gl.ARRAY_BUFFER, this.buffer)
    gl.bufferSubData(gl.ARRAY_BUFFER, 0, surface)
    const key = [settings.metal, settings.size, settings.slow].join()
    if (key !== this.told) {
      this.told = key
      this.curve = []
      this.clock = 0
      this.last = 0
    }
    if (dt > 0) this.curve.push(this.clock, surface[1] * settings.size)
    if (this.curve.length > 720) this.curve.splice(0, 2)
    if (!this.last || frame.time - this.last > 0.12) {
      this.last = frame.time
      const metal = MELTS[settings.metal]
      const start = this.curve[0] ?? 0
      frame.curve({
        points: this.curve.map((value, i) => (i % 2 ? value : value - start)), axes: ["Height of the top, mm", "Time, ms"],
        value: `${metal.name}, ${(real / 2 / Math.PI).toFixed(1)} Hz`,
        note: `Surface tension ${metal.tension} N/m\nDensity ${metal.density.toLocaleString("en")} kg/m³, viscosity ${metal.viscosity} mPa·s`,
      })
    }
  }

  private smooth(width: number, height: number) {
    if (this.frame?.width === width && this.frame.height === height) return this.frame
    const { gl } = this.device
    if (this.frame) {
      gl.deleteFramebuffer(this.frame.buffer)
      this.frame.stores.forEach((store) => gl.deleteRenderbuffer(store))
    }
    const samples = Math.min(4, gl.getParameter(gl.MAX_SAMPLES) as number)
    const buffer = gl.createFramebuffer()
    gl.bindFramebuffer(gl.FRAMEBUFFER, buffer)
    const stores = [
      [gl.COLOR_ATTACHMENT0, this.device.hdr ? gl.RGBA16F : gl.RGBA8],
      [gl.DEPTH_ATTACHMENT, gl.DEPTH_COMPONENT24],
    ].map(([attachment, format]) => {
      const store = gl.createRenderbuffer()
      gl.bindRenderbuffer(gl.RENDERBUFFER, store)
      gl.renderbufferStorageMultisample(gl.RENDERBUFFER, samples, format, width, height)
      gl.framebufferRenderbuffer(gl.FRAMEBUFFER, attachment, gl.RENDERBUFFER, store)
      return store
    })
    return (this.frame = { width, height, buffer, stores })
  }

  draw(frame: Frame) {
    const { gl } = this.device
    const { camera, settings, output } = frame
    const target = this.smooth(output.width, output.height)
    gl.bindFramebuffer(gl.FRAMEBUFFER, target.buffer)
    gl.clear(gl.DEPTH_BUFFER_BIT)
    frame.backdrop(0.7)
    gl.enable(gl.DEPTH_TEST)
    const shared = { uMatrix: camera.matrix, uEye: camera.eye, uTint: frame.tint, uMove: this.place, uFilm: settings.film / 100, uMetal: MELTS[settings.metal].color, uHeat: MELTS[settings.metal].glow }
    this.surface.use(shared).texture("uNoise", 0, frame.noise)
    gl.bindVertexArray(this.array)
    gl.drawElements(gl.TRIANGLES, this.indices, gl.UNSIGNED_SHORT, 0)
    if (settings.points) {
      gl.depthFunc(gl.LEQUAL)
      this.points.use(shared)
      gl.drawArrays(gl.POINTS, 0, ROWS * COLUMNS)
      gl.depthFunc(gl.LESS)
    }
    gl.bindVertexArray(null)
    gl.bindFramebuffer(gl.READ_FRAMEBUFFER, target.buffer)
    gl.bindFramebuffer(gl.DRAW_FRAMEBUFFER, output.frame)
    gl.blitFramebuffer(0, 0, output.width, output.height, 0, 0, output.width, output.height, gl.COLOR_BUFFER_BIT, gl.NEAREST)
    gl.invalidateFramebuffer(gl.READ_FRAMEBUFFER, [gl.COLOR_ATTACHMENT0, gl.DEPTH_ATTACHMENT])
  }
}
