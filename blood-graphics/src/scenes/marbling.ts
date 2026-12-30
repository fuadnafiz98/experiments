import type { Device, Program } from "../engine/gl"
import { HEAD, PALETTE, SCREEN } from "../engine/glsl"
import type { Kernel } from "../engine/kernel"
import { CARRY, FLAT, Fluid, SHARP } from "./fluid"
import type { Frame, Scene } from "./scene"

const PAINTS = [[0.025, 0.06, 0.19], [0.62, 0.07, 0.03], [0.86, 0.76, 0.56], [0.02, 0.27, 0.29], [0.84, 0.4, 0.05], [0.02, 0.018, 0.022]]

/** A growing drop moves every point outward so that no paint is lost, after Lu, Jaffer and others, "Mathematical Marbling" (2012). Red, green and blue hold the paint. */
const MOVE = `${HEAD}${PALETTE}${CARRY}${SHARP}
in vec2 vUv;
out vec4 color;
uniform vec4 uDrop, uPaint, uComb, uRow;
uniform float uFresh;
const vec3 WATER = vec3(0.8, 0.72, 0.58);
void main() {
  if (uFresh > 0.5) {
    color = vec4(WATER, 1.0);
    return;
  }
  vec2 p = origin(vUv);
  if (uComb.w > 0.0) {
    vec2 along = uComb.xy, across = vec2(-along.y, along.x);
    float x = dot(p - 0.5, across), y = dot(p - 0.5, along);
    x += uRow.y * sin(y * uRow.z);
    float at = x / uComb.z + uRow.x;
    float gap = abs(fract(at) - 0.5) * uComb.z;
    float side = mod(floor(at), 2.0) * 2.0 - 1.0;
    float rest = exp(-uComb.z * 21.0) * uRow.w;
    p -= along * mix(1.0, side, uRow.w) * uComb.w * (exp(-gap * 42.0) - rest) / (1.0 - rest);
  }
  vec2 q = p - uDrop.xy;
  float d = dot(q, q);
  if (uDrop.w > 0.0) p = uDrop.xy + q * sqrt(max(d - uDrop.w, 0.0) / max(d, 0.0000001));
  vec4 c = sharp(uImage, p);
  float edge = sqrt(uDrop.z);
  if (uDrop.w > 0.0) c.rgb = mix(c.rgb, uPaint.w > 0.5 ? uPaint.rgb : tint(uPaint.r), smoothstep(edge + 0.0008, edge - 0.0008, sqrt(d)));
  color = c;
}`

const SHOW = `${HEAD}${SHARP}
in vec2 vUv;
out vec4 color;
uniform sampler2D uImage, uNoise;
uniform vec4 uFrame;
void main() {
  vec2 p = (vUv - 0.5) * uFrame.xy + uFrame.zw;
  vec3 c = crisp(uImage, p).rgb;
  float fibre = texture(uNoise, p * vec2(23.0, 7.0)).r + texture(uNoise, p.yx * vec2(31.0, 9.0)).g - 1.0;
  float cloud = texture(uNoise, p * 2.1).b - 0.5;
  color = vec4(c * (1.0 + fibre * 0.13 + cloud * 0.14) * 0.92, 1.0);
}`

type Drop = { x: number; y: number; size: number; paint: number; grown: number }
type Comb = { angle: number; gap: number; left: number; wave: number; pitch: number; turns: number; shift: number }

export class Marbling implements Scene {
  orbit = FLAT
  bloom = 0.03
  settle = 800
  grab = true
  forgets = true
  programs: Program[]
  private move: Program
  private look: Program
  private fluid!: Fluid
  private fresh = true
  private drops: Drop[] = []
  private combs: Comb[] = []
  private paint = 0
  private step = 0
  private wait = 0

  constructor(private device: Device, private kernel: Kernel) {
    this.move = device.program(SCREEN, MOVE)
    this.look = device.program(SCREEN, SHOW)
    this.programs = [this.move, this.look]
  }

  enter(frame: Frame) {
    this.fluid = Fluid.open(this.device, this.kernel, frame.detail > 0.8)
    this.begin()
  }

  act() {
    this.fluid.clear()
    this.begin()
  }

  private begin() {
    this.fresh = true
    this.drops = []
    this.combs = []
    this.step = 0
    this.wait = 0
  }

  private drop(x: number, y: number, size: number, rings: number) {
    for (let i = 0; i < rings; i++) this.drops.push({ x, y, size: size * (1 - (i / rings) * 0.45), paint: this.paint++ % PAINTS.length, grown: 0 })
  }

  click(frame: Frame) {
    const [x, y] = this.fluid.at(frame)
    this.drop(x, y, 0.02 + frame.settings.size * 0.0007, 4)
  }

  /** Lays a sheet: drops first, then two or three pulls of a comb, a pause, and a few new drops. */
  private plan(frame: Frame) {
    const { settings } = frame
    const step = this.step++ % 34
    const size = 0.024 + settings.size * 0.0011
    if (step < 26) {
      const turn = this.step * 2.39996
      const far = 0.98 * Math.sqrt(((step * 11) % 26 + 0.5) / 26)
      const [x, y] = this.fluid.at(frame, Math.cos(turn) * far, Math.sin(turn) * far)
      this.drop(x, y, size * (0.7 + 0.6 * ((step * 0.618) % 1)), step % 3 ? 3 : 4)
      this.wait = 0.12
      return
    }
    if (step > 28 || !settings.comb) {
      this.wait = step > 28 ? 1.2 : 0
      return
    }
    const pass = step - 26
    const swirl = settings.comb === 3
    this.combs.push({
      angle: pass % 2 ? 0 : Math.PI / 2, gap: swirl ? 0.13 : pass === 1 ? 0.045 : 0.07, left: pass === 2 && !swirl ? 0.05 : 0.1,
      wave: settings.comb === 1 ? 0 : swirl ? 0.05 : 0.025, pitch: swirl ? 24 : 34, turns: pass || settings.comb === 1 ? 1 : 0, shift: pass * 0.5,
    })
    this.wait = 0.5
  }

  update(frame: Frame) {
    const { settings } = frame
    const dt = this.fresh ? Math.max(frame.dt, 0.001) : frame.dt
    if (dt <= 0) return
    const { fluid } = this
    fluid.drag(frame, 300)
    this.wait -= dt
    if (settings.auto && !this.fresh && !this.drops.length && !this.combs.length && this.wait <= 0) this.plan(frame)
    fluid.step(dt, { swirl: 0, fade: 5 })
    let place = [9, 9, 0, 0]
    let paint = [0, 0, 0, 1]
    const drop = this.drops[0]
    if (drop) {
      const most = drop.size ** 2
      const more = Math.min(most - drop.grown, most * dt * 8)
      drop.grown += more
      place = [drop.x, drop.y, drop.grown, more]
      paint = frame.natural ? [...PAINTS[drop.paint], 1] : [drop.paint / PAINTS.length, 0, 0, 0]
      if (drop.grown >= most * 0.999) this.drops.shift()
    }
    const comb = drop ? undefined : this.combs[0]
    let pull = 0
    if (comb) {
      pull = Math.min(comb.left, dt * 0.13)
      comb.left -= pull
      if (comb.left <= 0.0001) this.combs.shift()
    }
    fluid.paint(this.move, {
      uTint: frame.tint, uStep: dt, uFresh: this.fresh, uDrop: place, uPaint: paint,
      uComb: comb ? [Math.cos(comb.angle), Math.sin(comb.angle), comb.gap, pull] : [1, 0, 1, 0],
      uRow: comb ? [comb.shift, comb.wave, comb.pitch, comb.turns] : [0, 0, 0, 0],
    })
    this.fresh = false
  }

  draw(frame: Frame) {
    this.fluid.show(frame, this.look, {}, { uNoise: frame.noise })
  }
}
