import type { Device, Program } from "../engine/gl"
import { HEAD, PALETTE, RANDOM } from "../engine/glsl"
import type { Kernel } from "../engine/kernel"
import { LIGHT, type Look } from "../engine/light"
import { clamp, mix, multiply, type Vec3 } from "../engine/math"
import { Aero, chord, FLAPPED, front, HINGE, mainOutline, flapOutline, lowered, PANELS, PIVOT, PLACES, Search, SPAN, type Design, type Result } from "./aero.ts"
import { TOOL_SHADOW } from "./lab"
import { PAIR } from "./parts"
import type { Frame, Scene } from "./scene"
import { Shop } from "./shop"
import { cover, flapModel, frame as ribs, hinges, POST, post, rods } from "./wingparts"

const STEPS = 130
const STEP = 0.042
/** Corners of the drawn line for each step. */
const FINE = 5
const LINES = 28
const TIP_LINES = 6
const PUFF = 6
const ALL = LINES + TIP_LINES + PUFF
const MIDDLE = 0.95
const RAD = Math.PI / 180
const BAD: Design = { angle: 14, flap: 40, twist: 2, mach: 0.72 }
/** Distance of the camera and the place it looks at. */
const FAR = 39
const HOME: Vec3 = [-2.1, 7.6, 0]
const KEYS = ["angle", "flap", "twist", "mach"] as const

/** Bends a place along the span as the lift does with a beam that is held at the wall. */
const FLEX = `
/** The whole tunnel leans, so that the wind runs down across the picture. */
vec3 tilt(vec3 p) { return vec3(p.x * 0.9982 + p.y * 0.06, p.y * 0.9982 - p.x * 0.06, p.z); }
uniform float uFlex;
float flex(float y) { float s = clamp(y / ${SPAN.toFixed(1)}, 0.0, 1.0); return uFlex * s * s * (3.0 - s) * 0.5; }`

const VERTEX = `${HEAD}${FLEX}
layout(location = 0) in vec3 aPlace;
layout(location = 1) in vec3 aNormal;
layout(location = 2) in vec3 aLook;
uniform mat4 uMatrix;
uniform vec2 uLean, uDown;
uniform float uTwist, uFlap;
uniform sampler2D uPress;
out vec3 vNormal, vWorld, vPart;
out vec2 vSpot;
out float vPress;
flat out float vFinish;
float front(float s) { float e = max(0.0, (s - 0.62) / 0.38); return 0.84 * s + 0.24 * e * e; }
float chord(float s) { float e = max(0.0, (s - 0.62) / 0.38); return 1.0 - 0.7 * s - 0.1 * e * e; }
vec3 place(vec3 q) {
  float s = clamp(q.y / ${SPAN.toFixed(1)}, 0.0, 1.0);
  float c = cos(uTwist * s), w = sin(uTwist * s), size = chord(s);
  float x = q.x - 0.3;
  vec3 p = vec3(front(s) + (0.3 + x * c + q.z * w) * size, q.y, (q.z * c - x * w) * size);
  x = p.x - ${PIVOT.toFixed(2)};
  return vec3(${PIVOT.toFixed(2)} + x * uLean.x + p.z * uLean.y, p.y, p.z * uLean.x - x * uLean.y + flex(q.y));
}
void main() {
  vec3 q = aPlace * 0.1, n = aNormal;
  if (uFlap > 0.5) {
    q.xz = vec2(${HINGE[0].toFixed(3)} + q.x * uDown.x + q.z * uDown.y, ${HINGE[1].toFixed(3)} - q.x * uDown.y + q.z * uDown.x);
    n.xz = vec2(n.x * uDown.x + n.z * uDown.y, n.z * uDown.x - n.x * uDown.y);
  }
  vec3 p = place(q), along = (place(q + vec3(0.0, 0.004, 0.0)) - place(q - vec3(0.0, 0.004, 0.0))) / 0.008;
  float s = clamp(q.y / ${SPAN.toFixed(1)}, 0.0, 1.0), turn = uTwist * s;
  float c = uLean.x * cos(turn) - uLean.y * sin(turn), w = uLean.y * cos(turn) + uLean.x * sin(turn);
  vNormal = vec3(n.x * c + n.z * w, n.y, n.z * c - n.x * w);
  vNormal.y -= along.x * vNormal.x + along.z * vNormal.z;
  vWorld = tilt((p - vec3(${MIDDLE.toFixed(2)}, 0.0, 0.0)) * 10.0);
  vNormal = tilt(vNormal);
  vPart = aPlace;
  vSpot = aLook.yz;
  vFinish = aLook.x;
  vPress = 0.0;
  if (aLook.x > 7.5 && aLook.x < 8.5) {
    float at = clamp(asin(s) * ${((PLACES * 2) / Math.PI).toFixed(4)} - 0.5, 0.0, ${PLACES - 1}.0);
    int row = min(int(at), ${PLACES - 2}), first = uFlap > 0.5 ? 64 : 0, last = uFlap > 0.5 ? ${PANELS - 1} : 63, b = int(aLook.y + 0.5);
    ivec2 pair = clamp(ivec2(b - 1, b), first, last);
    vec2 one = vec2(texelFetch(uPress, ivec2(pair.x, row), 0).r, texelFetch(uPress, ivec2(pair.y, row), 0).r);
    vec2 two = vec2(texelFetch(uPress, ivec2(pair.x, row + 1), 0).r, texelFetch(uPress, ivec2(pair.y, row + 1), 0).r);
    vPress = dot(mix(one, two, at - float(row)), vec2(0.5));
  }
  gl_Position = uMatrix * vec4(vWorld, 1.0);
}`

const FRAGMENT = `${HEAD}${PALETTE}${LIGHT}
in vec3 vNormal, vWorld, vPart;
in vec2 vSpot;
in float vPress;
flat in float vFinish;
out vec4 color;
uniform vec3 uEye, uAir;
uniform float uShow, uGlowing;
vec3 pressed(float p) {
  float t = clamp((1.0 - p) / 3.6, 0.0, 1.0);
  vec3 c = mix(vec3(0.02, 0.05, 0.3), vec3(0.0, 0.45, 0.6), smoothstep(0.0, 0.3, t));
  c = mix(c, vec3(0.75, 0.8, 0.25), smoothstep(0.25, 0.55, t));
  return mix(c, vec3(1.0, 0.22, 0.03), smoothstep(0.5, 0.95, t));
}
void main() {
  vec3 v = normalize(uEye - vWorld);
  vec3 n = normalize(vNormal);
  if (dot(n, v) < 0.0) n = -n;
  float lamp = pow(max(dot(n, normalize(v + vec3(-0.25, 0.2, 0.35))), 0.0), 2.0);
  vec3 c;
  if (vFinish > 7.5 && vFinish < 8.5) {
    vec2 q = vPart.xy * 6.5;
    vec2 cell = floor(q), f = fract(q) - 0.5;
    bool over = mod(cell.x + cell.y, 4.0) < 1.5;
    vec3 way = over ? normalize(cross(n, vec3(0.0, 1.0, 0.02))) : normalize(cross(n, cross(vec3(0.0, 1.0, 0.02), n)));
    float clear = smoothstep(0.9, 0.3, max(fwidth(q.x), fwidth(q.y)));
    float across = over ? f.y : f.x;
    vec3 h = normalize(v + uSun);
    float sheen = pow(max(1.0 - pow(dot(way, h), 2.0), 0.0), 9.0);
    float thread = mix(0.62, 1.0 - 2.0 * across * across, clear) * mix(0.75, over ? 1.0 : 0.45, clear);
    float nl = max(dot(n, uSun), 0.0), lit = nl > 0.0 ? sunlight(vWorld, n) : 0.0;
    float nv = clamp(dot(n, v), 0.02, 1.0);
    vec3 base = vec3(0.012, 0.0135, 0.0165) * (0.6 + 0.8 * thread) + vec3(0.055, 0.06, 0.07) * thread * sheen * (0.25 + 0.75 * lit);
    vec3 coat = stage(normalize(reflect(-v, n) + vWorld / uReach * 0.42), 0.05);
    float mirror = 0.022 + 0.6 * pow(1.0 - nv, 5.0);
    if (uShow > 0.5) {
      vec3 paint = pressed(vPress);
      float bands = (1.0 - vPress) * 4.0, thin = fwidth(bands);
      float line = 1.0 - smoothstep(0.0, 1.5, abs(fract(bands - 0.5) - 0.5) / max(thin, 0.0001)) * 1.0;
      c = paint * (0.22 + 0.62 * nl * lit) * (1.0 - 0.35 * line * smoothstep(0.7, 0.2, thin)) + coat * mirror * 0.7;
    } else {
      c = base * (0.45 + 1.5 * nl * lit + 0.55 * lamp) + coat * mirror * mix(0.5, 1.0, max(lit, 1.0 - nl));
      c += uAir * uGlowing * smoothstep(-0.2, 2.0, -vPress) * (0.3 + 0.7 * thread) * (0.12 + 0.88 * pow(0.5 + 0.5 * sin(vPart.y * 1.9 + vPart.x * 1.3), 2.0)) * 0.1;
    }
  } else {
    vec3 base = vec3(0.68, 0.7, 0.73), streak = vec3(0.0);
    float rough = 0.13;
    if (vFinish < 0.5) { base = vec3(0.17, 0.18, 0.2); rough = 0.3; }
    else if (vFinish < 1.5) streak = normalize(cross(n, vec3(0.31, 0.3, 0.9))) * 0.035;
    else if (vFinish > 3.5 && vFinish < 4.5) { base = vec3(0.025); rough = 0.4; }
    else if (vFinish > 4.5 && vFinish < 5.5) {
      float w = vSpot.y * 3.0, clear = smoothstep(0.5, 0.2, fwidth(w));
      n = normalize(n + vec3(0.0, (fract(w) < 0.5 ? 0.7 : -0.7) * clear, 0.0));
      rough = 0.2;
    }
    else if (vFinish > 6.5 && vFinish < 7.5) { base = vec3(1.0, 0.56, 0.11); rough = 0.17; streak = vec3(0.0, 0.03, 0.0); }
    else if (vFinish > 8.5) {
      float grain = vPart.z * 46.0 + vPart.y * 9.0, fine = smoothstep(0.9, 0.3, fwidth(grain));
      base = vec3(0.6, 0.635, 0.69) * (1.0 + 0.16 * fine * (fract(sin(floor(grain) * 12.9898) * 43758.5453) - 0.5)); rough = 0.27; streak = normalize(cross(n, vec3(0.2, 0.4, 0.9))) * 0.05; }
    c = steel(base, rough, vWorld, n, v, streak);
    c += base * vec3(0.92, 0.96, 1.05) * lamp * (vFinish > 8.5 ? 0.46 : vFinish > 6.5 ? 0.24 : 0.15);
    if (vFinish > 8.5) c += base * (0.035 + 0.16 * max(dot(n, uSun), 0.0) * sunlight(vWorld, n));
    if (vFinish > 2.5 && vFinish < 3.5) {
      vec3 paint = mix(vec3(0.012), HAZARD, stripes((vSpot.x + vSpot.y) / ${PAIR.toFixed(1)} * 3.0));
      c = steel(paint * 0.55, 0.28, vWorld, n, v, vec3(0.0)) + paint * (0.06 + 0.38 * max(dot(n, uSun), 0.0) * sunlight(vWorld, n));
    }
    c += uAir * base * uGlowing * 0.035 * smoothstep(-5.0, 6.0, vWorld.y);
  }
  color = vec4(c, 1.0);
}`

/** Draws a line of the wind as a band that faces the camera. Where the air is torn, noise curls the line: the solver knows where and how much, not the shape of each curl. */
const LINE_VERTEX = `${HEAD}${FLEX}${RANDOM}
uniform highp sampler2D uLines;
uniform mat4 uMatrix;
uniform vec2 uScreen;
uniform float uTime, uWide, uCoil;
out float vSide, vAlong, vFade, vTorn, vSeed;
vec4 path(float i, int line) {
  int k = int(clamp(i, 0.0, ${STEPS - 2}.0));
  return mix(texelFetch(uLines, ivec2(k, line), 0), texelFetch(uLines, ivec2(k + 1, line), 0), clamp(i - float(k), 0.0, 1.0));
}
vec3 at(float i, int line) {
  vec4 q = path(i, line);
  float seed = float(line) * 1.618;
  float s = i * ${STEP.toFixed(3)};
  if (line >= ${LINES} && line < ${LINES + TIP_LINES}) {
    float open_ = smoothstep(0.0, 0.5, s), turn = -s * mix(9.0, 21.0, smoothstep(0.02, 0.1, uCoil)) + uTime * 1.4 + float(line - ${LINES}) * 0.13;
    q.yz += vec2(cos(turn), sin(turn)) * uCoil * open_ * (1.0 + 0.2 * sin(s * 1.7)) * (1.0 + 0.07 * float(line - ${LINES}));
    q.x += cos(turn - 2.2) * uCoil * 1.15 * open_;
  }
  float grown = smoothstep(0.1, 0.62, q.w) * smoothstep(0.5, 1.2, q.x);
  if (grown > 0.004) {
    float lane = hash(seed), rate = 12.0 + 12.0 * hash(seed + 5.0);
    float turn = s * rate - uTime * 3.2 + lane * 40.0, slow = s * 5.2 - uTime * 1.1 + hash(seed + 3.0) * 40.0;
    float swell = 0.25 + 0.75 * smoothstep(-0.5, 0.9, sin(s * 3.7 - uTime * 0.8 + lane * 23.0));
    float size = grown * (0.09 + 0.13 * hash(seed + 7.0)) * swell;
    q.xyz += vec3(cos(turn - 2.2) * 1.15, cos(turn), sin(turn)) * size;
    q.xyz += vec3(0.0, sin(slow), 0.7 * cos(slow * 0.83 + 1.0)) * grown * 0.075;
    q.y -= grown * 0.05 * (q.x - 0.5) * (0.4 + lane);
  }
  q.z += flex(q.y);
  return tilt((q.xyz - vec3(${MIDDLE.toFixed(2)}, 0.0, 0.0)) * 10.0);
}
void main() {
  float i = float(gl_VertexID >> 1) / ${FINE}.0;
  int line = gl_InstanceID;
  float side = float(gl_VertexID & 1) * 2.0 - 1.0;
  vec4 a = uMatrix * vec4(at(i - 0.4, line), 1.0), b = uMatrix * vec4(at(i + 0.4, line), 1.0), p = uMatrix * vec4(at(i, line), 1.0);
  vec2 way = (b.xy / b.w - a.xy / a.w) * uScreen;
  way = length(way) > 0.0001 ? normalize(way) : vec2(1.0, 0.0);
  float wide = uWide * uScreen.y / p.w, shown = max(wide, 2.2);
  vFade = min(wide / shown, 1.0);
  p.xy += vec2(-way.y, way.x) * side * shown / uScreen * p.w;
  vec4 q = path(i, line);
  bool tip = line >= ${LINES} && line < ${LINES + TIP_LINES};
  float end = i / ${STEPS - 1}.0;
  vFade *= smoothstep(0.0, tip ? 0.01 : 0.12, end) * smoothstep(1.0, 0.8, end) * (tip ? 1.5 : 1.0);
  if (q.w < 0.0) vFade = 0.0;
  vSide = side;
  vAlong = i * ${STEP.toFixed(3)};
  vTorn = max(q.w, 0.0);
  vSeed = hash(float(line) + 0.5);
  gl_Position = p;
}`

const LINE_FRAGMENT = `${HEAD}
in float vSide, vAlong, vFade, vTorn, vSeed;
out vec4 color;
uniform vec3 uAir;
uniform float uTime;
void main() {
  float across = max(1.0 - vSide * vSide, 0.0);
  float run = fract(vAlong * 0.42 - uTime * 0.55 + vSeed * 7.0);
  float head = smoothstep(1.0, 0.95, run);
  float light = 0.42 + 1.5 * pow(run, 6.0) * head + 0.3 * vSeed;
  vec3 c = uAir * light + vec3(0.9, 0.95, 1.0) * pow(run, 12.0) * head * 1.5;
  color = vec4(c * across * max(vFade, 0.0) * 0.85, 0.0);
}`

/** Colour of the air: orange when it is torn, white in between and cyan when it flows well. */
const airColour = (good: number): Vec3 => {
  const stops: Vec3[] = [[1.45, 0.5, 0.13], [1.2, 0.98, 0.8], [0.16, 1.05, 1.25]]
  const [i, t] = good < 0.5 ? [0, good * 2] : [1, good * 2 - 1]
  return stops[i].map((value, k) => value + (stops[i + 1][k] - value) * t) as Vec3
}

/** A wing in the wind whose shape searches for the most lift with the least drag. */
export class Wing implements Scene {
  orbit = { yaw: -0.02, pitch: -0.88, distance: FAR, nearest: 7, farthest: 90, low: -1.35, high: 0.5, drift: 0.018, fov: 0.42, spread: 0.92, target: [...HOME] as Vec3 }
  surfaces = true
  bloom = 0.17
  programs: Program[]
  private body: Program
  private shadow: Program
  private lines: Program
  private shop: Shop
  private aero: Aero
  private trial: Aero
  private search: Search | null = null
  private walk: Generator<undefined> | null = null
  private now: Design = { ...BAD }
  private said: Record<string, number> = {}
  private result!: Result
  private paths = new Float32Array(ALL * STEPS * 4)
  private aims = new Float32Array(ALL * STEPS * 4)
  private seeds: Vec3[]
  private puff: Vec3 | null = null
  private pathTexture: WebGLTexture
  private pressTexture: WebGLTexture
  private next = 0
  private left = ALL
  private moving = 0
  private flexed = 0
  /** Radius of the trail behind the tip, which grows with the drag that the tip makes. It is drawn wider than it is. */
  private coil = 0
  private good = 0
  private clock = 0
  private wait = 0
  private pause = 1.4
  private turn = false
  private history: number[] = []
  private pressDirty = true
  private trip = 0
  private close = 0

  constructor(private device: Device, kernel: Kernel) {
    const { gl } = device
    this.body = device.program(VERTEX, FRAGMENT)
    this.shadow = device.program(VERTEX, TOOL_SHADOW)
    this.lines = device.program(LINE_VERTEX, LINE_FRAGMENT)
    this.programs = [this.body, this.shadow, this.lines]
    this.shop = new Shop(device)
    this.aero = new Aero(kernel, STEPS)
    this.trial = new Aero(kernel, 2)
    this.pathTexture = device.texture(STEPS, ALL, gl.RGBA32F, gl.NEAREST)
    this.pressTexture = device.texture(PANELS, PLACES, gl.R32F, gl.NEAREST)
    const jitter = (i: number) => ((i * 0.618034) % 1) - 0.5
    this.seeds = Array.from({ length: LINES }, (_, i): Vec3 => {
      const row = i % 3
      const up = [0.045, i % 2 ? 0.02 : -0.09, 0.085][row] + jitter(i) * 0.04
      return [-1.7, -0.06 + ((i + 0.5) / LINES) * 1.8 - up * 1.2, up]
    })
  }

  enter(frame: Frame) {
    this.said = {}
    this.search = this.walk = null
    this.pause = 1.4
    this.trip = this.close = 0
    this.now = { ...BAD }
    this.show(frame, BAD)
    this.solve()
    for (let i = 0; i < ALL; i++) this.trace(i)
    this.paths.set(this.aims)
    this.good = this.quality()
    this.history = [0, this.result.ratio]
    this.wait = 0
  }

  private show(frame: Frame, design: Design) {
    for (const key of KEYS) {
      const value = key === "mach" ? design.mach : Math.round(design[key] * 10) / 10
      this.said[key] = value
      if (frame.settings[key] !== value) frame.report(key, value)
    }
  }

  private solve() {
    this.result = this.aero.solve(this.now)
    this.aero.roll(this.now)
    this.left = ALL
    this.pressDirty = true
  }

  private quality() {
    const { ratio, torn } = this.result
    return clamp((ratio - 6) / 17, 0, 1) * clamp(1.25 - torn * 2, 0, 1)
  }

  private trace(i: number) {
    const { now, aims } = this
    const at = i * STEPS * 4
    let place = this.seeds[i]
    if (i >= LINES + TIP_LINES) {
      if (!this.puff) return void aims.fill(-1, at, at + STEPS * 4)
      const angle = (i / PUFF) * Math.PI * 2
      place = [-1.7, this.puff[1] + Math.cos(angle) * 0.045, this.puff[2] + Math.sin(angle) * 0.045]
    } else if (i >= LINES) {
      const turn = (now.angle + now.twist * 0.9) * RAD
      const back = front(0.9) + chord(0.9) * 0.76 - PIVOT
      place = [PIVOT + back * Math.cos(turn), SPAN * 0.9, 0.01 - back * Math.sin(turn)]
    }
    aims.set(this.aero.follow(place, STEP, now), at)
    if (i >= LINES && i < LINES + TIP_LINES) for (let k = 3; k < STEPS * 4; k += 4) aims[at + k] = 0
  }

  act(key: string, frame: Frame) {
    if (key !== "search") return
    const { angle, flap } = this.now
    const start = this.result.ratio > 18 ? { ...BAD, mach: frame.settings.mach } : { ...this.now }
    if (angle !== start.angle || flap !== start.flap) this.show(frame, start)
    this.begin(start)
  }

  private begin(design: Design) {
    this.pause = 0
    this.search = new Search(this.trial, { ...design })
    this.walk = this.search.walk()
    this.history = this.search.history
  }

  click(frame: Frame) {
    const { camera, pointer } = frame
    const ray = camera.ray(pointer.x, pointer.y)
    const t = (1.2 - camera.eye[2]) / ray[2]
    if (t < 0) return
    const y = (camera.eye[1] + ray[1] * t + (camera.eye[0] + ray[0] * t) * 0.06) / 10
    this.puff = [0, clamp(y, -0.3, 2.3), 0.07]
    this.left = Math.max(this.left, ALL)
    this.next = LINES + TIP_LINES
    frame.sounds.ring(900 + y * 260, 0.002, 0.35)
  }

  /** After the search the camera visits a hinge and comes back, unless someone takes over. */
  private travel(frame: Frame) {
    if (frame.pointer.held) this.trip = 0
    if (this.trip > 0) this.trip -= frame.dt
    const near = this.trip > 0 && this.trip < 8.5 && this.trip > 2.5
    this.close += ((near ? 1 : 0) - this.close) * (1 - Math.exp(-frame.dt * 1.5))
    const t = this.close
    this.orbit.distance = mix(FAR, 15, t)
    this.orbit.target = [mix(HOME[0], 3.1, t), mix(HOME[1], 5.8, t), 0]
  }

  update(frame: Frame) {
    const { settings, dt } = frame
    this.travel(frame)
    if (KEYS.some((key) => settings[key] !== this.said[key])) {
      this.search = this.walk = null
      this.pause = 0
      for (const key of KEYS) this.said[key] = settings[key]
    }
    if (dt <= 0) return
    this.clock += dt
    if (this.pause > 0) {
      this.pause -= dt
      if (this.pause <= 0) this.begin(this.now)
    }
    this.turn = !this.turn
    const { search } = this
    if (search && this.walk && this.turn) {
      const { round } = search
      if (this.walk.next().done) {
        this.walk = null
        this.trip = 10
        frame.sounds.ring(1560, 0.003, 0.5)
      }
      if (search.round !== round || search.done) this.show(frame, search.design)
    }
    const aim: Design = search ? search.design : { angle: settings.angle, flap: settings.flap, twist: settings.twist, mach: settings.mach }
    if (!this.turn || !search) {
      const ease = 1 - Math.exp(-dt * (search ? 6 : 9))
      let far = 0
      for (const key of KEYS) {
        const gap = aim[key] - this.now[key]
        const scale = key === "mach" ? 40 : 1
        far = Math.max(far, Math.abs(gap) * scale)
        this.now[key] += Math.abs(gap) * scale < 0.02 ? gap : gap * ease
      }
      if (far > 0) this.solve()
    }
    for (let k = 0; k < 3 && this.left > 0; k++) {
      this.trace(this.next)
      this.next = (this.next + 1) % ALL
      this.left--
      this.moving = 1.2
    }
    if (this.moving > 0) {
      this.moving -= dt
      const { paths, aims } = this
      const ease = this.moving > 0 ? 1 - Math.exp(-dt * 9) : 1
      for (let i = 0; i < paths.length; i++) paths[i] += (aims[i] - paths[i]) * ease
    }
    this.good += (this.quality() - this.good) * (1 - Math.exp(-dt * 2.5))
    this.coil += (0.012 + 2.4 * this.result.trailing - this.coil) * (1 - Math.exp(-dt * 3))
    const wanted = 0.13 * this.result.lift * (this.now.mach / 0.72) ** 2
    this.flexed += (wanted - this.flexed) * (1 - Math.exp(-dt * 4))
    this.wait -= dt
    if (this.wait > 0) return
    this.wait = 0.12
    this.tell(frame)
  }

  private tell(frame: Frame) {
    const { lift, drag, ratio, torn, friction, trailing, shock } = this.result
    const { search, now } = this
    const { graph } = frame.settings
    const status = search && !search.done ? `Searching · step ${search.round}` : torn > 0.45 ? "The air tears off" : torn > 0.12 ? "The air starts to tear" : search?.done ? "Best shape found" : "The air holds on"
    const share = (value: number) => `${Math.round((value / drag) * 100)}%`
    const common = {
      status: `${status} · ${ratio.toFixed(1)}`, value: `Lift / drag ${ratio.toFixed(1)}`,
      note: `Lift ${lift.toFixed(2)}, drag ${drag.toFixed(4)}\nFriction ${share(friction)}, wingtip ${share(trailing)}, shock waves ${share(shock)}\nMach ${now.mach.toFixed(2)}, Reynolds ${(this.aero.reynoldsOf(now.mach) / 1e6).toFixed(1)} million`,
    }
    if (graph === 0) frame.curve({ ...common, points: [...this.history], axes: ["Lift for each unit of drag", "Step"], about: "Each step tries small changes of the angle, the flap and the twist, and keeps those that give more lift for less drag." })
    else if (graph === 1) {
      const press = this.aero.pressure(7)
      const main = mainOutline()
      const flap = flapOutline().map((p) => lowered(p, now.flap))
      const x = (line: [number, number][], i: number) => (line[i][0] + line[i + 1][0]) / 2
      const points: number[] = []
      const under: number[] = []
      const rear: number[] = []
      for (let i = 32; i < 64; i++) points.push(x(main, i), clamp(-press[i], -1, 12))
      for (let i = 31; i >= 0; i--) under.push(x(main, i), clamp(-press[i], -1, 12))
      for (let i = 20; i < 40; i++) rear.push(x(flap, i), clamp(-press[64 + i], -1, 12))
      frame.curve({ ...common, points, axes: ["Suction", "Front to back"], also: [{ name: "Under the wing", points: under }, { name: "On the flap", points: rear }], about: "Fast air sucks on the upper side. The area between the lines is the lift of this slice of the wing." })
    } else {
      const air = this.aero.forces()
      const points: number[] = []
      const ideal: number[] = []
      for (let i = 0; i < PLACES; i++) {
        const at = (Aero.edge(i) + Aero.edge(i + 1)) / 2
        points.push(at * 100, air[i * 7] * 2)
        ideal.push(at * 100, 0)
      }
      let sum = 0
      let round = 0
      for (let i = 0; i < PLACES; i++) {
        const wide = Aero.edge(i + 1) - Aero.edge(i)
        sum += points[i * 2 + 1] * wide
        round += Math.sqrt(1 - (points[i * 2] / 100) ** 2) * wide
      }
      for (let i = 0; i < PLACES; i++) ideal[i * 2 + 1] = (sum / round) * Math.sqrt(1 - (points[i * 2] / 100) ** 2)
      frame.curve({ ...common, points, axes: ["Lift", "Wall to tip, %"], also: [{ name: "Ideal spread", points: ideal }], about: "Air spills around the tip and leaves a spinning trail. The closer the lift follows the ideal spread, the weaker the trail." })
    }
  }

  draw(frame: Frame) {
    const { gl } = this.device
    const { settings, light, tint, camera } = frame
    const { now, shop } = this
    if (this.pressDirty) {
      this.pressDirty = false
      const all = new Float32Array(PANELS * PLACES)
      for (let i = 0; i < PLACES; i++) all.set(this.aero.pressure(i), i * PANELS)
      this.device.upload(this.pressTexture, PANELS, PLACES, gl.RED, gl.FLOAT, all)
    }
    if (this.moving > -1) {
      this.device.upload(this.pathTexture, STEPS, ALL, gl.RGBA, gl.FLOAT, this.paths)
      if (this.moving <= 0) this.moving = -1
    }
    const natural = airColour(this.good)
    const uAir = frame.natural ? natural : this.tinted(tint, this.good)
    const state = {
      uTint: tint, uLean: [Math.cos(now.angle * RAD), Math.sin(now.angle * RAD)], uDown: [Math.cos(now.flap * RAD), Math.sin(now.flap * RAD)],
      uTwist: now.twist * RAD, uFlex: this.flexed, uFlap: 0, uShow: settings.show, uAir, uGlowing: 1,
    }
    const parts = (program: Program, all: boolean) => {
      program.texture("uPress", 5, this.pressTexture)
      const put = (name: string, make: () => number[]) => shop.put(program, name, make, [0, 0, 0])
      put("ribs", ribs)
      put("cover", cover)
      put("hinges", hinges)
      if (all) put("rods", rods)
      put("post", post)
      program.use({ uFlap: 1 })
      put("flap", flapModel)
    }
    gl.enable(gl.DEPTH_TEST)
    light.shine(24, -POST, 0, (view, projection) => parts(this.shadow.use({ ...state, uMatrix: multiply(projection, view) }), false))
    frame.backdrop(0.45, settings.room > 0.5)
    gl.enable(gl.DEPTH_TEST)
    const show = (look: Look) => {
      parts(light.bind(this.body.use({ ...state, ...look.world, uShow: settings.show, uMatrix: look.matrix, uEye: look.eye })), true)
      this.device.bare()
    }
    this.device.bare()
    show(light.look())
    if (settings.lines < 0.5) return
    gl.enable(gl.BLEND)
    gl.blendFuncSeparate(gl.ONE, gl.ONE, gl.ZERO, gl.ONE)
    gl.depthMask(false)
    this.lines.use({
      uMatrix: camera.matrix, uScreen: [frame.output.width, frame.output.height], uTime: this.clock, uFlex: this.flexed, uWide: 0.02 / camera.tangent, uCoil: Math.min(0.13, this.coil), uAir,
    }).texture("uLines", 5, this.pathTexture)
    gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, ((STEPS - 1) * FINE + 1) * 2, ALL)
    gl.depthMask(true)
    gl.disable(gl.BLEND)
  }

  private tinted(tint: Float32Array, good: number): Vec3 {
    return [0, 1, 2].map((k) => (tint[k] + tint[4 + k] * Math.cos(Math.PI * 2 * (tint[8 + k] * (0.15 + good * 0.6) + tint[12 + k]))) ** 2 * 1.4) as Vec3
  }
}
