import type { Device, Program } from "../engine/gl"
import { HEAD, PALETTE, SCREEN } from "../engine/glsl"
import type { Kernel } from "../engine/kernel"
import { CARRY, CELLS, FLAT, Fluid, SHARP } from "./fluid"
import type { Frame, Scene } from "./scene"

/** The colours that the salts of these metals give to a flame. */
const SALTS = [
  { name: "Li", color: [1, 0.035, 0.1] },
  { name: "Na", color: [1, 0.42, 0.015] },
  { name: "K", color: [0.6, 0.26, 1] },
  { name: "Cu", color: [0.03, 1, 0.42] },
  { name: "Sr", color: [1, 0.12, 0.015] },
  { name: "Ba", color: [0.5, 1, 0.12] },
]
const COUNT = SALTS.length
const FOOT = -0.5

const BURNERS = `
uniform vec4 uFrame;
uniform float uSalt;
const vec3 SALTS[${COUNT}] = vec3[](${SALTS.map(({ color }) => `vec3(${color.map((value) => value.toFixed(3))})`)});
float gap() { return uFrame.x * 0.94 / ${COUNT}.0; }
float foot() { return uFrame.w + ${FOOT / 2} * uFrame.y; }
int nearest(float x) { return clamp(int(floor((x - uFrame.z) / gap() + ${COUNT / 2}.0)), 0, ${COUNT - 1}); }
float middle(int i) { return uFrame.z + (float(i) - ${(COUNT - 1) / 2}) * gap(); }
vec3 salt(int i) { return SALTS[uSalt < 0.0 ? i : int(uSalt)]; }`

const MOVE = `${HEAD}${CARRY}${SHARP}${BURNERS}
in vec2 vUv;
out vec4 color;
uniform vec4 uBall;
uniform float uCool, uTime;
void main() {
  vec4 c = sharp(uImage, origin(vUv));
  float left = max(c.a * (1.0 - uCool * 0.45) - uCool * 0.55, 0.0);
  c *= c.a > 0.0001 ? left / c.a : 0.0;
  int i = nearest(vUv.x);
  float wide = min(gap() * 0.25, 0.026);
  vec2 q = (vUv - vec2(middle(i), foot() + wide * 0.4)) / vec2(wide, wide * 0.9);
  float fuel = smoothstep(1.5, 0.5, length(q));
  if (fuel > c.a) c = vec4(salt(i) * fuel, fuel);
  float ball = smoothstep(1.0, 0.4, distance(vUv, uBall.xy) / 0.035) * uBall.z;
  if (ball > c.a) c = vec4(SALTS[int(uBall.w)] * ball, ball);
  color = c;
}`

const SHOW = `${HEAD}${PALETTE}${SHARP}${BURNERS}
in vec2 vUv;
out vec4 color;
uniform sampler2D uImage;
uniform float uNatural;
void main() {
  vec2 p = (vUv - 0.5) * uFrame.xy + uFrame.zw;
  vec4 fire = crisp(uImage, p);
  float hot = fire.a;
  int i = nearest(p.x);
  float wide = min(gap() * 0.25, 0.026);
  vec2 q = vec2(p.x - middle(i), p.y - foot()) / wide;
  vec3 c = vec3(0.0025, 0.003, 0.0045) * (1.0 + 2.0 * exp(-dot(vUv - 0.5, vUv - 0.5) * 6.0));
  float across = abs(q.x);
  float tube = q.y < -0.6 ? 0.78 : 1.0;
  if (q.y < 0.25 && across < tube) {
    float x = q.x / tube;
    float round = sqrt(1.0 - x * x);
    float shine = exp(-pow((x + 0.45) * 5.0, 2.0)) * 0.34 + exp(-pow((x - 0.7) * 7.0, 2.0)) * 0.12;
    c = vec3(0.022, 0.024, 0.028) * round + shine * vec3(0.8, 0.85, 1.0);
    c += salt(i) * 0.35 * exp(q.y * 0.55) * round;
    c *= 0.55 + 0.45 * smoothstep(0.0, 0.12, abs(q.y + 0.6));
  }
  vec3 look = hot > 0.0001 ? fire.rgb / hot : vec3(0.0);
  if (uNatural < 0.5) look = tint(float(i) / ${COUNT}.0 + hot * 0.25);
  float body = smoothstep(0.02, 0.5, hot);
  float base = exp(-max(q.y, 0.0) * 0.5) * smoothstep(1.6, 0.0, across);
  vec3 light = look * body * (0.4 + 1.5 * hot * hot);
  light += mix(look, vec3(1.0), 0.45) * pow(hot, 6.0) * 0.5;
  light = mix(light, vec3(0.05, 0.22, 1.0) * body * 0.9, base * 0.85);
  color = vec4(c + light, 1.0);
}`

/** Rows of flames above burners. The hot gas lifts itself; the picture carries the glowing metal along. */
export class Flames implements Scene {
  orbit = FLAT
  bloom = 0.4
  settle = 150
  grab = true
  forgets = true
  programs: Program[]
  private move: Program
  private look: Program
  private fluid!: Fluid
  private ball = [0.5, 0.5, 0, 0]

  constructor(private device: Device, private kernel: Kernel) {
    this.move = device.program(SCREEN, MOVE)
    this.look = device.program(SCREEN, SHOW)
    this.programs = [this.move, this.look]
  }

  enter(frame: Frame) {
    this.fluid = Fluid.open(this.device, this.kernel, frame.detail > 0.8)
  }

  click(frame: Frame) {
    const salt = frame.settings.salt ? frame.settings.salt - 1 : (this.ball[3] + 1) % COUNT
    this.ball = [...this.fluid.at(frame), 1, salt]
  }

  private values(frame: Frame) {
    return { uFrame: this.fluid.window(frame), uSalt: frame.settings.salt - 1 }
  }

  update(frame: Frame) {
    const { settings, dt, time } = frame
    if (dt <= 0) return
    const { fluid } = this
    const [wide, high, u, v] = fluid.window(frame)
    const gap = (wide * 0.94) / COUNT
    const size = Math.min(gap * 0.25, 0.026) * CELLS
    const gas = settings.gas / 100
    fluid.drag(frame, 300)
    for (let i = 0; i < COUNT; i++) {
      const sway = Math.sin(time * (7.3 + i * 0.9) + i * 2.4) + Math.sin(time * (3.1 + i * 0.4) + i)
      fluid.pour(u + (i - (COUNT - 1) / 2) * gap + (sway * size * 0.12) / CELLS, v + (FOOT / 2) * high + size / CELLS, size * 1.1, dt * (wide < 0.7 ? 24 : 15))
    }
    const burst = this.ball[2]
    if (burst > 0.9) fluid.pour(this.ball[0], this.ball[1], 7, 2.6)
    fluid.focus(frame)
    fluid.step(dt, {
      swirl: 8 + settings.swirl * 0.7, fade: 1.6, burst: [this.ball[0], this.ball[1], burst > 0.02 ? burst * 22 : 0],
      warm: { fade: 2.6, grade: 0, lift: 90 + 170 * gas },
    })
    fluid.paint(this.move, { ...this.values(frame), uStep: dt, uTime: time, uCool: dt * (2.5 - 1.8 * gas) * (wide < 0.7 ? 0.5 : 1), uBall: [this.ball[0], this.ball[1], burst > 0.5 ? 1 : 0, this.ball[3]] })
    this.ball[2] = burst > 0.02 ? burst * Math.exp(-dt * 10) : 0
  }

  draw(frame: Frame) {
    this.fluid.show(frame, this.look, { ...this.values(frame), uNatural: frame.natural })
    const one = frame.settings.salt
    for (let i = 0; i < COUNT; i++) if (!one) frame.note(SALTS[i].name, ((i - (COUNT - 1) / 2) * 2 * 0.94) / COUNT, FOOT - 0.075)
  }
}
