import type { Device, Program, Target } from "../engine/gl"
import { HEAD, PALETTE, SCREEN } from "../engine/glsl"
import type { Block, Kernel } from "../engine/kernel"
import type { Vec3 } from "../engine/math"
import type { Frame, Scene } from "./scene"

const LIMIT = 524288

const VERTEX = `${HEAD}${PALETTE}
layout(location = 0) in vec2 aPlace;
layout(location = 1) in vec2 aRest;
uniform mat4 uMatrix, uView;
uniform float uPixels, uAperture, uFocus, uRatio, uGain;
out vec3 vColor;
void main() {
  vec3 p = vec3(aPlace, aRest.x) * 2.0;
  float speed = clamp(aRest.y * 2.0, 0.0, 1.6);
  float depth = -(uView * vec4(p, 1.0)).z;
  gl_Position = uMatrix * vec4(p, 1.0);
  float size = clamp(0.0042 * uPixels / depth, 0.85 * uRatio, 3.5 * uRatio);
  float wide = size + abs(depth - uFocus) / depth * uAperture;
  gl_PointSize = wide;
  vec3 c = tint(speed * 0.62 + length(p) * 0.28) + tint(speed + 0.4) * speed * 0.5;
  vColor = c * uGain * (0.35 + speed) * (uRatio * uRatio) * min(size * size / (wide * wide), 1.0) / (size * size) * 2.0;
}`

const FRAGMENT = `${HEAD}
in vec3 vColor;
out vec4 color;
void main() {
  vec2 q = gl_PointCoord * 2.0 - 1.0;
  float r = dot(q, q);
  color = vec4(vColor * max(1.0 - r, 0.0) * 2.0, 1.0);
}`

const COPY = `${HEAD}
in vec2 vUv;
out vec4 color;
uniform sampler2D uImage;
void main() { color = vec4(texture(uImage, vUv).rgb, 1.0); }`

const DIM = `${HEAD}
out vec4 color;
void main() { color = vec4(0.0); }`

export class Flow implements Scene {
  orbit = { yaw: 0.5, pitch: 0.28, distance: 3.9, nearest: 1.1, farthest: 7, low: -1.4, high: 1.4, drift: 0.14, fov: 0.72 }
  settle = 450
  private count = 0
  bloom = 0.5
  programs: Program[]
  private points: Program
  private copy: Program
  private dim: Program
  private position: Block[] = []
  private packed: Block[] = []
  private buffers: WebGLBuffer[] = []
  private array!: WebGLVertexArrayObject
  private trail?: Target
  private rest = 0
  private blast = 0
  private origin: Vec3 = [0, 0, 0]
  private along: Vec3 = [0, 0, 1]

  constructor(private device: Device, private kernel: Kernel) {
    this.points = device.program(VERTEX, FRAGMENT)
    this.copy = device.program(SCREEN, COPY)
    this.dim = device.program(SCREEN, DIM)
    this.programs = [this.points, this.copy, this.dim]
  }

  enter() {
    if (this.position.length) return
    const { kernel, device } = this
    const { gl } = device
    this.position = [0, 1, 2].map(() => kernel.reserve(LIMIT))
    this.packed = [0, 1].map(() => kernel.reserve(LIMIT))
    kernel.call("attractor_scatter", ...this.position)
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
  }

  click(frame: Frame) {
    const { camera, pointer } = frame
    this.along = camera.ray(pointer.x, pointer.y)
    this.origin = camera.eye.map((value) => value / 2) as Vec3
    this.blast = 1
  }

  update(frame: Frame) {
    const { settings, dt } = frame
    const { kernel, device } = this
    const { gl } = device
    this.rest += dt
    if (settings.cycle && this.rest > 14) {
      this.rest = 0
      frame.report("shape", (settings.shape + 1) % 5)
    }
    const count = this.count = Math.round(settings.particles * frame.detail * 256) * 4
    const [x, y, z] = this.position.map((block) => ({ at: block.at, count }))
    const [xy, zs] = this.packed.map((block) => ({ at: block.at, count }))
    if (this.blast > 0.03 && dt > 0) {
      kernel.call("attractor_push", x, y, z, ...this.origin, ...this.along, this.blast * dt * 22)
      this.blast *= Math.exp(-dt * 6)
    }
    kernel.call("attractor_step", settings.shape, x, y, z, xy, zs, (dt * settings.speed) / 100)
    ;[xy, zs].forEach((block, i) => {
      gl.bindBuffer(gl.ARRAY_BUFFER, this.buffers[i])
      gl.bufferSubData(gl.ARRAY_BUFFER, 0, kernel.words(block))
    })
  }

  release() {
    this.trail?.dispose()
    this.trail = undefined
  }

  draw(frame: Frame) {
    const { device } = this
    const { gl } = device
    const { camera, settings, output } = frame
    let trail = this.trail
    if (!trail || trail.width !== output.width || trail.height !== output.height) {
      trail?.dispose()
      trail = this.trail = device.target(output.width, output.height, true)
    }
    const keep = frame.dt > 0 ? Math.pow((settings.trails / 100) * 0.94, frame.dt * 60) : 0
    gl.disable(gl.DEPTH_TEST)
    gl.bindFramebuffer(gl.FRAMEBUFFER, trail.frame)
    gl.enable(gl.BLEND)
    gl.blendColor(keep, keep, keep, keep)
    gl.blendFunc(gl.ZERO, gl.CONSTANT_COLOR)
    this.dim.use()
    device.fill()
    gl.blendFunc(gl.ONE, gl.ONE)
    this.points.use({
      uMatrix: camera.matrix, uView: camera.view, uTint: frame.tint,
      uPixels: (0.5 * frame.height) / camera.tangent,
      uAperture: (settings.focus / 100) * 0.03 * frame.height,
      uFocus: camera.distance * 0.92,
      uRatio: frame.ratio,
      uGain: (1 - keep * 0.88) * 0.3 * Math.sqrt((192 * 1024) / this.count) * (camera.distance / 3.9) ** 0.5 / Math.max(1, 1.25 / camera.aspect) ** 1.2,
    })
    gl.bindVertexArray(this.array)
    gl.drawArrays(gl.POINTS, 0, this.count)
    gl.disable(gl.BLEND)
    gl.bindFramebuffer(gl.FRAMEBUFFER, output.frame)
    frame.backdrop(0.6)
    gl.enable(gl.BLEND)
    gl.blendFunc(gl.ONE, gl.ONE)
    this.copy.use().texture("uImage", 0, trail.texture)
    device.fill()
    gl.disable(gl.BLEND)
  }
}
