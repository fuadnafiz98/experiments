import type { Device, Program } from "../engine/gl"
import { HEAD, PALETTE, SCREEN } from "../engine/glsl"
import type { Kernel } from "../engine/kernel"
import { CARRY, CELLS, FLAT, Fluid, SHARP } from "./fluid"
import type { Frame, Scene } from "./scene"

const COUNT = 3

/** Red, green and blue hold the colour of the smoke times its thickness, and alpha the thickness. */
const MOVE = `${HEAD}${PALETTE}${CARRY}${SHARP}
in vec2 vUv;
out vec4 color;
uniform vec4 uVents[${COUNT}], uPuff;
uniform float uKeep, uClear, uAmount;
void main() {
  vec4 c = sharp(uImage, origin(vUv)) * uKeep;
  for (int i = 0; i < ${COUNT}; i++) {
    vec2 q = (vUv - uVents[i].xy) / uVents[i].z;
    float add = exp(-dot(q, q)) * uAmount * uStep;
    c += vec4(tint(uVents[i].w), 1.0) * add;
  }
  vec2 q = (vUv - uPuff.xy) / 0.035;
  c += vec4(tint(uPuff.w), 1.0) * exp(-dot(q, q)) * uPuff.z;
  color = min(c, vec4(6.0)) * uClear;
}`

const SHOW = `${HEAD}${PALETTE}${SHARP}
in vec2 vUv;
out vec4 color;
uniform sampler2D uImage;
uniform vec4 uFrame;
void main() {
  vec2 p = (vUv - 0.5) * uFrame.xy + uFrame.zw;
  vec4 c = crisp(uImage, p);
  vec2 lamp = vec2(uFrame.z - uFrame.x * 0.55, uFrame.w + uFrame.y * 0.7);
  vec2 way = normalize(lamp - p);
  float before = 0.0, step = 0.005, gone = 0.0;
  for (int i = 0; i < 9; i++) {
    before += texture(uImage, p + way * (gone += step)).a * step;
    step *= 1.22;
  }
  float lit = exp(-before * 20.0);
  float body = 1.0 - exp(-c.a * c.a * 1.1 - c.a * 0.35);
  vec3 look = c.rgb / max(c.a, 0.0001);
  float thin = exp(-c.a * 1.1);
  float far = 1.0 / (0.6 + 2.2 * dot(p - lamp, p - lamp));
  vec3 smoke = look * (0.09 + 1.75 * lit * far) + mix(look, vec3(1.0), 0.6) * lit * far * thin * 0.55;
  vec3 back = vec3(0.004, 0.005, 0.009) + vec3(0.03, 0.034, 0.05) * exp(-3.5 * dot(p - lamp, p - lamp));
  color = vec4(back * (1.0 - body) + smoke * body, 1.0);
}`

export class Smoke implements Scene {
  orbit = FLAT
  bloom = 0.16
  settle = 420
  grab = true
  forgets = true
  programs: Program[]
  private move: Program
  private look: Program
  private fluid!: Fluid
  private puff = [0.5, 0.5, 0, 0]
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
    this.fluid.clear()
    this.wipe = true
  }

  click(frame: Frame) {
    this.puff = [...this.fluid.at(frame), 1, this.puff[3] + 0.23]
  }

  update(frame: Frame) {
    const { settings, dt, time } = frame
    if (dt <= 0) return
    const { fluid } = this
    const [wide, high, u, v] = fluid.window(frame)
    const size = Math.min(0.026, wide * 0.045)
    fluid.drag(frame)
    const vents: number[] = []
    for (let i = 0; i < COUNT; i++) {
      const x = u + (i - (COUNT - 1) / 2) * wide * 0.3 + Math.sin(time * (0.5 + i * 0.17) + i * 2) * wide * 0.04
      const y = v - high * 0.36
      vents.push(x, y, size, i * 0.31 + time * 0.015)
      fluid.pour(x, y, size * CELLS * 1.1, dt * 5)
      fluid.push(x, y, Math.sin(time * (1.3 + i * 0.4) + i * 1.7) * 26, 42, size * CELLS * 0.8)
    }
    const burst = this.puff[2]
    if (burst > 0.9) fluid.pour(this.puff[0], this.puff[1], 8, 1.2)
    fluid.focus(frame)
    fluid.step(dt, {
      swirl: settings.swirl, fade: 0.5, burst: [this.puff[0], this.puff[1], burst > 0.02 ? burst * 26 : 0],
      warm: { fade: 0.5, grade: 0, lift: settings.rise * 1.1 },
    })
    fluid.paint(this.move, {
      uTint: frame.tint, uStep: dt, uKeep: Math.exp(-dt * 0.3), uClear: this.wipe ? 0 : 1, uAmount: settings.amount * 0.16,
      uVents: new Float32Array(vents), uPuff: [this.puff[0], this.puff[1], burst > 0.9 ? 2.4 : 0, this.puff[3]],
    })
    this.wipe = false
    this.puff[2] = burst > 0.02 ? burst * Math.exp(-dt * 8) : 0
  }

  draw(frame: Frame) {
    this.fluid.show(frame, this.look, {})
  }
}
