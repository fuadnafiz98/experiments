import type { Device, Program } from "../engine/gl"
import { HEAD, PALETTE, SCREEN } from "../engine/glsl"
import type { Block, Kernel } from "../engine/kernel"
import { cross, multiply, normalize, perspective, viewFrom, type Vec3 } from "../engine/math"
import { CARRY, CELLS, FLAT, Fluid, SHARP } from "./fluid"
import { ROCKS, rocks } from "./rocks"
import type { Frame, Scene } from "./scene"

/** Size of the living water in metres, and how far in front of the viewer it begins. */
const WIDE = 13
const START = 0.5
const EYE = 1.6
const LIGHTS = [-0.74, -0.68, -0.23, -0.2, 0.08, 0.56]

const PLACE = `
vec2 patch_(vec2 p) { return vec2(p.x / ${WIDE}.0 + 0.5, (-p.y - ${START}) / ${WIDE}.0); }
float inside(vec2 q) { vec2 e = min(q, 1.0 - q); return smoothstep(0.0, 0.06, min(e.x, e.y)); }`

const LAMP = `
uniform float uSpecies, uNatural;
vec3 lamp(float e) {
  vec3 a = uSpecies < 0.5 ? vec3(0.0, 0.1, 0.95) : uSpecies < 1.5 ? vec3(0.0, 0.5, 0.2) : vec3(0.32, 0.03, 0.95);
  vec3 b = uSpecies < 0.5 ? vec3(0.0, 0.62, 1.25) : uSpecies < 1.5 ? vec3(0.15, 1.15, 0.5) : vec3(0.9, 0.25, 1.3);
  if (uNatural < 0.5) { a = tint(0.55); b = tint(0.75) * 1.3; }
  vec3 c = mix(a, b, smoothstep(0.12, 0.85, e));
  return mix(c, vec3(0.75, 1.15, 1.25), smoothstep(0.8, 1.9, e)) * e;
}`

/** Red is the flash of the plankton, green its slow afterglow, and blue the single sparks. The flow carries them. */
const MOVE = `${HEAD}${CARRY}${SHARP}
in vec2 vUv;
out vec4 color;
uniform sampler2D uNoise, uWaves;
uniform vec4 uLine, uSwim;
uniform vec2 uStrong;
uniform float uFade, uClock;
float near(vec4 line) {
  vec2 a = vUv - line.xy, b = line.zw - line.xy;
  return length(a - b * clamp(dot(a, b) / max(dot(b, b), 0.0000001), 0.0, 1.0));
}
float hash(vec2 p) { vec3 q = fract(vec3(p.xyx) * 0.1031); q += dot(q, q.yzx + 33.33); return fract((q.x + q.y) * q.z); }
void main() {
  vec4 c = max(sharp(uImage, origin(vUv)), 0.0);
  float clump = texture(uNoise, vUv * 3.1).r * 0.55 + texture(uNoise, vUv.yx * 9.0 + 0.4).g * 0.45;
  float many = 0.12 + 1.5 * smoothstep(0.42, 0.72, clump);
  float a = near(uLine) / 0.017, b = near(uSwim) / 0.013;
  float stir = uStrong.x * exp(-a * a) + uStrong.y * exp(-b * b);
  vec2 v = flow(vUv);
  float shear = length(flow(vUv + vec2(0.006, 0.0)) - v) + length(flow(vUv + vec2(0.0, 0.006)) - v);
  stir += min(shear * 7.0, 0.35) + min(abs(texture(uWaves, vUv).g) * 10.0, 0.12);
  float add = stir * many * uStep;
  c.r = min(c.r * exp(-uStep * 1.9 / uFade) + add * 9.0, 1.7);
  c.g = min(c.g * exp(-uStep * 0.42 / uFade) + add * 1.5, 0.75);
  float pick = hash(floor(vUv * 1100.0) + floor(uClock * 30.0) * 17.0);
  c.b = c.b * exp(-uStep * 0.75 / uFade) + step(1.0 - 0.5 * add, pick) * 2.2;
  color = vec4(min(c.rgb, vec3(1.7, 0.75, 3.0)), 1.0);
}`

/** A tile of round stones: how they lean, their height and their tone. */
const STONES = `${HEAD}
in vec2 vUv;
out vec4 color;
vec3 hash(vec2 p) { vec3 q = fract(vec3(p.xyx) * vec3(0.1031, 0.103, 0.0973)); q += dot(q, q.yxz + 33.33); return fract((q.xxy + q.yzz) * q.zyx); }
vec2 stone(vec2 uv, float many, float seed) {
  vec2 p = uv * many, i = floor(p), f = p - i;
  float best = 0.0, tone = 0.0;
  for (int y = -1; y <= 1; y++) for (int x = -1; x <= 1; x++) {
    vec2 g = vec2(x, y);
    vec3 h = hash(mod(i + g, many) + seed);
    vec2 d = g + 0.2 + h.xy * 0.6 - f;
    float a = h.z * 6.28;
    d = vec2(cos(a) * d.x - sin(a) * d.y, sin(a) * d.x + cos(a) * d.y);
    d.x *= 1.0 + 0.7 * h.x;
    float r = 0.42 + 0.26 * h.y;
    float s = 1.0 - pow(length(d) / r, 2.6);
    if (s > best) { best = s; tone = h.x; }
  }
  return vec2(sqrt(best), tone);
}
vec2 bed(vec2 uv) {
  vec2 a = stone(uv, 26.0, 1.0), b = stone(uv + 0.37, 47.0, 80.0), c = stone(uv, 96.0, 190.0);
  a.x *= step(0.45, a.y);
  vec2 r = vec2(c.x * 0.22, c.y);
  if (b.x * 0.52 > r.x) r = vec2(b.x * 0.52, b.y);
  if (a.x > r.x) r = a;
  return r;
}
void main() {
  float e = 1.0 / 1024.0;
  vec2 h = bed(vUv);
  vec2 lean = vec2(bed(vUv + vec2(e, 0.0)).x - bed(vUv - vec2(e, 0.0)).x, bed(vUv + vec2(0.0, e)).x - bed(vUv - vec2(0.0, e)).x);
  color = vec4(lean * 2.2, h);
}`

const AIR = `
const float LIGHTS[${LIGHTS.length}] = float[${LIGHTS.length}](${LIGHTS.map((at) => at.toFixed(2)).join(", ")});
vec3 heaven(vec3 d) {
  float up = max(d.y, 0.0);
  float turn = atan(d.x, -d.z);
  float warm = exp(-(turn + 0.22) * (turn + 0.22) * 1.6);
  vec3 c = mix(vec3(0.007, 0.022, 0.062), vec3(0.002, 0.007, 0.026), smoothstep(0.0, 0.6, up));
  c += vec3(0.5, 0.17, 0.035) * (0.1 + 0.9 * warm) * exp(-up * 17.0) * 0.55;
  return c + vec3(0.06, 0.024, 0.02) * (0.15 + 0.85 * warm) * exp(-up * 6.0) * 0.6;
}`

const SHOW = `${HEAD}${PALETTE}${SHARP}${PLACE}${LAMP}${AIR}
in vec2 vUv;
out vec4 color;
uniform sampler2D uImage, uWaves, uStones, uNoise;
uniform vec3 uRight, uUp, uBack;
uniform vec2 uLens;
uniform float uTime, uSwell, uGlow, uRich;
float cloud(vec2 p) { return texture(uNoise, p).r * 0.5 + texture(uNoise, p * 2.1 + 0.3).g * 0.28 + texture(uNoise, p * 4.7 + 0.7).b * 0.22; }
vec3 sky(vec3 d) {
  vec3 c = heaven(d);
  float turn = atan(d.x, -d.z);
  vec2 q = vec2(turn, 0.0) * 0.35 + d.xy / (d.y + 0.35) * vec2(0.06, 0.1);
  float veil = smoothstep(0.44, 0.72, cloud(q + uTime * 0.0004));
  c = mix(c, c * 0.62 + vec3(0.022, 0.026, 0.044) * (0.4 + exp(-d.y * 4.0)), veil * smoothstep(0.02, 0.22, d.y) * 0.75);
  vec2 s = vec2(turn, d.y) * 210.0, i = floor(s);
  vec3 h = fract(sin(vec3(dot(i, vec2(127.1, 311.7)), dot(i, vec2(269.5, 183.3)), dot(i, vec2(419.2, 371.9)))) * 43758.5453);
  float star = step(0.986, h.x) * smoothstep(0.34, 0.0, length(fract(s) - 0.25 - h.yz * 0.5)) * (0.25 + h.y * h.y * 1.8);
  c += vec3(0.8, 0.9, 1.0) * star * (1.0 - veil * 0.9) * smoothstep(0.05, 0.3, d.y);
  float hill = 0.012 + 0.02 * texture(uNoise, vec2(turn * 0.21 + 0.13, 0.5)).r + 0.016 * smoothstep(0.35, 0.8, texture(uNoise, vec2(turn * 0.42 + 0.6, 0.2)).g) + 0.003 * texture(uNoise, vec2(turn * 5.0, 0.7)).b;
  float edge = fwidth(d.y);
  c = mix(vec3(0.007, 0.007, 0.013) + heaven(vec3(d.x, 0.0, d.z)) * 0.1, c, smoothstep(hill - edge, hill + edge, d.y));
  for (int k = 0; k < ${LIGHTS.length}; k++) {
    vec2 g = vec2(turn - LIGHTS[k], d.y - 0.0045);
    float r = dot(g, g);
    c += vec3(1.0, 0.8, 0.5) * (6.0 * exp(-r * 400000.0) + 0.10 * exp(-r * 9000.0) + 0.02 * exp(-r * 600.0));
  }
  return c;
}
vec2 swell(vec2 p, float far) {
  vec2 s = vec2(0.0);
  float t = uTime;
  s += vec2(0.35, 0.94) * 0.03 * cos(dot(p, vec2(0.35, 0.94)) * 2.6 + t * 1.5);
  s += vec2(-0.5, 0.87) * 0.026 * cos(dot(p, vec2(-0.5, 0.87)) * 4.7 + t * 2.3 + 1.0);
  float near = 1.0 / (1.0 + far * 0.02);
  s += (texture(uNoise, p * vec2(0.09, 0.17) + t * vec2(0.006, 0.011)).rg - 0.5) * 0.22 * near;
  s += (texture(uNoise, p.yx * vec2(0.31, 0.2) - t * vec2(0.013, 0.009)).gb - 0.5) * 0.12 * near;
  s += (texture(uNoise, p * vec2(0.55, 0.9) + t * vec2(-0.02, 0.03)).br - 0.5) * 0.06 * smoothstep(14.0, 3.0, far);
  return s * uSwell;
}
void main() {
  vec2 s = vUv * 2.0 - 1.0;
  vec3 d = normalize(uRight * (s.x * uLens.x) + uUp * (s.y * uLens.y) - uBack);
  if (d.y > -0.0015) { color = vec4(sky(vec3(d.x, max(d.y, 0.0), d.z)), 1.0); return; }
  float t = -${EYE.toFixed(2)} / d.y;
  vec2 p = d.xz * t;
  vec2 q = patch_(p);
  float live = inside(q);
  vec2 lean = swell(p, t);
  float e = 1.0 / ${CELLS}.0;
  if (live > 0.0) {
    float run = 2.0 * e * ${WIDE}.0;
    vec2 g = vec2(texture(uWaves, q + vec2(e, 0.0)).r - texture(uWaves, q - vec2(e, 0.0)).r, -(texture(uWaves, q + vec2(0.0, e)).r - texture(uWaves, q - vec2(0.0, e)).r)) / run;
    lean += clamp(g * live, -0.9, 0.9);
  }
  vec3 n = normalize(vec3(-lean.x, 1.0, -lean.y));
  float facing = max(dot(n, -d), 0.02);
  float mirror = 0.02 + 0.98 * pow(1.0 - facing, 5.0);
  mirror = min(mirror, 0.72);
  vec3 r = reflect(d, n);
  r.y = abs(r.y);
  vec3 above = heaven(normalize(r + vec3(0.0, 0.03, 0.0)));
  float turn = atan(r.x, -r.z), lamps = 0.0;
  for (int k = 0; k < ${LIGHTS.length}; k++) {
    float g = (turn - LIGHTS[k]) / 0.0065;
    lamps += exp(-g * g) * exp(-r.y * r.y * 34.0);
  }
  vec3 under = vec3(0.0015, 0.005, 0.012);
  vec3 bent = refract(d, n, 0.75);
  float deep = 0.24 + 0.035 * max(-p.y - 1.5, 0.0);
  float path = deep / max(-bent.y, 0.2);
  vec2 bed = p + bent.xz * path;
  vec2 w = patch_(bed);
  float clear = exp(-path * 1.25) * smoothstep(13.0, 5.0, t);
  vec3 c = under;
  if (clear > 0.003) {
    vec4 stone = texture(uStones, bed / 2.8);
    vec3 m = normalize(vec3(-stone.x, 0.45, stone.y));
    float open = 0.25 + 0.75 * smoothstep(0.05, 0.5, stone.z);
    vec3 paint = mix(vec3(0.16, 0.14, 0.12), vec3(0.42, 0.4, 0.38), stone.w * stone.w) * open;
    float light = 0.0, warm = 0.0;
    float taps = uRich > 0.5 ? 12.0 : 6.0;
    for (float i = 0.0; i < taps; i++) {
      float far = sqrt((i + 0.5) / taps) * 0.62;
      float a = i * 2.39996;
      vec2 o = vec2(cos(a), sin(a)) * far;
      vec3 glow = texture(uImage, w + o / ${WIDE}.0).rgb;
      vec3 l = normalize(vec3(o.x, deep * 0.9, -o.y));
      light += (glow.r + glow.g * 0.5) * max(dot(m, l), 0.0) / (0.35 + far * far * 6.0);
    }
    light = light / taps * 4.6 * inside(w) * uGlow;
    float caustic = 1.0 + 1.6 * clamp(-(lean.x + lean.y) * 1.2, -0.4, 0.6);
    c += (lamp(min(light, 1.0) * 0.72 + 0.0001) * paint * 4.2 * caustic * smoothstep(0.0, 0.02, light) + paint * vec3(0.012, 0.018, 0.026)) * clear;
  }
  if (live > 0.0) {
    vec2 inner = mix(q, w, 0.35);
    vec3 glow = sharp(uImage, inner).rgb;
    float clump = texture(uNoise, inner * 11.0 + uTime * 0.004).r * 0.55 + texture(uNoise, inner.yx * 27.0).g * 0.45;
    float strands = smoothstep(0.32, 0.72, clump);
    float level = (glow.r * (0.06 + 0.95 * strands * strands) + glow.g * 0.7 * strands * strands) * live * uGlow;
    c = c * (1.0 - 0.45 * min(level, 1.0)) + lamp(level) * (0.55 + 0.35 * level);
    c += lamp(1.0) * max(glow.b, 0.0) * live * uGlow * 0.85;
  }
  c = mix(c, above, mirror);
  float mist = smoothstep(18.0, 120.0, t);
  c = mix(c, heaven(vec3(d.x, 0.0, d.z)) * 0.55, mist * 0.75);
  color = vec4(c + vec3(1.0, 0.72, 0.36) * 2.6 * lamps * smoothstep(4.0, 12.0, t), 1.0);
}`

const ROCK_VERTEX = `${HEAD}
layout(location = 0) in vec3 aPlace;
layout(location = 1) in vec3 aNormal;
uniform mat4 uMatrix;
uniform float uFlip, uTime;
out vec3 vWorld, vNormal;
void main() {
  vWorld = aPlace;
  vNormal = aNormal;
  vec3 p = aPlace;
  if (uFlip > 0.5) {
    p.y = -p.y * 0.82;
    p.x += 0.022 * sin(p.y * 34.0 + uTime * 2.4 + p.z) * min(1.0, abs(p.y) * 6.0);
  }
  gl_Position = uMatrix * vec4(p, 1.0);
}`

const ROCK = `${HEAD}${PALETTE}${PLACE}${LAMP}${AIR}
in vec3 vWorld, vNormal;
out vec4 color;
uniform sampler2D uImage, uNoise, uWaves;
uniform float uFlip, uGlow, uTime;
void main() {
  vec2 q = patch_(vWorld.xz);
  float y = vWorld.y - texture(uWaves, q).r - 0.012 * sin(vWorld.x * 9.0 + uTime * 1.4) - 0.008 * sin(vWorld.z * 14.0 - uTime * 1.9);
  if (uFlip > 0.5 && y < 0.0) discard;
  vec3 n = normalize(vNormal);
  vec3 side = abs(n);
  vec2 s = side.y > side.x && side.y > side.z ? vWorld.xz : side.x > side.z ? vWorld.zy : vWorld.xy;
  vec3 grit = texture(uNoise, s * 1.9).rgb * 0.6 + texture(uNoise, s * 6.1).gbr * 0.4 - 0.5;
  n = normalize(n + grit * 1.25);
  vec3 v = normalize(vec3(0.0, ${EYE.toFixed(2)}, 0.0) - vWorld);
  float tone = 0.55 + 0.9 * (grit.r + 0.5);
  vec3 base = mix(vec3(0.05, 0.036, 0.031), vec3(0.1, 0.082, 0.075), grit.g + 0.5) * tone;
  float wet = smoothstep(0.16, 0.02, y);
  base *= 1.0 - 0.6 * wet;
  vec3 c = base * (heaven(normalize(vec3(n.x, max(n.y, 0.0) + 0.1, n.z))) * (0.55 + 0.45 * n.y) * 2.6 + vec3(0.02, 0.025, 0.04));
  float rim = pow(1.0 - max(dot(n, v), 0.0), 4.0);
  c += heaven(reflect(-v, n)) * rim * (0.06 + 0.3 * wet);
  float glow = 0.0;
  for (int i = 0; i < 5; i++) {
    float far = 0.08 + 0.14 * float(i);
    vec2 o = normalize(vNormal.xz + 0.0001) * far;
    vec3 g = texture(uImage, patch_(vWorld.xz + o)).rgb;
    float up = max(y, 0.0);
    glow += (g.r + 0.4 * g.g) * max(dot(n, normalize(vec3(o.x, -up - 0.02, o.y))) * 0.7 + 0.3, 0.0) * far / (far * far + up * up * 2.5 + 0.03);
  }
  glow = glow * 0.13 * uGlow * step(0.0, q.y);
  c += lamp(min(glow, 1.0) * 0.8 + 0.0001) * smoothstep(0.0, 0.02, glow) * (base * 9.0 + 0.06 * wet);
  float show = uFlip > 0.5 ? 0.62 * smoothstep(1.1, 0.0, y) : y > 0.0 ? 1.0 : exp(y * 11.0) * 0.9;
  color = vec4(c * (uFlip > 0.5 ? 0.7 : 1.0) * show, show);
}`

/** A bay at night. Whatever moves the water makes the plankton in it flash. */
export class Bay implements Scene {
  orbit = FLAT
  bloom = 0.42
  settle = 260
  grab = true
  forgets = true
  programs: Program[]
  private move: Program
  private look: Program
  private stone: Program
  private rock: Program
  private fluid!: Fluid
  private high: Block | null = null
  private rise!: Block
  private solid!: Block
  private packed!: Block
  private waves: WebGLTexture | null = null
  private tile: WebGLTexture | null = null
  private mesh!: { stream: ReturnType<Device["stream"]>; count: number }
  private yaw = 0
  private pitch = 0
  private last: number[] | null = null
  private swim: number[] | null = null
  private idle = 0
  private drop = 1.5

  constructor(private device: Device, private kernel: Kernel) {
    this.move = device.program(SCREEN, MOVE)
    this.look = device.program(SCREEN, SHOW)
    this.stone = device.program(SCREEN, STONES)
    this.rock = device.program(ROCK_VERTEX, ROCK)
    this.programs = [this.move, this.look, this.stone, this.rock]
  }

  private build() {
    const { device, kernel } = this
    const { gl } = device
    this.high = kernel.reserve(CELLS * CELLS)
    this.rise = kernel.reserve(CELLS * CELLS)
    this.solid = kernel.reserve(CELLS * CELLS)
    this.packed = kernel.reserve(CELLS * CELLS)
    this.waves = device.texture(CELLS, CELLS, gl.RG16F, gl.LINEAR)
    const solid = kernel.floats(this.solid)
    for (let j = 0; j < CELLS; j++)
      for (let i = 0; i < CELLS; i++) {
        const [x, z] = [((i + 0.5) / CELLS - 0.5) * WIDE, -((j + 0.5) / CELLS) * WIDE - START]
        for (const rock of ROCKS) {
          const [a, b] = [x - rock.x, z - rock.z]
          const [c, s] = [Math.cos(rock.turn), Math.sin(rock.turn)]
          const far = Math.hypot((a * c + b * s) / rock.size[0], (-a * s + b * c) / rock.size[2])
          solid[j * CELLS + i] = Math.max(solid[j * CELLS + i], Math.min(1, Math.max(0, (0.95 - far) * 5)))
        }
      }
    const size = 1024
    const tile = device.texture(size, size, gl.RGBA16F, gl.LINEAR, gl.REPEAT)
    const frame = gl.createFramebuffer()
    gl.bindFramebuffer(gl.FRAMEBUFFER, frame)
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, tile, 0)
    gl.viewport(0, 0, size, size)
    gl.disable(gl.BLEND)
    gl.disable(gl.DEPTH_TEST)
    this.stone.use()
    device.fill()
    gl.deleteFramebuffer(frame)
    this.tile = tile
    const { corners, order } = rocks()
    const stream = device.stream([3, 3])
    stream.write(corners, true)
    stream.index(order)
    this.mesh = { stream, count: order.length }
  }

  enter(frame: Frame) {
    this.fluid = Fluid.open(this.device, this.kernel, frame.detail > 0.8)
    if (!this.high) this.build()
    this.kernel.floats(this.high!).fill(0)
    this.kernel.floats(this.rise).fill(0)
    this.last = null
    this.swim = null
    this.idle = 9
  }

  private view({ camera: { aspect } }: Frame) {
    const pitch = (aspect < 0.8 ? 0.34 : 0.27) + this.pitch
    const [c, s] = [Math.cos(pitch), Math.sin(pitch)]
    const back: Vec3 = [Math.sin(this.yaw) * c, s, Math.cos(this.yaw) * c]
    const right = normalize(cross([0, 1, 0], back))
    const tall = aspect < 0.8 ? 0.68 : 0.5
    return { back, right, up: cross(back, right), lens: [tall * aspect, tall] }
  }

  /** The place in the water under the pointer, from 0 to 1, or nothing when it is in the sky. */
  private under(frame: Frame) {
    const { back, right, up, lens } = this.view(frame)
    const [x, y] = [frame.pointer.x * lens[0], frame.pointer.y * lens[1]]
    const ray = [0, 1, 2].map((k) => right[k] * x + up[k] * y - back[k])
    if (ray[1] > -0.03) return null
    const t = -EYE / ray[1]
    const at = [(ray[0] * t) / WIDE + 0.5, (-ray[2] * t - START) / WIDE]
    return at.every((value) => value > 0.01 && value < 0.99) ? at : null
  }

  private dip(at: number[], radius: number, depth: number) {
    this.kernel.call("bay_dip", this.high!, at[0] * CELLS, at[1] * CELLS, radius, depth)
  }

  click(frame: Frame) {
    const at = this.under(frame)
    if (!at) return
    this.dip(at, 3.4, 0.17)
    for (let i = 0; i < 6; i++) {
      const turn = (i / 6) * Math.PI * 2
      this.fluid.push(at[0] + Math.cos(turn) * 0.015, at[1] + Math.sin(turn) * 0.015, Math.cos(turn) * 34, Math.sin(turn) * 34, 3)
    }
    frame.sounds.crack(620, 0.22, 0.22, "tick")
  }

  /** Moves something through the water from the place where it was. */
  private stroke(from: number[], to: number[], dt: number, size: number) {
    const speed = [0, 1].map((k) => ((to[k] - from[k]) * CELLS) / dt)
    const fast = Math.hypot(...speed)
    const calm = Math.min(1, 70 / Math.max(fast, 0.001))
    if (fast > 1.5) {
      this.fluid.push(to[0], to[1], speed[0] * calm * 0.75, speed[1] * calm * 0.75, 4 * size)
      this.dip(to, 2.2 * size, Math.min(0.02, fast * 0.0007) * size)
    }
    return { line: [...from, ...to], strong: Math.min(1, fast / 24) }
  }

  update(frame: Frame) {
    const { settings, time, pointer, noise } = frame
    const { fluid, kernel } = this
    const { gl } = this.device
    const dt = Math.min(frame.dt, 0.034)
    const ease = 1 - Math.exp(-dt * 0.9)
    const follow = settings.follow ? 1 : 0
    this.yaw += ((pointer.active ? -pointer.x * (frame.camera.aspect < 0.8 ? 0.5 : 0.3) * follow : 0) - this.yaw) * ease
    this.pitch += ((pointer.active ? -pointer.y * 0.1 * follow : 0) - this.pitch) * ease
    if (dt <= 0) return
    const at = pointer.active ? this.under(frame) : null
    let hand = { line: [9, 9, 9, 9], strong: 0 }
    if (at) {
      const from = this.last ?? at
      hand = this.stroke(from, at, dt, 1)
      if (hand.strong > 0.05) this.idle = 0
    }
    this.last = at
    this.idle += dt
    let fish = { line: [9, 9, 9, 9], strong: 0 }
    if (settings.swim && this.idle > 4) {
      const t = time * 0.42
      const to = [0.5 + 0.135 * Math.sin(t) + 0.04 * Math.sin(t * 2.7), 0.27 + 0.105 * Math.cos(t * 1.31) + 0.03 * Math.sin(t * 2.1)]
      if (this.swim) fish = this.stroke(this.swim, to, dt, 0.8)
      this.swim = to
    } else this.swim = null
    this.drop -= dt
    if (settings.swim && this.drop < 0) {
      this.drop = 0.8 + Math.random() * 2.2
      const place = [0.22 + Math.random() * 0.56, 0.08 + Math.random() * 0.6]
      this.dip(place, 1.8, 0.03)
      fluid.push(place[0], place[1], (Math.random() - 0.5) * 50, (Math.random() - 0.5) * 50, 2.4)
    }
    fluid.block(this.solid)
    fluid.step(dt, { swirl: 26, fade: 0.9 })
    const speed = (1.05 * dt * CELLS) / WIDE / 2
    for (let i = 0; i < 2; i++) kernel.call("bay_wave", this.high!, this.rise, this.solid, speed * speed, Math.exp(-dt * 0.42))
    kernel.call("ink_image", this.high!, this.rise, this.packed)
    this.device.upload(this.waves!, CELLS, CELLS, gl.RG, gl.HALF_FLOAT, kernel.halves(this.packed))
    fluid.paint(this.move, {
      uStep: dt, uLine: hand.line, uSwim: fish.line, uStrong: [hand.strong, fish.strong], uFade: settings.fade / 4, uClock: time,
    }, { uNoise: noise, uWaves: this.waves! })
  }

  draw(frame: Frame) {
    const { gl } = this.device
    const { settings, camera, time } = frame
    const { back, right, up, lens } = this.view(frame)
    const values = {
      uTint: frame.tint, uNatural: frame.natural, uSpecies: settings.species, uGlow: settings.glow / 60, uTime: time, uSwell: 0.25 + settings.waves * 0.015,
      uRich: frame.detail > 0.5, uRight: right, uUp: up, uBack: back, uLens: lens,
    }
    this.fluid.show(frame, this.look, values, { uWaves: this.waves!, uStones: this.tile!, uNoise: frame.noise })
    const matrix = multiply(perspective(lens[1], camera.aspect, 0.1, 60), viewFrom(right, up, back, [0, EYE, 0]))
    gl.enable(gl.BLEND)
    gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA)
    gl.enable(gl.DEPTH_TEST)
    gl.depthMask(true)
    const image = this.fluid.image
    for (const flip of [1, 0]) {
      gl.clear(gl.DEPTH_BUFFER_BIT)
      this.rock.use({ ...values, uMatrix: matrix, uFlip: flip }).texture("uImage", 0, image).texture("uNoise", 1, frame.noise).texture("uWaves", 2, this.waves!)
      this.mesh.stream.bind()
      gl.drawElements(gl.TRIANGLES, this.mesh.count, gl.UNSIGNED_INT, 0)
    }
    this.device.bare()
    gl.disable(gl.DEPTH_TEST)
    gl.disable(gl.BLEND)
  }
}
