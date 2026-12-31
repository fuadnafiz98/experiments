import type { Device, Program } from "../engine/gl"
import { HEAD, PALETTE, SCREEN } from "../engine/glsl"
import type { Kernel } from "../engine/kernel"
import { CARRY, FLAT, Fluid, SHARP } from "./fluid"
import type { Frame, Scene } from "./scene"

/** How much red, green and blue the metals reflect. */
const METALS = [[1, 0.72, 0.3], [0.95, 0.94, 0.92], [0.96, 0.52, 0.36], [0.16, 0.17, 0.2]]

/** The flow folds a slowly returning pattern of noise. Its value is the height of the metal. */
const MOVE = `${HEAD}${CARRY}${SHARP}
in vec2 vUv;
out vec4 color;
uniform sampler2D uNoise;
uniform vec4 uSpot;
uniform float uFresh, uTime;
void main() {
  vec2 q = vUv + vec2(uTime * 0.004, -uTime * 0.003);
  float calm = texture(uNoise, q * vec2(0.9, 0.7)).r * 0.75 + texture(uNoise, q.yx * 1.7 + 0.3).g * 0.35;
  float h = uFresh > 0.5 ? calm : sharp(uImage, origin(vUv)).r;
  h += (calm - h) * uStep * 0.22;
  vec2 gap = (vUv - uSpot.xy) / 0.03;
  h += uSpot.z * 0.5 * exp(-dot(gap, gap));
  color = vec4(h, 0.0, 0.0, 1.0);
}`

const SHOW = `${HEAD}${PALETTE}${SHARP}
in vec2 vUv;
out vec4 color;
uniform sampler2D uImage;
uniform vec4 uFrame;
uniform vec3 uMetal;
uniform float uFolds, uNatural;
float height(vec2 p) {
  float h = texture(uImage, p).r;
  return 0.5 - 0.5 * cos(h * uFolds);
}
float panel(vec2 p, vec2 middle, vec2 size, float soft) {
  vec2 d = abs(p - middle) - size;
  return smoothstep(soft, -soft, max(d.x, d.y));
}
float room(vec3 r) {
  vec2 q = r.xy / (1.0 + max(r.z, 0.0));
  float light = 0.06 + 0.55 * smoothstep(-0.35, 0.7, q.y - q.x * 0.3) + 0.5 * exp(-dot(q - vec2(-0.05, 0.1), q - vec2(-0.05, 0.1)) * 14.0);
  light += 2.6 * panel(q, vec2(-0.42, 0.36), vec2(0.17, 0.2), 0.05);
  light += 1.3 * panel(q, vec2(0.5, 0.12), vec2(0.07, 0.42), 0.05);
  light += 0.7 * panel(q, vec2(0.05, -0.55), vec2(0.4, 0.05), 0.06);
  return light;
}
void main() {
  vec2 p = (vUv - 0.5) * uFrame.xy + uFrame.zw;
  float e = 2.2 / 768.0, w = 14.0 / 768.0;
  float a = height(p + vec2(e, 0.0)), b = height(p - vec2(e, 0.0)), c = height(p + vec2(0.0, e)), d = height(p - vec2(0.0, e));
  vec2 slope = vec2(a - b, c - d);
  slope /= sqrt(1.0 + dot(slope, slope) * 5.0);
  vec2 swell = vec2(texture(uImage, p + vec2(w, 0.0)).r - texture(uImage, p - vec2(w, 0.0)).r, texture(uImage, p + vec2(0.0, w)).r - texture(uImage, p - vec2(0.0, w)).r);
  vec3 n = normalize(vec3(-slope * 2.1 - swell * 1.1, 1.0));
  vec3 eye = normalize(vec3((vUv - 0.5) * vec2(uFrame.x / uFrame.y, 1.0) * 0.5, -1.4));
  vec3 r = reflect(eye, n);
  float h = height(p);
  float shade = 0.45 + 0.55 * h;
  float light = room(r) * shade;
  float edge = pow(1.0 - max(dot(-eye, n), 0.0), 5.0);
  vec3 metal = uNatural > 0.5 ? uMetal : tint(h * 0.6 + p.x * 0.4);
  vec3 deep = metal * metal;
  color = vec4(light * mix(mix(deep, metal, clamp(light, 0.0, 1.0)), vec3(1.0), edge), 1.0);
}`

export class Gold implements Scene {
  orbit = FLAT
  bloom = 0.22
  settle = 300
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

  click(frame: Frame) {
    this.spot = [...this.fluid.at(frame), 1]
  }

  update(frame: Frame) {
    const { settings, time, pointer, noise } = frame
    const dt = this.fresh ? Math.max(frame.dt, 0.001) : frame.dt
    if (dt <= 0) return
    const { fluid } = this
    fluid.drag(frame, 260)
    if (!pointer.active && settings.drift)
      for (const k of [0, 1, 2]) {
        const turn = time * (0.33 + k * 0.09) + k * 2.1
        fluid.push(0.5 + 0.3 * Math.sin(turn), 0.5 + 0.26 * Math.cos(turn * 1.31 + k), Math.cos(turn) * 34, -Math.sin(turn * 1.31 + k) * 34, 11)
      }
    const burst = this.spot[2]
    fluid.focus(frame)
    fluid.step(dt, { swirl: settings.swirl, fade: 0.5, burst: [this.spot[0], this.spot[1], burst > 0.02 ? burst * 26 : 0] })
    fluid.paint(this.move, { uStep: dt, uTime: time, uFresh: this.fresh, uSpot: [this.spot[0], this.spot[1], burst > 0.9 ? 1 : 0, 0] }, { uNoise: noise })
    this.fresh = false
    this.spot[2] = burst > 0.02 ? burst * Math.exp(-dt * 7) : 0
  }

  draw(frame: Frame) {
    this.fluid.show(frame, this.look, { uMetal: METALS[frame.settings.metal], uFolds: 6 + frame.settings.folds * 0.4, uNatural: frame.natural })
  }
}
