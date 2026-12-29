import type { Device, Program } from "../engine/gl"
import { HEAD, PALETTE } from "../engine/glsl"
import type { Block, Kernel } from "../engine/kernel"
import type { Frame, Scene } from "./scene"

const LIMIT = 262144

const VERTEX = `${HEAD}${PALETTE}
layout(location = 0) in vec2 aPlace;
layout(location = 1) in vec2 aRest;
uniform mat4 uMatrix, uView;
uniform float uPixels, uRatio, uGain;
out vec3 vColor;
void main() {
  vec3 p = vec3(aPlace, aRest.x) * 8.0;
  float speed = aRest.y * 8.0;
  float depth = -(uView * vec4(p, 1.0)).z;
  gl_Position = uMatrix * vec4(p, 1.0);
  bool bright = gl_VertexID % 61 == 0;
  float size = clamp(0.006 * uPixels / depth, 0.9 * uRatio, 3.0 * uRatio) * (bright ? 1.9 : 1.0);
  gl_PointSize = size;
  float side = float((gl_VertexID / 1024) & 1);
  vec3 c = tint(0.08 + side * 0.42 + speed * 0.3) + vec3(1.0, 0.85, 0.7) * smoothstep(0.7, 1.6, speed) * 0.8;
  vColor = c * uGain * (bright ? 3.0 : 1.0) * (uRatio * uRatio) / (size * size) * 2.0;
}`

const FRAGMENT = `${HEAD}
in vec3 vColor;
out vec4 color;
void main() {
  vec2 q = gl_PointCoord * 2.0 - 1.0;
  color = vec4(vColor * max(1.0 - dot(q, q), 0.0) * 2.0, 1.0);
}`

const HOLE_VERTEX = `${HEAD}
uniform vec4 uHole;
uniform mat4 uMatrix;
uniform float uPixels;
void main() {
  gl_Position = uMatrix * vec4(uHole.xyz, 1.0);
  gl_PointSize = max(2.0 * 0.32 * uHole.w * uPixels / gl_Position.w, 1.0);
}`

const HOLE_FRAGMENT = `${HEAD}${PALETTE}
out vec4 color;
void main() {
  float r = length(gl_PointCoord * 2.0 - 1.0);
  float ring = exp(-pow((r - 0.42) * 13.0, 2.0)) * 2.5 + exp(-r * r * 6.0) * 0.12;
  color = vec4(tint(0.3 + r) * ring * smoothstep(1.0, 0.8, r), 1.0);
}`

export class Galaxy implements Scene {
  orbit = { yaw: 0.4, pitch: 0.75, distance: 6.2, nearest: 1.6, farthest: 12, low: -1.45, high: 1.45, drift: 0.05, fov: 0.72, spread: 1 }
  bloom = 0.38
  settle = 200
  programs: Program[]
  private stars: Program
  private hole: Program
  private body: Block[] = []
  private packed: Block[] = []
  private core!: Block
  private buffers: WebGLBuffer[] = []
  private array!: WebGLVertexArrayObject
  private count = 0
  private age = 0
  private left = 0
  private leaving = false

  constructor(private device: Device, private kernel: Kernel) {
    this.stars = device.program(VERTEX, FRAGMENT)
    this.hole = device.program(HOLE_VERTEX, HOLE_FRAGMENT)
    this.programs = [this.stars, this.hole]
  }

  enter() {
    if (this.core) return
    const { kernel, device } = this
    const { gl } = device
    this.body = Array.from({ length: 6 }, () => kernel.reserve(LIMIT))
    this.packed = [0, 1].map(() => kernel.reserve(LIMIT))
    this.core = kernel.reserve(32)
    this.array = gl.createVertexArray()
    gl.bindVertexArray(this.array)
    this.buffers = [0, 1].map((slot) => {
      const buffer = gl.createBuffer()
      gl.bindBuffer(gl.ARRAY_BUFFER, buffer)
      gl.bufferData(gl.ARRAY_BUFFER, LIMIT * 4, gl.DYNAMIC_DRAW)
      gl.enableVertexAttribArray(slot)
      gl.vertexAttribPointer(slot, 2, gl.SHORT, true, 0, 0)
      return buffer
    })
    gl.bindVertexArray(null)
    this.restart()
  }

  private restart() {
    const { kernel } = this
    this.age = this.left = 0
    this.leaving = false
    const turn = Math.random() * 0.8 - 0.4
    const cores = [
      { at: [-1.25, 0.12, -0.55], go: [0.36, 0, 0.2], axis: [0.2 + turn * 0.4, 0.95, 0.2], mass: 1, radius: 1.05 },
      { at: [1.5, -0.12, 0.65], go: [-0.44, 0, -0.24], axis: [-0.55, 0.7, 0.45 + turn * 0.5], mass: 0.82, radius: 0.9 },
    ]
    const store = kernel.floats(this.core)
    store.fill(0)
    const part = 1024
    cores.forEach((core, i) => {
      const size = Math.hypot(...core.axis)
      store.set([...core.at, core.mass, ...core.go, 0], i * 8)
      for (let from = i * part; from < LIMIT; from += part * 2) {
        const slices = this.body.map((block) => ({ at: block.at + from * 4, count: part }))
        kernel.call("galaxy_spawn", ...slices, ...core.at, ...core.go, ...core.axis.map((value) => value / size), core.mass, core.radius, from)
      }
    })
  }

  act(_key: string, frame: Frame) {
    this.leave(frame)
  }

  private leave(frame: Frame) {
    if (this.leaving) return
    this.leaving = true
    frame.fadeThen(() => this.restart())
  }

  click(frame: Frame) {
    const { camera, pointer } = frame
    const ray = camera.ray(pointer.x, pointer.y)
    const flat = Math.abs(ray[1]) > 0.25 ? -camera.eye[1] / ray[1] : camera.distance
    const t = flat > 0 ? Math.min(flat, camera.distance * 1.4) : camera.distance
    this.kernel.floats(this.core).set([...camera.eye.map((value, k) => value + ray[k] * t), 0.01, 0, 0, 0, 0], 24)
    this.left = 5
  }

  update(frame: Frame) {
    const { settings, dt } = frame
    const { kernel, device } = this
    const { gl } = device
    const step = (dt * settings.speed * 0.6) / 100
    this.age += step
    this.left = Math.max(0, this.left - dt)
    kernel.floats(this.core)[27] = 1.6 * Math.min(1, (5 - this.left) * 3, this.left * 2)
    if (this.age > 27) this.leave(frame)
    const count = this.count = Math.round(settings.stars * Math.max(0.35, frame.detail) * 256) * 4
    if (step > 0) kernel.call("galaxy_cores", this.core, step)
    const body = this.body.map((block) => ({ at: block.at, count }))
    const packed = this.packed.map((block) => ({ at: block.at, count }))
    kernel.call("galaxy_step", ...body, this.core, ...packed, step)
    packed.forEach((block, i) => {
      gl.bindBuffer(gl.ARRAY_BUFFER, this.buffers[i])
      gl.bufferSubData(gl.ARRAY_BUFFER, 0, kernel.words(block))
    })
  }

  draw(frame: Frame) {
    const { gl } = this.device
    const { camera } = frame
    frame.backdrop(0.5)
    gl.enable(gl.BLEND)
    gl.blendFunc(gl.ONE, gl.ONE)
    const shared = { uMatrix: camera.matrix, uView: camera.view, uTint: frame.tint, uPixels: (0.5 * frame.height) / camera.tangent }
    this.stars.use({ ...shared, uRatio: frame.ratio, uGain: (0.045 - 0.03 * Math.min(1, Math.max(0, (this.age - 2) / 5))) * Math.sqrt((128 * 1024) / this.count) })
    gl.bindVertexArray(this.array)
    gl.drawArrays(gl.POINTS, 0, this.count)
    if (this.left > 0) {
      this.device.bare()
      this.hole.use({ ...shared, uHole: [...this.kernel.floats(this.core).subarray(24, 27), Math.min(1, this.left)] })
      gl.drawArrays(gl.POINTS, 0, 1)
    }
    gl.disable(gl.BLEND)
  }
}
