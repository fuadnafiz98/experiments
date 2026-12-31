import type { Device, Program } from "../engine/gl"
import { HEAD, PALETTE, SCREEN } from "../engine/glsl"
import type { Kernel } from "../engine/kernel"
import { CARRY, FLAT, Fluid, SHARP, STROKE } from "./fluid"
import type { Frame, Scene } from "./scene"

/** How fast the food comes in and how fast the grower dies, after Pearson, "Complex Patterns in a Simple System" (1993). */
const KINDS = [[0.0545, 0.062], [0.029, 0.057], [0.03, 0.062], [0.039, 0.058], [0.058, 0.065]]

/** Red is the food that was eaten, green the grower, and blue remembers where the grower was. */
const MOVE = `${HEAD}${CARRY}${SHARP}
in vec2 vUv;
out vec4 color;
uniform float uFresh;
void main() {
  vec4 c = sharp(uImage, origin(vUv));
  color = uFresh > 0.5 ? vec4(0.0, 0.0, 0.0, 1.0) : c;
}`

const GROW = `${HEAD}${STROKE}
in vec2 vUv;
out vec4 color;
uniform sampler2D uImage;
uniform vec4 uLine, uRing;
uniform vec2 uKind;
uniform float uStrong;
vec4 near(ivec2 at, ivec2 most) { return texelFetch(uImage, clamp(at, ivec2(0), most), 0); }
void main() {
  ivec2 i = ivec2(gl_FragCoord.xy), most = textureSize(uImage, 0) - 1;
  vec4 c = texelFetch(uImage, i, 0);
  vec2 side = near(i + ivec2(1, 0), most).rg + near(i - ivec2(1, 0), most).rg + near(i + ivec2(0, 1), most).rg + near(i - ivec2(0, 1), most).rg;
  vec2 corner = near(i + 1, most).rg + near(i - 1, most).rg + near(i + ivec2(1, -1), most).rg + near(i + ivec2(-1, 1), most).rg;
  vec2 spread = side * 0.2 + corner * 0.05 - c.rg;
  float eaten = (1.0 - c.r) * c.g * c.g;
  float a = c.r + spread.r + eaten - uKind.x * c.r;
  float b = c.g + spread.g * 0.5 + eaten - (uKind.x + uKind.y) * c.g;
  float line = stroke(vUv, uLine);
  b = max(b, 0.6 * uStrong * smoothstep(0.012, 0.006, line));
  float ring = abs(distance(vUv, uRing.xy) - uRing.z);
  b = max(b, 0.6 * uRing.w * smoothstep(0.009, 0.004, ring));
  color = vec4(clamp(vec2(a, b), 0.0, 1.0), mix(c.b, b, 0.0025), 1.0);
}`

const SHOW = `${HEAD}${PALETTE}${SHARP}
in vec2 vUv;
out vec4 color;
uniform sampler2D uImage;
uniform vec4 uFrame;
uniform float uTime;
void main() {
  vec2 p = (vUv - 0.5) * uFrame.xy + uFrame.zw;
  vec4 c = crisp(uImage, p);
  vec2 e = vec2(1.0 / float(textureSize(uImage, 0).x), 0.0);
  vec2 slope = vec2(texture(uImage, p + e.xy).g - texture(uImage, p - e.xy).g, texture(uImage, p + e.yx).g - texture(uImage, p - e.yx).g);
  vec3 n = normalize(vec3(-slope, 0.13));
  float high = smoothstep(0.08, 0.32, c.g);
  float lit = max(dot(n, normalize(vec3(-0.5, 0.7, 0.55))), 0.0);
  vec3 half_way = normalize(vec3(-0.5, 0.7, 1.55));
  float shine = pow(max(dot(n, half_way), 0.0), 60.0);
  float hue = 0.1 + c.b * 2.4 + dot(p, vec2(0.5, 0.35));
  vec3 body = tint(hue) * (0.12 + 1.15 * lit);
  vec3 ground = tint(hue + 0.42) * (0.03 + 0.09 * lit) * (0.4 + c.r);
  color = vec4(mix(ground, body, high) + shine * mix(0.06, 0.75, high) + tint(hue + 0.2) * pow(1.0 - n.z, 2.0) * 0.3, 1.0);
}`

/** A growing pattern of two chemicals that a slow flow stretches. */
export class Patterns implements Scene {
  orbit = FLAT
  bloom = 0.22
  settle = 260
  grab = true
  forgets = true
  programs: Program[]
  private move: Program
  private grow: Program
  private look: Program
  private fluid!: Fluid
  private fresh = true
  private rings: number[][] = []
  private young = 0

  constructor(private device: Device, private kernel: Kernel) {
    this.move = device.program(SCREEN, MOVE)
    this.grow = device.program(SCREEN, GROW)
    this.look = device.program(SCREEN, SHOW)
    this.programs = [this.move, this.grow, this.look]
  }

  enter() {
    this.fluid = Fluid.open(this.device, this.kernel, false)
    this.start()
  }

  act() {
    this.fluid.clear()
    this.start()
  }

  private start() {
    this.fresh = true
    this.young = 6
    this.rings = Array.from({ length: 44 }, (_, i) => {
      const turn = i * 2.39996
      const far = 0.46 * Math.sqrt((i + 0.3) / 44)
      return [0.5 + far * Math.cos(turn), 0.5 + far * Math.sin(turn), 0.006 + 0.016 * ((i * 0.37) % 1), 1]
    })
  }

  click(frame: Frame) {
    this.rings.push([...this.fluid.at(frame), 0.035, 1])
  }

  update(frame: Frame) {
    const { settings, dt, time, detail } = frame
    if (dt <= 0) return
    const { fluid } = this
    const { line, strong } = fluid.drag(frame, 60 * (settings.stir / 100))
    const flow = settings.stir / 100
    for (const k of [0, 1, 2]) {
      const turn = time * (0.17 + k * 0.06) + k * 2.1
      fluid.push(0.5 + 0.3 * Math.sin(turn), 0.5 + 0.3 * Math.cos(turn * 1.31 + k), Math.cos(turn) * 26 * flow, -Math.sin(turn * 1.31 + k) * 26 * flow, 16)
    }
    if (fluid.focus(frame)) this.act()
    fluid.step(dt, { swirl: 0, fade: 0.5 })
    fluid.paint(this.move, { uStep: dt, uFresh: this.fresh })
    this.fresh = false
    const rounds = Math.max(1, Math.round(settings.speed * (0.4 + 0.6 * detail) * dt * 60 * (this.young > 0 ? 2 : 1)))
    this.young -= dt
    for (let i = 0; i < rounds; i++)
      fluid.paint(this.grow, { uKind: KINDS[settings.kind], uLine: line, uStrong: i ? 0 : Number(strong > 0.02), uRing: this.rings.shift() ?? [9, 9, 0, 0] })
  }

  draw(frame: Frame) {
    this.fluid.show(frame, this.look, {})
  }
}
