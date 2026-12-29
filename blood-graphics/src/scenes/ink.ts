import type { Device, Program, Target } from "../engine/gl"
import { HEAD, PALETTE, SCREEN } from "../engine/glsl"
import type { Block, Kernel } from "../engine/kernel"
import type { Frame, Scene } from "./scene"

const SIZE = 192
const DYE = 768

const MOVE = `${HEAD}${PALETTE}
in vec2 vUv;
out vec4 color;
uniform sampler2D uInk, uFlow;
uniform vec4 uDrop, uStir;
uniform float uStep, uKeep, uHue, uClear;
float segment(vec2 p, vec2 a, vec2 b) {
  vec2 along = b - a;
  float t = clamp(dot(p - a, along) / max(dot(along, along), 0.000001), 0.0, 1.0);
  return distance(p, a + along * t);
}
void main() {
  vec2 v = texture(uFlow, vUv).rg / ${SIZE}.0;
  vec2 half_way = texture(uFlow, vUv - 0.5 * uStep * v).rg / ${SIZE}.0;
  vec3 c = texture(uInk, vUv - uStep * half_way).rgb * uKeep;
  float line = segment(vUv, uStir.xy, uStir.zw);
  c += tint(uHue) * exp(-line * line * 1400.0) * uDrop.w * 0.35;
  float ring = distance(vUv, uDrop.xy);
  c += tint(uHue + ring * 5.0) * smoothstep(0.055, 0.02, ring) * (0.6 + 0.4 * cos(ring * 420.0)) * uDrop.z;
  color = vec4(min(c, vec3(6.0)) * uClear, 1.0);
}`

const SHOW = `${HEAD}${PALETTE}
in vec2 vUv;
out vec4 color;
uniform sampler2D uInk, uFlow;
uniform vec4 uFrame;
void main() {
  vec2 p = (vUv - 0.5) * uFrame.xy + uFrame.zw;
  vec3 c = texture(uInk, p).rgb;
  vec2 e = vec2(1.0 / ${DYE}.0, 0.0);
  float dx = dot(texture(uInk, p + e.xy).rgb - texture(uInk, p - e.xy).rgb, vec3(0.5));
  float dy = dot(texture(uInk, p + e.yx).rgb - texture(uInk, p - e.yx).rgb, vec3(0.5));
  vec3 n = normalize(vec3(-dx, -dy, 0.35));
  float shine = pow(max(dot(n, normalize(vec3(-0.4, 0.6, 0.7))), 0.0), 18.0);
  float body = clamp(dot(c, vec3(0.6)), 0.0, 1.0);
  color = vec4(c * (0.55 + 0.6 * n.z) + shine * body * 0.5 + tint(0.7 + p.y * 0.3) * 0.012, 1.0);
}`

export class Ink implements Scene {
  orbit = { yaw: 0, pitch: 0, distance: 4, nearest: 2, farthest: 6, low: -0.1, high: 0.1, drift: 0, fov: 0.7 }
  bloom = 0.35
  settle = 260
  grab = true
  programs: Program[]
  private move: Program
  private show: Program
  private planes: Block[] = []
  private image!: Block
  private flow!: WebGLTexture
  private ink: Target[] = []
  private last: number[] | null = null
  private drop = [0.5, 0.5, 0]
  private hue = 0
  private wipe = false

  constructor(private device: Device, private kernel: Kernel) {
    this.move = device.program(SCREEN, MOVE)
    this.show = device.program(SCREEN, SHOW)
    this.programs = [this.move, this.show]
  }

  enter() {
    this.last = null
    if (this.image) return
    const { gl } = this.device
    this.planes = Array.from({ length: 5 }, () => this.kernel.reserve(SIZE * SIZE))
    this.image = this.kernel.reserve(SIZE * SIZE)
    this.flow = this.device.texture(SIZE, SIZE, gl.RG16F, gl.LINEAR)
    this.ink = [0, 1].map(() => this.device.target(DYE, DYE, true))
  }

  private at(frame: Frame) {
    const [x, y, u, v] = this.window(frame)
    return [(frame.pointer.x * 0.5) * x + u, (frame.pointer.y * 0.5) * y + v]
  }

  private window(frame: Frame) {
    const { aspect, shift } = frame.camera
    const wide = aspect > 1 ? 0.94 : 0.94 * aspect
    const high = aspect > 1 ? 0.94 / aspect : 0.94
    return [wide, high, 0.5 + shift[0] * wide * 0.5, 0.5 + shift[1] * high * 0.5]
  }

  act() {
    this.wipe = true
  }

  click(frame: Frame) {
    this.drop = [...this.at(frame), 1]
    this.hue += 0.21
  }

  update(frame: Frame) {
    const { settings, dt, time, pointer } = frame
    if (dt <= 0) return
    const { kernel, device } = this
    const { gl } = device
    const [u, v, a, b, p] = this.planes
    let from = this.last
    let to: number[] | null = null
    let strong = 0
    if (pointer.active) {
      to = this.at(frame)
      from ??= to
      strong = 1
    }
    if (!pointer.active && settings.drift) {
      for (const k of [0, 1, 2]) {
        const turn = time * (0.5 + k * 0.13) + k * 2.1
        const spot = [0.5 + 0.27 * Math.sin(turn), 0.5 + 0.27 * Math.cos(turn * 1.31 + k)]
        kernel.call("ink_stir", u, v, spot[0] * SIZE, spot[1] * SIZE, Math.cos(turn) * 62, -Math.sin(turn * 1.31 + k) * 70, 7)
        if (k === Math.floor(time / 2) % 3) {
          to = spot
          from = spot
          strong = 0.35
        }
      }
    }
    if (pointer.active && to && from) {
      const speed = [0, 1].map((k) => Math.max(-420, Math.min(420, ((to![k] - from![k]) * SIZE) / dt)))
      if (Math.hypot(...speed) > 2) kernel.call("ink_stir", u, v, to[0] * SIZE, to[1] * SIZE, speed[0], speed[1], 8)
      strong = Math.min(1, Math.hypot(...speed) / 60)
    }
    this.last = pointer.active ? to : null
    this.hue += dt * 0.06
    const burst = this.drop[2]
    kernel.call("ink_step", u, v, a, b, p, dt, (settings.swirl / 100) * 60, Math.exp(-dt * 0.25), this.drop[0] * SIZE, this.drop[1] * SIZE, burst > 0.02 ? burst * 26 : 0)
    kernel.call("ink_image", u, v, this.image)
    device.upload(this.flow, SIZE, SIZE, gl.RG, gl.HALF_FLOAT, kernel.halves(this.image))
    const [old, next] = this.ink
    gl.disable(gl.BLEND)
    gl.disable(gl.DEPTH_TEST)
    gl.bindFramebuffer(gl.FRAMEBUFFER, next.frame)
    gl.viewport(0, 0, DYE, DYE)
    this.move.use({
      uTint: frame.tint, uStep: dt, uKeep: Math.exp(-dt * (0.05 + 1.1 * (1 - settings.last / 100) ** 2)), uHue: this.hue, uClear: this.wipe ? 0 : 1,
      uDrop: [this.drop[0], this.drop[1], burst > 0.9 ? 1 : 0, strong], uStir: [...(from ?? [9, 9]), ...(to ?? [9, 9])],
    }).texture("uInk", 0, old.texture).texture("uFlow", 1, this.flow)
    device.fill()
    this.ink = [next, old]
    this.wipe = false
    this.drop[2] = burst > 0.02 ? burst * Math.exp(-dt * 9) : 0
  }

  draw(frame: Frame) {
    const { gl } = this.device
    gl.bindFramebuffer(gl.FRAMEBUFFER, frame.output.frame)
    gl.viewport(0, 0, frame.width, frame.height)
    gl.disable(gl.DEPTH_TEST)
    this.show.use({ uTint: frame.tint, uFrame: this.window(frame) }).texture("uInk", 0, this.ink[0].texture)
    this.device.fill()
  }
}
