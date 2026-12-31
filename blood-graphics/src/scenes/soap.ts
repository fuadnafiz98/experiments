import type { Device, Program } from "../engine/gl"
import { HEAD, PALETTE, SCREEN } from "../engine/glsl"
import type { Kernel } from "../engine/kernel"
import { films } from "./film"
import { CARRY, FLAT, Fluid, SHARP, STROKE } from "./fluid"
import type { Frame, Scene } from "./scene"

const MOST = 2000
const COLORS = 1024

/** Thickness of a film that has drained, as a share of the middle. `up` runs from 0 at the bottom of the screen to 1. */
const REST = `
uniform float uThick, uDrain;
float rest(float up) { return uThick * max(0.03, 1.0 + uDrain * (0.5 - up) * 1.9); }`

const MOVE = `${HEAD}${CARRY}${SHARP}${STROKE}${REST}
in vec2 vUv;
out vec4 color;
uniform sampler2D uNoise;
uniform vec4 uLine, uSpot, uFrame;
uniform float uFresh, uSettle, uStrong;
void main() {
  float up = (vUv.y - uFrame.w) / uFrame.y + 0.5;
  float calm = rest(up);
  if (uFresh > 0.5) {
    float n = texture(uNoise, vUv * vec2(1.1, 0.8)).r + 0.5 * texture(uNoise, vUv * 2.3 + 0.4).g - 0.75;
    color = vec4(calm * (1.0 + n * 0.45), 0.0, 0.0, 1.0);
    return;
  }
  float h = sharp(uImage, origin(vUv)).r;
  h += (calm - h) * uSettle;
  float line = stroke(vUv, uLine);
  h *= 1.0 - 0.1 * uStrong * exp(-line * line * 2600.0);
  vec2 gap = (vUv - uSpot.xy) / uSpot.z;
  h += uSpot.w * uThick * exp(-dot(gap, gap));
  color = vec4(clamp(h, 0.004, ${MOST / 1000}.0), 0.0, 0.0, 1.0);
}`

const SHOW = `${HEAD}${PALETTE}${SHARP}
in vec2 vUv;
out vec4 color;
uniform sampler2D uImage, uFilm;
uniform vec4 uFrame;
uniform float uNatural;
void main() {
  vec2 p = (vUv - 0.5) * uFrame.xy + uFrame.zw;
  float h = crisp(uImage, p).r;
  vec2 e = vec2(1.5 / 768.0, 0.0);
  vec2 slope = vec2(texture(uImage, p + e.xy).r - texture(uImage, p - e.xy).r, texture(uImage, p + e.yx).r - texture(uImage, p - e.yx).r);
  vec3 film = texture(uFilm, vec2(h / ${MOST / 1000}.0, 0.5)).rgb;
  float bright = dot(film, vec3(0.3, 0.5, 0.2));
  film = max(mix(vec3(bright), film, 0.74), 0.0) * 0.9;
  vec3 c = uNatural > 0.5 ? film : tint(h * 1.6) * (0.25 + bright);
  vec2 q = (vUv - 0.5) * vec2(uFrame.x / uFrame.y, 1.0) + slope * 1.6;
  vec2 lamp = abs((q - vec2(-0.32, 0.27)) * mat2(0.94, 0.34, -0.34, 0.94)) - vec2(0.17, 0.1);
  float window = smoothstep(0.05, -0.03, max(lamp.x, lamp.y));
  float glow = 0.62 + 0.38 * smoothstep(1.1, 0.1, length(q - vec2(-0.2, 0.2)));
  color = vec4(c * glow * (0.62 + 0.55 * window) + bright * window * 0.16, 1.0);
}`

export class Soap implements Scene {
  orbit = FLAT
  bloom = 0.12
  settle = 200
  grab = true
  forgets = true
  programs: Program[]
  private move: Program
  private look: Program
  private fluid!: Fluid
  private colors: WebGLTexture | null = null
  private fresh = true
  private puff = [0.5, 0.5, 0]
  private wait = 0

  constructor(private device: Device, private kernel: Kernel) {
    this.move = device.program(SCREEN, MOVE)
    this.look = device.program(SCREEN, SHOW)
    this.programs = [this.move, this.look]
  }

  enter(frame: Frame) {
    const { gl } = this.device
    this.fluid = Fluid.open(this.device, this.kernel, frame.detail > 0.8)
    this.fresh = true
    if (this.colors) return
    this.colors = this.device.texture(COLORS, 1, gl.RGBA16F, gl.LINEAR)
    this.device.upload(this.colors, COLORS, 1, gl.RGBA, gl.FLOAT, films(COLORS, MOST))
  }

  act() {
    this.fluid.clear()
    this.fresh = true
  }

  click(frame: Frame) {
    this.puff = [...this.fluid.at(frame), 1]
  }

  update(frame: Frame) {
    const { settings, time, pointer, noise } = frame
    const { fluid } = this
    const dt = this.fresh ? Math.max(frame.dt, 0.001) : frame.dt
    if (dt <= 0) return
    const { line, strong } = fluid.drag(frame, 260)
    const drain = settings.drain / 100
    const spot = [9, 9, 1, 0]
    this.wait -= dt
    if (settings.drift) {
      if (!pointer.active)
        for (const k of [0, 1]) {
          const turn = time * (0.31 + k * 0.12) + k * 2.6
          fluid.push(0.5 + 0.3 * Math.sin(turn), 0.5 + 0.2 * Math.cos(turn * 1.37 + k), Math.cos(turn) * 34, -Math.sin(turn * 1.37 + k) * 30, 11)
        }
      if (this.wait <= 0) {
        this.wait = 0.25 + Math.random() * 0.5
        const thin = Math.random() < 0.7
        const [x, y] = fluid.at(frame, Math.random() * 2.2 - 1.1, thin ? -0.95 + Math.random() * 0.5 : 0.6 + Math.random() * 0.5)
        const size = 0.012 + Math.random() * 0.022
        fluid.pour(x, y, size * 192, thin ? -0.9 : 0.9)
        spot.splice(0, 4, x, y, size, thin ? -0.32 : 0.32)
      }
    }
    const burst = this.puff[2]
    fluid.focus(frame)
    fluid.step(dt, {
      swirl: settings.swirl, fade: 0.35, burst: [this.puff[0], this.puff[1], burst > 0.02 ? burst * 30 : 0],
      warm: { fade: 0.25, grade: 0.011 * drain, lift: -130 * drain },
    })
    fluid.paint(this.move, {
      uStep: dt, uLine: line, uStrong: strong, uSpot: spot, uFrame: fluid.window(frame), uFresh: this.fresh,
      uThick: settings.thickness / 1000, uDrain: drain, uSettle: 1 - Math.exp(-dt * 0.16),
    }, { uNoise: noise })
    this.fresh = false
    this.puff[2] = burst > 0.02 ? burst * Math.exp(-dt * 7) : 0
  }

  draw(frame: Frame) {
    this.fluid.show(frame, this.look, { uNatural: frame.natural }, { uFilm: this.colors! })
  }
}
