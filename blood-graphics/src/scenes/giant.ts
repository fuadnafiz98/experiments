import type { Device, Program } from "../engine/gl"
import { HEAD, PALETTE, SCREEN } from "../engine/glsl"
import type { Block, Kernel } from "../engine/kernel"
import { CARRY, CELLS, FLAT, Fluid, SHARP } from "./fluid"
import type { Frame, Scene } from "./scene"

const SPAN = 0.86
const BELTS = 7
const RADIUS = 0.8

/** Red is the shade of the clouds and green the share of storm clouds. */
const MOVE = `${HEAD}${CARRY}${SHARP}
in vec2 vUv;
out vec4 color;
uniform sampler2D uNoise;
uniform vec4 uStorm, uSpot;
uniform float uFresh, uTime;
void main() {
  float up = (vUv.y - 0.5) / ${SPAN};
  vec2 drift = vec2(uTime * 0.003, 0.0);
  float n = texture(uNoise, vUv * vec2(1.4, 3.0) + drift).r + 0.5 * texture(uNoise, vUv * vec2(4.0, 9.0) - drift).g - 0.75;
  float line = up + n * 0.035;
  float belt = 0.5 + 0.34 * sin(line * ${(BELTS * Math.PI * 2).toFixed(4)}) + 0.16 * sin(line * 73.0 + 1.3) + 0.1 * sin(line * 157.0);
  belt = mix(belt, 0.28 + n * 0.3, smoothstep(0.34, 0.5, abs(up)));
  vec2 c = uFresh > 0.5 ? vec2(belt, 0.0) : sharp(uImage, origin(vUv)).rg;
  c.r += (belt - c.r) * uStep * 0.25;
  c.g *= 1.0 - uStep * 0.09;
  vec2 q = (vUv - uStorm.xy) / vec2(1.45, 1.0) / uStorm.z;
  float d = length(q);
  float eye = smoothstep(1.0, 0.72, d) * uStorm.w;
  c = mix(c, vec2(0.5 + 0.34 * sin(d * 7.0 + atan(q.y, q.x) * 2.0 + n * 6.0 - uTime * 0.5), 1.0), eye * min(1.0, uStep * 0.9));
  q = (vUv - uSpot.xy) / 0.024;
  c = mix(c, vec2(1.0, 0.15), uSpot.z * smoothstep(1.0, 0.6, length(q)));
  color = vec4(clamp(c, 0.0, 1.0), 0.0, 1.0);
}`

const SHOW = `${HEAD}${PALETTE}${SHARP}
in vec2 vUv;
out vec4 color;
uniform sampler2D uImage;
uniform vec4 uPlace;
uniform float uPlanet, uNatural;
vec3 ramp(float t, vec3 a, vec3 b, vec3 c, vec3 d) {
  t = clamp(t, 0.0, 1.0) * 3.0;
  return t < 1.0 ? mix(a, b, t) : t < 2.0 ? mix(b, c, t - 1.0) : mix(c, d, t - 2.0);
}
vec3 clouds(vec2 c) {
  vec3 base = uPlanet < 0.5 ? ramp(c.r, vec3(0.13, 0.042, 0.016), vec3(0.4, 0.15, 0.055), vec3(0.7, 0.48, 0.28), vec3(0.93, 0.87, 0.75))
    : uPlanet < 1.5 ? ramp(c.r, vec3(0.42, 0.29, 0.13), vec3(0.62, 0.47, 0.24), vec3(0.8, 0.66, 0.4), vec3(0.92, 0.83, 0.62))
    : ramp(c.r, vec3(0.008, 0.05, 0.3), vec3(0.02, 0.15, 0.55), vec3(0.08, 0.36, 0.8), vec3(0.6, 0.85, 1.0));
  vec3 storm = uPlanet < 0.5 ? mix(vec3(0.45, 0.06, 0.02), vec3(0.8, 0.27, 0.12), c.r) : uPlanet < 1.5 ? vec3(0.95, 0.88, 0.72) : mix(vec3(0.004, 0.02, 0.13), vec3(0.03, 0.12, 0.4), c.r);
  if (uNatural < 0.5) {
    base = tint(c.r * 0.7) * (0.25 + 0.75 * c.r);
    storm = tint(c.r * 0.5 + 0.55);
  }
  return mix(base, storm, c.g);
}
void main() {
  vec2 q = ((vUv * 2.0 - 1.0) * uPlace.xy + uPlace.zw) / ${RADIUS};
  float far = dot(q, q);
  vec3 sun = normalize(vec3(-0.62, 0.32, 0.7));
  vec2 cell = floor(gl_FragCoord.xy / 3.0);
  float pick = fract(sin(dot(cell, vec2(12.9898, 78.233))) * 43758.5453);
  vec3 c = vec3(0.7, 0.8, 1.0) * step(0.9988, pick) * fract(pick * 7919.0) * 0.55;
  vec3 air = uNatural < 0.5 ? tint(0.6) : uPlanet < 1.5 ? vec3(1.0, 0.7, 0.42) : vec3(0.25, 0.55, 1.0);
  float r = sqrt(far);
  float soft = fwidth(r);
  float disk = smoothstep(1.0 + soft, 1.0 - soft, r);
  vec3 n = vec3(q, sqrt(max(1.0 - far, 0.0)));
  vec3 round = normalize(vec3(q, 0.25));
  c = mix(c + air * exp(-max(r - 1.0, 0.0) * 34.0) * 0.16 * smoothstep(-0.2, 0.7, dot(round, sun)), vec3(0.0), disk);
  if (disk > 0.0) {
    float lat = asin(clamp(n.y, -1.0, 1.0)), lon = atan(n.x, max(n.z, 0.0001));
    vec2 p = 0.5 + vec2(lon, lat) / 3.14159265 * ${SPAN};
    vec2 e = vec2(1.0 / 640.0, 0.0);
    vec2 slope = vec2(texture(uImage, p + e.xy).r - texture(uImage, p - e.xy).r, texture(uImage, p + e.yx).r - texture(uImage, p - e.yx).r);
    float light = max(dot(normalize(n - vec3(slope * 0.35, 0.0)), sun), 0.0);
    light = light * 1.45 * mix(0.55, 1.0, pow(max(n.z, 0.0), 0.5));
    vec3 body = clouds(sharp(uImage, p).rg) * light;
    body += air * pow(1.0 - n.z, 3.0) * 0.45 * max(dot(n, sun) + 0.15, 0.0);
    c = mix(c, body, disk);
  }
  color = vec4(c, 1.0);
}`

export class Giant implements Scene {
  orbit = FLAT
  bloom = 0.14
  settle = 700
  grab = true
  forgets = true
  programs: Program[]
  private move: Program
  private look: Program
  private fluid!: Fluid
  private rows: Block | null = null
  private fresh = true
  private spot = [9, 9, 0]
  private storms: { x: number; y: number; way: number; left: number }[] = []

  constructor(private device: Device, private kernel: Kernel) {
    this.move = device.program(SCREEN, MOVE)
    this.look = device.program(SCREEN, SHOW)
    this.programs = [this.move, this.look]
  }

  enter(frame: Frame) {
    this.fluid = Fluid.open(this.device, this.kernel, frame.detail > 0.8)
    this.rows ??= this.kernel.reserve(CELLS)
    this.storms = []
    this.fresh = true
  }

  /** Half the size of the screen in units of its shorter side, and the shift of its centre. */
  private place({ camera: { aspect, shift } }: Frame) {
    const x = Math.max(1, aspect)
    const y = Math.max(1, 1 / aspect)
    return [x, y, shift[0] * x, shift[1] * y]
  }

  /** The place in the clouds under the pointer. */
  private under(frame: Frame) {
    const [x, y, u, v] = this.place(frame)
    const q = [(frame.pointer.x * x + u) / RADIUS, (frame.pointer.y * y + v) / RADIUS]
    const far = Math.hypot(...q)
    if (far > 0.99) return null
    const deep = Math.sqrt(1 - far * far)
    return [0.5 + (Math.atan2(q[0], deep) / Math.PI) * SPAN, 0.5 + (Math.asin(q[1]) / Math.PI) * SPAN]
  }

  private wind(y: number) {
    return Math.cos(((y - 0.5) / SPAN) * BELTS * Math.PI * 2)
  }

  click(frame: Frame) {
    const at = this.under(frame)
    if (!at) return
    this.spot = [...at, 1]
    this.storms.push({ x: at[0], y: at[1], way: at[1] > 0.5 ? -1 : 1, left: 14 })
    if (this.storms.length > 5) this.storms.shift()
  }

  update(frame: Frame) {
    const { settings, time, noise } = frame
    const dt = this.fresh ? Math.max(frame.dt, 0.001) : frame.dt
    if (dt <= 0) return
    const { fluid } = this
    const force = settings.wind / 100
    const wild = settings.storms / 100
    const rows = this.kernel.floats(this.rows!)
    for (let j = 0; j < CELLS; j++) {
      const y = (j + 0.5) / CELLS
      rows[j] = this.wind(y) * 32 * force * Math.max(0, 1 - (Math.abs(y - 0.5) / 0.47) ** 4)
    }
    fluid.blow(this.rows!, this.fresh ? 1 : 1 - Math.exp(-dt * 2.2))
    /** The turning of a planet holds back motion towards its poles, which keeps the belts together. */
    fluid.flatten(1 - Math.exp(-dt * (5.2 - 3.4 * wild)))
    const under = this.under(frame)
    if (under && frame.pointer.active) fluid.drag(frame, 200, under)
    else fluid.drag({ ...frame, pointer: { ...frame.pointer, active: false } })
    const gusts = wild * dt * 14
    for (let i = 0; i < Math.floor(gusts + Math.random()); i++) {
      const y = 0.16 + Math.random() * 0.68
      fluid.spin(0.06 + Math.random() * 0.88, y, 2.5 + Math.random() * 3.5, (Math.random() - 0.5) * 50 * wild)
    }
    const great = [0.44 + 0.12 * Math.sin(time * 0.07 - 0.6), 0.5 - 0.215 * SPAN, 0.052, wild > 0.05 ? 1 : 0]
    if (great[3]) fluid.spin(great[0], great[1], 9, dt * 150)
    for (const storm of this.storms) {
      storm.left -= dt
      storm.x += (this.wind(storm.y) * 34 * force * 0.6 * dt) / CELLS
      fluid.spin(storm.x, storm.y, 5, dt * 150 * storm.way * Math.min(1, storm.left))
    }
    this.storms = this.storms.filter((storm) => storm.left > 0 && storm.x > 0.05 && storm.x < 0.95)
    fluid.step(dt, { swirl: 6 + 22 * wild, fade: 0.25 })
    fluid.paint(this.move, { uStep: dt, uTime: time, uFresh: this.fresh, uStorm: great, uSpot: this.spot }, { uNoise: noise })
    this.fresh = false
    this.spot[2] = 0
  }

  draw(frame: Frame) {
    this.fluid.show(frame, this.look, { uPlace: this.place(frame), uPlanet: frame.settings.planet, uNatural: frame.natural })
  }
}
