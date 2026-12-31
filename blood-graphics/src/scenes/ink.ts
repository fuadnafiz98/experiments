import type { Device, Program } from "../engine/gl"
import { HEAD, PALETTE, SCREEN } from "../engine/glsl"
import type { Kernel } from "../engine/kernel"
import { CARRY, FLAT, Fluid, SHARP, STROKE } from "./fluid"
import type { Frame, Scene } from "./scene"

const MOVE = `${HEAD}${PALETTE}${CARRY}${SHARP}${STROKE}
in vec2 vUv;
out vec4 color;
uniform vec4 uDrop, uLine;
uniform float uKeep, uHue, uClear;
void main() {
  vec3 c = sharp(uImage, origin(vUv)).rgb * uKeep;
  float line = stroke(vUv, uLine);
  c += tint(uHue) * exp(-line * line * 1400.0) * uDrop.w * 0.35;
  float ring = distance(vUv, uDrop.xy);
  c += tint(uHue + ring * 5.0) * smoothstep(0.055, 0.02, ring) * (0.6 + 0.4 * cos(ring * 420.0)) * uDrop.z;
  color = vec4(min(c, vec3(6.0)) * uClear, 1.0);
}`

const SHOW = `${HEAD}${PALETTE}${SHARP}
in vec2 vUv;
out vec4 color;
uniform sampler2D uImage;
uniform vec4 uFrame;
void main() {
  vec2 p = (vUv - 0.5) * uFrame.xy + uFrame.zw;
  vec3 c = crisp(uImage, p).rgb;
  vec2 e = vec2(1.0 / 768.0, 0.0);
  float dx = dot(texture(uImage, p + e.xy).rgb - texture(uImage, p - e.xy).rgb, vec3(0.5));
  float dy = dot(texture(uImage, p + e.yx).rgb - texture(uImage, p - e.yx).rgb, vec3(0.5));
  vec3 n = normalize(vec3(-dx, -dy, 0.35));
  float shine = pow(max(dot(n, normalize(vec3(-0.4, 0.6, 0.7))), 0.0), 18.0);
  float body = clamp(dot(c, vec3(0.6)), 0.0, 1.0);
  color = vec4(c * (0.55 + 0.6 * n.z) + shine * body * 0.5 + tint(0.7 + p.y * 0.3) * 0.012, 1.0);
}`

export class Ink implements Scene {
  orbit = FLAT
  bloom = 0.35
  settle = 260
  grab = true
  forgets = true
  programs: Program[]
  private move: Program
  private look: Program
  private fluid!: Fluid
  private drop = [0.5, 0.5, 0]
  private hue = 0
  private wipe = false

  constructor(private device: Device, private kernel: Kernel) {
    this.move = device.program(SCREEN, MOVE)
    this.look = device.program(SCREEN, SHOW)
    this.programs = [this.move, this.look]
  }

  enter(frame: Frame) {
    this.fluid = Fluid.open(this.device, this.kernel, frame.detail > 0.8)
  }

  act() {
    this.wipe = true
  }

  click(frame: Frame) {
    this.drop = [...this.fluid.at(frame), 1]
    this.hue += 0.21
  }

  update(frame: Frame) {
    const { settings, dt, time, pointer } = frame
    if (dt <= 0) return
    const { fluid } = this
    let { line, strong } = fluid.drag(frame)
    if (!pointer.active && settings.drift) {
      for (const k of [0, 1, 2]) {
        const turn = time * (0.5 + k * 0.13) + k * 2.1
        const spot = [0.5 + 0.27 * Math.sin(turn), 0.5 + 0.27 * Math.cos(turn * 1.31 + k)]
        fluid.push(spot[0], spot[1], Math.cos(turn) * 62, -Math.sin(turn * 1.31 + k) * 70, 7)
        if (k === Math.floor(time / 2) % 3) {
          line = [...spot, ...spot]
          strong = 0.35
        }
      }
    }
    this.hue += dt * 0.06
    const shade = pointer.active ? 0 : (Math.floor(time / 2) % 3) * 0.3
    const burst = this.drop[2]
    fluid.focus(frame)
    fluid.step(dt, { swirl: settings.swirl, fade: 0.25, burst: [this.drop[0], this.drop[1], burst > 0.02 ? burst * 26 : 0] })
    fluid.paint(this.move, {
      uTint: frame.tint, uStep: dt, uKeep: Math.exp(-dt * (0.05 + 1.1 * (1 - settings.last / 100) ** 2)), uHue: this.hue + shade, uClear: this.wipe ? 0 : 1,
      uDrop: [this.drop[0], this.drop[1], burst > 0.9 ? 1 : 0, strong], uLine: line,
    })
    this.wipe = false
    this.drop[2] = burst > 0.02 ? burst * Math.exp(-dt * 9) : 0
  }

  draw(frame: Frame) {
    this.fluid.show(frame, this.look, {})
  }
}
