import type { Device, Program } from "../engine/gl"
import { HEAD, PALETTE, SCREEN } from "../engine/glsl"
import type { Block, Kernel } from "../engine/kernel"
import { CARRY, CELLS, FLAT, Fluid, SHARP } from "./fluid"
import type { Frame, Scene } from "./scene"

const SIZE = 0.05

/** The distance to a body, which is also worked out below for the solver. */
const BODY = `
uniform vec4 uBody;
uniform float uShape;
float body(vec2 p) {
  p -= uBody.xy;
  if (uShape > 0.5) p = vec2(uBody.z * p.x - uBody.w * p.y, uBody.w * p.x + uBody.z * p.y);
  if (uShape < 0.5) return length(p) - ${SIZE};
  if (uShape < 1.5) {
    float t = clamp(p.x / ${SIZE * 4} + 0.35, 0.0, 1.0);
    float half_high = ${SIZE} * 2.7 * (0.2969 * sqrt(t) - 0.126 * t - 0.3516 * t * t + 0.2843 * t * t * t - 0.1015 * t * t * t * t);
    return length(p - vec2((t - 0.35) * ${SIZE * 4}, 0.0)) - half_high;
  }
  vec2 d = abs(p) - (uShape < 2.5 ? vec2(0.007, ${SIZE * 1.25}) : vec2(${SIZE * 0.85}));
  return length(max(d, 0.0)) + min(max(d.x, d.y), 0.0) - 0.002;
}`

const body = (shape: number, angle: number, dx: number, dy: number) => {
  let [x, y] = [dx, dy]
  if (shape) [x, y] = [Math.cos(angle) * dx - Math.sin(angle) * dy, Math.sin(angle) * dx + Math.cos(angle) * dy]
  if (shape === 0) return Math.hypot(x, y) - SIZE
  if (shape === 1) {
    const t = Math.min(1, Math.max(0, x / (SIZE * 4) + 0.35))
    const high = SIZE * 2.7 * (0.2969 * Math.sqrt(t) - 0.126 * t - 0.3516 * t ** 2 + 0.2843 * t ** 3 - 0.1015 * t ** 4)
    return Math.hypot(x - (t - 0.35) * SIZE * 4, y) - high
  }
  const [a, b] = shape === 2 ? [0.007, SIZE * 1.25] : [SIZE * 0.85, SIZE * 0.85]
  const [u, v] = [Math.abs(x) - a, Math.abs(y) - b]
  return Math.hypot(Math.max(u, 0), Math.max(v, 0)) + Math.min(Math.max(u, v), 0) - 0.002
}

const MOVE = `${HEAD}${PALETTE}${CARRY}${SHARP}${BODY}
in vec2 vUv;
out vec4 color;
uniform float uInlet, uThreads;
void main() {
  vec4 c = sharp(uImage, origin(vUv)) * (1.0 - uStep * 0.05);
  float row = vUv.y * uThreads;
  float thread = smoothstep(0.3, 0.16, abs(fract(row) - 0.5));
  vec3 paint = tint(floor(row) / uThreads * 1.6) * thread;
  c.rgb = mix(c.rgb, paint, smoothstep(uInlet, uInlet - 0.012, vUv.x));
  c.rgb *= smoothstep(-0.004, 0.0015, body(vUv));
  color = vec4(c.rgb, 1.0);
}`

const SHOW = `${HEAD}${PALETTE}${CARRY}${SHARP}${BODY}
in vec2 vUv;
out vec4 color;
uniform vec4 uFrame;
uniform float uTurn, uView, uWind;
void main() {
  vec2 q = vUv - 0.5;
  vec2 p = (uTurn > 0.5 ? vec2(q.y, -q.x) * uFrame.yx : q * uFrame.xy) + uFrame.zw;
  vec3 ink = sharp(uImage, p).rgb;
  vec2 e = vec2(1.0 / ${CELLS}.0, 0.0);
  vec3 c = vec3(0.004, 0.005, 0.008) + ink * 1.25;
  if (uView > 0.5) {
    float spin = (flow(p + e.xy).y - flow(p - e.xy).y - flow(p + e.yx).x + flow(p - e.yx).x) * ${CELLS / 2}.0 / uWind;
    float fast = length(flow(p)) * ${CELLS}.0 / uWind;
    float ridge = 0.72 + 0.5 * dot(ink, vec3(0.33));
    if (uView < 1.5) {
      float s = clamp(spin * 3.2, -1.6, 1.6);
      c = (s > 0.0 ? vec3(1.0, 0.24, 0.04) : vec3(0.04, 0.34, 1.0)) * s * s * 1.3 + vec3(0.006, 0.008, 0.013);
      c += vec3(1.0, 0.8, 0.6) * max(abs(s) - 1.1, 0.0) * 0.6;
    } else c = tint(0.62 + clamp(fast, 0.0, 2.0) * 0.36) * (0.06 + 0.42 * fast * fast);
    c *= ridge;
  }
  float d = body(p);
  float soft = fwidth(d);
  vec2 g = vec2(body(p + vec2(0.0015, 0.0)) - body(p - vec2(0.0015, 0.0)), body(p + vec2(0.0, 0.0015)) - body(p - vec2(0.0, 0.0015))) / 0.003;
  if (uTurn > 0.5) g = vec2(-g.y, g.x);
  float rim = smoothstep(-0.016, 0.0, d);
  vec3 n = normalize(vec3(g * rim * 1.6, 1.0));
  float lamp = max(dot(n, normalize(vec3(-0.5, 0.65, 0.6))), 0.0);
  vec3 steel = vec3(0.045, 0.05, 0.06) + vec3(0.42, 0.45, 0.5) * pow(lamp, 3.0) + vec3(1.0) * pow(lamp, 40.0) * 0.8;
  c *= 1.0 - 0.5 * smoothstep(0.012, 0.0, d);
  color = vec4(mix(c, steel, smoothstep(soft, -soft, d)), 1.0);
}`

export class Tunnel implements Scene {
  orbit = FLAT
  bloom = 0.3
  settle = 600
  grab = true
  forgets = true
  programs: Program[]
  private move: Program
  private look: Program
  private fluid!: Fluid
  private rows: Block | null = null
  private solid: Block | null = null
  private known = ""
  private fresh = true
  /** Seconds left of the nudge that starts the eddies. */
  private young = 0
  private at = [0.3, 0.5]

  constructor(private device: Device, private kernel: Kernel) {
    this.move = device.program(SCREEN, MOVE)
    this.look = device.program(SCREEN, SHOW)
    this.programs = [this.move, this.look]
  }

  enter(frame: Frame) {
    this.fluid = Fluid.open(this.device, this.kernel, frame.detail > 0.8)
    this.rows ??= this.kernel.reserve(CELLS)
    this.solid ??= this.kernel.reserve(CELLS * CELLS)
    this.at = [0.3, 0.5]
    this.known = ""
    this.young = 0.5
    this.fresh = true
  }

  /** On tall screens the wind blows upwards, so that the wake has room. */
  private window(frame: Frame) {
    const [wide, high, u, v] = this.fluid.window(frame)
    const turned = frame.camera.aspect < 0.8
    return { wide, high, turned, middle: turned ? [v, 1 - u] : [u, v] }
  }

  private values(frame: Frame) {
    const angle = (frame.settings.angle / 180) * Math.PI
    return { uBody: [...this.at, Math.cos(angle), Math.sin(angle)], uShape: frame.settings.body }
  }

  update(frame: Frame) {
    const { settings, pointer } = frame
    const dt = this.fresh ? Math.max(frame.dt, 0.001) : frame.dt
    if (dt <= 0) return
    const { fluid, kernel } = this
    const speed = 12 + settings.wind * 0.9
    const { wide, high, turned, middle } = this.window(frame)
    const left = middle[0] - (turned ? high : wide) / 2
    if (pointer.held) {
      const along = turned ? pointer.y * high : pointer.x * wide
      const up = turned ? -pointer.x * wide : pointer.y * high
      const goal = [Math.max(left + 0.1, Math.min(0.86, middle[0] + along / 2)), middle[1] + up / 2]
      this.at = this.at.map((value, i) => value + (goal[i] - value) * (1 - Math.exp(-dt * 9)))
    }
    const angle = (settings.angle / 180) * Math.PI
    const known = [settings.body, settings.angle, ...this.at.map((value) => value.toFixed(4))].join()
    if (known !== this.known) {
      this.known = known
      const solid = kernel.floats(this.solid!)
      for (let j = 0; j < CELLS; j++)
        for (let i = 0; i < CELLS; i++)
          solid[j * CELLS + i] = Math.min(1, Math.max(0, 0.5 - body(settings.body, angle, (i + 0.5) / CELLS - this.at[0], (j + 0.5) / CELLS - this.at[1]) * CELLS))
    }
    const rows = kernel.floats(this.rows!)
    rows.fill(speed)
    if (this.fresh) fluid.blow(this.rows!, 1)
    fluid.blow(this.rows!, 1, 1, Math.max(4, Math.round((left - 0.02) * CELLS)))
    fluid.blow(this.rows!, 1 - Math.exp(-dt * 0.12))
    if (this.young > 0) fluid.push(this.at[0] + SIZE * 2, this.at[1], speed, speed * 0.4, 4)
    this.young -= dt
    fluid.block(this.solid!)
    fluid.step(dt, { swirl: 9, fade: 0.02 })
    fluid.block(this.solid!)
    fluid.paint(this.move, { ...this.values(frame), uTint: frame.tint, uStep: dt, uInlet: Math.max(0.03, left + 0.004), uThreads: 44 })
    this.fresh = false
  }

  draw(frame: Frame) {
    const { wide, high, turned, middle } = this.window(frame)
    this.fluid.show(frame, this.look, {
      ...this.values(frame), uTurn: turned, uView: frame.settings.view, uWind: 12 + frame.settings.wind * 0.9, uFrame: [wide, high, ...middle],
    })
  }
}
