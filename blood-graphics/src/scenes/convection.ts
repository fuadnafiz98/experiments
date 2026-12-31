import type { Device, Program } from "../engine/gl"
import { HEAD, PALETTE, SCREEN } from "../engine/glsl"
import type { Kernel } from "../engine/kernel"
import { CARRY, FLAT, Fluid, SHARP } from "./fluid"
import type { Frame, Scene } from "./scene"

const MOVE = `${HEAD}${CARRY}${SHARP}
in vec2 vUv;
out vec4 color;
uniform sampler2D uNoise;
uniform vec4 uFrame, uSpot;
uniform float uTime, uFresh;
void main() {
  float up = (vUv.y - uFrame.w) / uFrame.y + 0.5;
  float t = uFresh > 0.5 ? 0.16 + 0.5 * texture(uNoise, vUv * vec2(0.9, 0.5)).r : sharp(uImage, origin(vUv)).r;
  float edge = texture(uNoise, vec2(vUv.x * 1.7, uTime * 0.021)).r * 0.16;
  t = mix(t, 1.0, smoothstep(edge * 0.6 + 0.03, edge * 0.2 - 0.05, up) * min(1.0, uStep * 9.0));
  t = mix(t, 0.0, smoothstep(0.97 - edge * 0.6, 1.05 - edge * 0.2, up) * min(1.0, uStep * 9.0));
  t += (0.42 - t) * uStep * 0.05;
  t = max(t, uSpot.z * smoothstep(1.0, 0.3, distance(vUv, uSpot.xy) / 0.05));
  color = vec4(clamp(t, 0.0, 1.0), 0.0, 0.0, 1.0);
}`

const SHOW = `${HEAD}${PALETTE}${SHARP}
in vec2 vUv;
out vec4 color;
uniform sampler2D uImage;
uniform vec4 uFrame;
void main() {
  vec2 p = (vUv - 0.5) * uFrame.xy + uFrame.zw;
  float t = crisp(uImage, p).r;
  vec2 e = vec2(2.0 / 768.0, 0.0);
  vec2 slope = vec2(texture(uImage, p + e.xy).r - texture(uImage, p - e.xy).r, texture(uImage, p + e.yx).r - texture(uImage, p - e.yx).r);
  vec3 n = normalize(vec3(-slope, 0.16));
  float shine = pow(max(dot(n, normalize(vec3(-0.5, 0.65, 0.6))), 0.0), 14.0);
  float edge = 1.0 - n.z;
  vec3 c = tint(t) * (0.1 + 1.9 * t * t) * (0.75 + 0.5 * dot(n, normalize(vec3(-0.4, 0.6, 0.7))));
  c += tint(min(t + 0.25, 1.0)) * edge * 0.35 * t + shine * (0.05 + 0.25 * t) * tint(min(t + 0.4, 1.0));
  color = vec4(c, 1.0);
}`

/** A pan of melt that is hot below and cold above. */
export class Convection implements Scene {
  orbit = FLAT
  bloom = 0.3
  settle = 420
  grab = true
  forgets = true
  programs: Program[]
  private move: Program
  private look: Program
  private fluid!: Fluid
  private fresh = true
  private spot = [0.5, 0.5, 0]

  constructor(private device: Device, private kernel: Kernel) {
    this.move = device.program(SCREEN, MOVE)
    this.look = device.program(SCREEN, SHOW)
    this.programs = [this.move, this.look]
  }

  enter(frame: Frame) {
    this.fluid = Fluid.open(this.device, this.kernel, frame.detail > 0.8)
    this.fresh = true
  }

  act() {
    this.fluid.clear()
    this.fresh = true
  }

  click(frame: Frame) {
    this.spot = [...this.fluid.at(frame), 1]
  }

  update(frame: Frame) {
    const { settings, dt, time, noise } = frame
    if (dt <= 0) return
    const { fluid } = this
    const [wide, high, u, v] = fluid.window(frame)
    const heat = settings.heat / 100
    fluid.drag(frame, 300)
    const count = Math.max(3, Math.round(wide * 9))
    for (let i = 0; i < count; i++) {
      const place = (i + 0.5) / count - 0.5
      const below = Math.max(0, Math.sin(time * (0.23 + 0.07 * (i % 3)) + i * 2.3) + 0.35)
      const above = Math.max(0, Math.sin(time * (0.19 + 0.06 * (i % 4)) + i * 3.7) + 0.2)
      const sway = Math.sin(time * 0.4 + i * 1.9) * 0.03
      fluid.pour(u + place * wide + sway, v - high * 0.49, 6, below * dt * 4.5)
      fluid.pour(u + place * wide - sway, v + high * 0.49, 6, -above * dt * 4.5)
    }
    if (this.spot[2]) fluid.pour(this.spot[0], this.spot[1], 9, 2.4)
    fluid.focus(frame)
    fluid.step(dt, { swirl: settings.swirl, fade: 0.55, warm: { fade: 0.35, grade: 0.0015, lift: 12 + 110 * heat } })
    fluid.paint(this.move, { uStep: dt, uTime: time, uFresh: this.fresh, uFrame: fluid.window(frame), uSpot: this.spot }, { uNoise: noise })
    this.fresh = false
    this.spot[2] = 0
  }

  draw(frame: Frame) {
    this.fluid.show(frame, this.look, {})
  }
}
