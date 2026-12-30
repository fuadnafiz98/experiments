import type { Device, Program } from "../engine/gl"
import { HEAD, PALETTE, SCREEN } from "../engine/glsl"
import { FLAT } from "./fluid"
import type { Frame, Scene } from "./scene"
import { band } from "./studies"

const MOST = 6

/** Adds the waves of all sources. Their sum has a steady strength at each place, and a ripple that travels. */
const SHOW = `${HEAD}${PALETTE}
in vec2 vUv;
out vec4 color;
uniform vec4 uSources[${MOST}];
uniform vec2 uSpan;
uniform float uCount, uWaves, uRipple, uPhase, uMarks;
${band([
  [0, "0.0008, 0.0009, 0.006"], [0.16, "0.001, 0.0015, 0.02"], [0.32, "0.003, 0.006, 0.3"], [0.46, "0.004, 0.06, 0.95"], [0.62, "0.01, 0.42, 1.15"], [0.8, "0.62, 0.85, 1.15"], [1, "1.05, 0.98, 1.1"],
])}
void main() {
  vec2 p = (vUv * 2.0 - 1.0) * uSpan;
  vec2 sum = vec2(0.0);
  float all = 0.0, dots = 0.0, dark = 0.0;
  float soft = fwidth(p.y);
  for (int i = 0; i < int(uCount + 0.5); i++) {
    float r = distance(p, uSources[i].xy);
    float strong = uSources[i].w / sqrt(0.6 + r);
    float a = r * uWaves + uSources[i].z;
    sum += vec2(cos(a), sin(a)) * strong;
    all += strong;
    dark += smoothstep(0.09, 0.02, r) * uSources[i].w;
    dots += (smoothstep(0.012 + soft, 0.012, r) + 0.45 * smoothstep(soft * 1.5, 0.0, abs(r - 0.034))) * uSources[i].w;
  }
  float steady = dot(sum, sum) / max(all * all, 0.001);
  float turn = atan(sum.y, sum.x) - uPhase;
  float v = steady * (1.0 + uRipple * (0.62 * cos(turn) + 0.12 * cos(2.0 * turn)) ) ;
  v = 1.0 - exp(-v * 1.25);
  float fall = exp(-dot(p, p) * 0.05);
  vec3 c = band(clamp(v * 1.02 * fall, 0.0, 0.995));
  c *= 1.0 - 0.85 * clamp(dark, 0.0, 1.0) * uMarks;
  color = vec4(mix(c, vec3(1.3), clamp(dots, 0.0, 1.0) * uMarks), 1.0);
}`

type Source = { x: number; y: number; strong: number; phase: number }

export class Interference implements Scene {
  orbit = FLAT
  bloom = 0.18
  grab = true
  programs: Program[]
  private look: Program
  private sources: Source[] = []
  private held = -1
  private clock = 0
  private phase = 0

  constructor(private device: Device) {
    this.look = device.program(SCREEN, SHOW)
    this.programs = [this.look]
    this.act()
  }

  enter() {}

  act() {
    this.sources = [{ x: -0.4, y: 0.22, strong: 1, phase: 0 }, { x: -0.2, y: 0.12, strong: 1, phase: 0 }]
    this.held = -1
  }

  private under({ camera: { aspect }, pointer }: Frame) {
    return [pointer.x * Math.max(1, aspect), pointer.y * Math.max(1, 1 / aspect)]
  }

  click(frame: Frame) {
    const [x, y] = this.under(frame)
    if (this.sources.length === MOST) this.sources.shift()
    this.sources.push({ x, y, strong: 0, phase: 0 })
    this.held = -1
  }

  update(frame: Frame) {
    const { dt, settings, pointer } = frame
    this.clock += dt * settings.sweep * 0.02
    this.phase += dt * 5
    if (pointer.held) {
      const [x, y] = this.under(frame)
      if (this.held < 0) {
        const far = this.sources.map((source) => Math.hypot(source.x - x, source.y - y))
        this.held = far.indexOf(Math.min(...far))
      }
      const source = this.sources[this.held]
      const ease = 1 - Math.exp(-dt * 8)
      source.x += (x - source.x) * ease
      source.y += (y - source.y) * ease
    } else this.held = -1
    for (const source of this.sources) source.strong += (1 - source.strong) * (1 - Math.exp(-dt * 3))
  }

  draw(frame: Frame) {
    const { settings } = frame
    const list = new Float32Array(MOST * 4)
    this.sources.forEach((source, i) => {
      const sway = i === this.held ? 0 : 0.035
      list.set([
        source.x + sway * Math.sin(this.clock * 0.7 + i * 2.4), source.y + sway * Math.cos(this.clock * 0.6 + i * 1.7),
        i * Math.sin(this.clock * 0.8 + i) * 2.6, source.strong,
      ], i * 4)
    })
    this.look.use({
      uTint: frame.tint, uNatural: frame.natural, uSpan: [Math.max(1, frame.camera.aspect), Math.max(1, 1 / frame.camera.aspect)],
      uSources: list, uCount: this.sources.length, uWaves: (Math.PI * 2) / (settings.wavelength / 100), uRipple: settings.ripple / 100,
      uPhase: this.phase, uMarks: settings.marks,
    })
    this.device.fill()
  }
}
