import type { Orbit } from "../engine/camera"
import type { Device, Program } from "../engine/gl"
import { HEAD, PALETTE, RANDOM } from "../engine/glsl"
import type { Kernel } from "../engine/kernel"
import { multiply, type Vec3 } from "../engine/math"
import { LIGHT, type Look } from "../engine/light"
import { HEATED } from "../engine/metal"
import { METALS, soak, softening, warming } from "./alloys"
import { AXES, BEND, CRUSH, DENT, FATIGUE, FLOOR, IMPACT, PULL, Rig, TWIST } from "./rig"
import { BREAK, Specimen, SPECIMEN_VERTEX } from "./specimen"
import { anvil, ball, bed, hammer, indexed, lowerGrip, lowerPlate, ram, upperGrip, upperPlate, PAIR, type Model } from "./parts"
import { pitch } from "./elements"
import type { Frame, Scene } from "./scene"

const VIEWS = [[94, 0.45], [62, 1.1], [74, 1.55], [94, 0.45], [62, 1.3], [66, 1.6], [94, 0.45]]

/** Glass splinters that turn as they move. */
const CHIP_VERTEX = `${HEAD}
layout(location = 0) in vec4 aPlace;
uniform mat4 uMatrix;
out vec3 vWorld, vNormal, vRest, vAcross, vU, vV;
out vec2 vState;
out float vPart, vHalf;
const vec3 TIPS[4] = vec3[4](vec3(1.0, 1.0, 1.0), vec3(1.0, -1.0, -1.0), vec3(-1.0, 1.0, -1.0), vec3(-1.0, -1.0, 1.0));
void main() {
  int side = gl_VertexID / 3;
  float n = float(gl_InstanceID);
  vec3 p = TIPS[(side + 1 + gl_VertexID % 3) % 4] * vec3(0.5 + fract(n * 0.37), 0.7, 0.4 + fract(n * 0.61));
  float a = n * 2.4 + aPlace.y * 0.9, b = n * 1.7 + (aPlace.x + aPlace.z) * 0.7;
  mat3 turn = mat3(cos(a), sin(a), 0.0, -sin(a), cos(a), 0.0, 0.0, 0.0, 1.0) * mat3(1.0, 0.0, 0.0, 0.0, cos(b), sin(b), 0.0, -sin(b), cos(b));
  vNormal = turn * -TIPS[side];
  vRest = p + n;
  vAcross = vU = vV = vec3(0.0);
  vWorld = aPlace.xyz + turn * p * aPlace.w;
  vState = vec2(0.0);
  vPart = 1.0;
  vHalf = 0.0;
  gl_Position = uMatrix * vec4(vWorld, 1.0);
}`

/** Adds up how much metal lies behind each pixel, as an X-ray does: far faces add their distance and near faces take it away. */
const XRAY_FRAGMENT = `${HEAD}
in vec3 vWorld, vNormal;
in float vPart;
out vec4 color;
uniform vec3 uEye;
uniform float uDense;
void main() {
  vec3 v = uEye - vWorld;
  float far = length(v);
  float rim = pow(1.0 - abs(dot(normalize(vNormal), v / far)), 3.0) * (vPart > 0.5 && vPart < 1.5 ? 1.6 : 0.5);
  color = vec4(vec3(0.3, 0.66, 1.0) * ((gl_FrontFacing ? -far : far) * uDense + rim * 0.05), 0.0);
}`

const IRON = `
vec3 iron(float t) {
  t = clamp(t, 0.0, 1.0);
  vec3 c = vec3(smoothstep(0.0, 0.55, t), smoothstep(0.3, 0.95, t), 0.48 * smoothstep(0.0, 0.25, t) * smoothstep(0.5, 0.2, t) + smoothstep(0.8, 1.0, t));
  return c * c * 1.5;
}`

/** The same colours for the legend. */
const IRON_STOPS = Array.from({ length: 7 }, (_, i) => {
  const ease = (a: number, b: number, t: number) => {
    const s = Math.max(0, Math.min(1, (t - a) / (b - a)))
    return s * s * (3 - 2 * s)
  }
  const t = 0.12 + (i / 6) * 0.88
  const parts = [ease(0, 0.55, t), ease(0.3, 0.95, t), 0.48 * ease(0, 0.25, t) * ease(0.5, 0.2, t) + ease(0.8, 1, t)]
  return `rgb(${parts.map((part) => Math.round(Math.min(1, part) * 255)).join(" ")})`
})

const SKIN_FRAGMENT = `${HEAD}${PALETTE}${LIGHT}${HEATED}${RANDOM}${IRON}${BREAK}
in vec3 vWorld, vNormal, vRest, vAcross, vU, vV;
in vec2 vState;
in float vPart, vHalf;
out vec4 color;
uniform vec3 uEye;
uniform float uLimit, uShow, uCelsius, uGlass, uMarks, uWarm, uSpan;
float grain(vec3 p) {
  vec3 i = floor(p), f = fract(p);
  f = f * f * (3.0 - 2.0 * f);
  return mix(mix(mix(hash(i), hash(i + vec3(1, 0, 0)), f.x), mix(hash(i + vec3(0, 1, 0)), hash(i + vec3(1, 1, 0)), f.x), f.y),
    mix(mix(hash(i + vec3(0, 0, 1)), hash(i + vec3(1, 0, 1)), f.x), mix(hash(i + vec3(0, 1, 1)), hash(i + vec3(1, 1, 1)), f.x), f.y), f.z);
}
vec3 bumps(vec3 p) { return vec3(grain(p), grain(p + 17.3), grain(p + 41.7)) * 2.0 - 1.0; }
float stripe(float far, float wide) { float soft = fwidth(far) * 0.8; return 1.0 - smoothstep(wide - soft, wide + soft, abs(far)); }
void main() {
  vec3 v = normalize(uEye - vWorld);
  vec3 n = normalize(vNormal);
  bool torn = vPart > 0.5 && vPart < 1.5;
  if (torn && order(vRest.xy) > uOpen * 1.03 + 0.03) discard;
  float wear = clamp(vState.y * 1.6, 0.0, 1.0);
  float stress = clamp(vState.x / (18.0 * uLimit), 0.0, 1.6);
  float grid = length(fwidth(vRest));
  bool chrome = uShow > 0.5 && uShow < 1.5;
  vec3 metal = chrome ? vec3(0.93, 0.94, 0.95) : vec3(0.84, 0.85, 0.87);
  float rough = 0.2;
  float shade = 1.0;
  vec3 streak = vec3(0.0);
  if (uShow > 3.5) {
    float hot = 0.12 + 0.88 * clamp(vState.y * uWarm / uSpan, 0.0, 1.0);
    color = vec4(iron(hot) * (0.72 + 0.28 * max(dot(n, v), 0.0)), 1.0);
    return;
  }
  if (torn) {
    float fine = 1.0 - smoothstep(0.03, 0.12, grid);
    float e = clamp(grid, 0.012, 0.08);
    float h = relief(vRest.xy, fine);
    vec2 slope = vec2(relief(vRest.xy + vec2(e, 0.0), fine), relief(vRest.xy + vec2(0.0, e), fine)) - h;
    slope *= (vHalf > 0.5 ? 1.0 : -1.0) / e;
    vec3 along = vU / max(dot(vU, vU), 0.01) * slope.x + vV / max(dot(vV, vV), 0.01) * slope.y;
    n = normalize(n + along);
    if (dot(n, v) < 0.02) n = normalize(n + v * (0.04 - dot(n, v)));
    float smooth_ = uStyle > 1.5 && uStyle < 2.5 ? 0.75 : uStyle > 2.5 && uStyle < 3.5 ? 1.0 - smoothstep(0.1, 0.45, vRest.x / 3.3 + wave(vRest.xy * 0.9) * 0.12) : 0.0;
    float sparkle = roll(floor(vRest.xy * 11.0));
    rough = mix(0.46 - 0.16 * sparkle * fine, 0.3, smooth_);
    float low = smoothstep(0.0, 0.16, vHalf > 0.5 ? 0.17 - h : h);
    shade = mix(0.6 + 0.4 * low, 0.95, smooth_);
    metal = mix(vec3(0.66, 0.665, 0.68), vec3(0.74, 0.745, 0.76), smooth_) * (0.85 + 0.3 * sparkle * fine);
  } else if (chrome) {
    n = normalize(n + bumps(vRest * 1.9) * wear * 0.08);
    rough = mix(0.04, 0.2, wear);
  } else {
    bool end = vPart > 1.5;
    float line = uBar > 0.5 ? (vPart > 1.5 ? vRest.x : vRest.x + vRest.y) : end ? length(vRest.xy) : vRest.z;
    vec3 across = normalize(vAcross + 0.0001);
    float thin = fwidth(line);
    float cut = (grain(vec3(line * 80.0, 5.0, 4.0)) - 0.5) * 0.6 * smoothstep(0.012, 0.004, thin) + (grain(vec3(line * 34.0, 3.0, 7.0)) - 0.5) * 0.35 * smoothstep(0.03, 0.008, thin) + (grain(vec3(line * 11.0, 9.0, 2.0)) - 0.5) * 0.07 * smoothstep(0.09, 0.03, thin);
    float peel = smoothstep(0.08, 0.6, wear);
    float near = 1.0 - smoothstep(0.05, 0.25, grid);
    n = normalize(n + (across * cut * 0.05 * (1.0 - peel * 0.6) + (bumps(vRest * 1.7) * 0.035 + bumps(vRest * 5.3) * 0.03 * near) * peel) * (1.0 - uGlass));
    streak = across * 0.13;
    rough = mix(0.17, 0.33, peel);
    if (uGlass < 0.5) {
      float ink = 0.0;
      if (uMarks > 0.5 && uMarks < 1.5) ink = max(stripe(vRest.z - 10.0, 0.09), stripe(vRest.z + 10.0, 0.09));
      if (uMarks > 1.5) for (int i = 0; i < 4; i++) {
        float a = float(i) * 1.5707963 + 0.6;
        float far = dot(vRest.xy, vec2(-sin(a), cos(a)));
        if (dot(vRest.xy, vec2(cos(a), sin(a))) > 0.0) ink = max(ink, stripe(far, 0.07));
      }
      metal *= 1.0 - 0.88 * ink;
    }
  }
  vec3 c;
  float solid = 1.0;
  if (uGlass > 0.5) {
    float edge = 0.04 + 0.96 * pow(1.0 - clamp(abs(dot(n, v)), 0.0, 1.0), 5.0);
    vec3 through = studio(refract(-v, n, 0.66), 0.05) * vec3(0.55, 0.9, 0.82);
    c = through * 0.3 + vec3(0.004, 0.02, 0.018) + studio(reflect(-v, n), 0.02) * edge * 1.6;
    solid = 0.22 + 0.7 * edge;
    if (torn) {
      c += vec3(0.1, 0.17, 0.16) * (0.3 + 0.7 * sunlight(vWorld, n)) * (0.5 + grain(vRest * 4.0));
      solid = 0.6;
    }
  } else if (torn) c = (steel(metal, rough, vWorld, n, v, streak) * 0.75 + surface(metal, 0.6, vWorld, n, v) * 0.55 + metal * 0.11) * shade;
  else c = steel(metal, rough, vWorld, n, v, streak);
  if (uShow > 1.5) {
    float level = uShow < 2.5 ? stress : clamp(vState.y * 2.2, 0.0, 1.0);
    vec3 paint = uShow < 2.5 ? tint(0.62 + level * 0.75) : tint(0.05 + level * 0.8);
    float cover = uShow < 2.5 ? smoothstep(0.03, 0.25, level) : smoothstep(0.02, 0.2, level);
    c = mix(c, surface(paint * 0.75, 0.4, vWorld, n, v) + paint * 0.12, cover * 0.9);
  }
  color = vec4(c + heated(uCelsius), uShow > 1.5 ? max(solid, 0.6) : solid);
}`

export const TOOL_VERTEX = `${HEAD}
layout(location = 0) in vec3 aPlace;
layout(location = 1) in vec3 aNormal;
layout(location = 2) in vec3 aLook;
uniform mat4 uMatrix;
uniform vec3 uPlace;
uniform float uTurn;
out vec3 vNormal, vWorld, vModel;
out vec3 vAxis;
out vec2 vSpot;
out float vFinish;
void main() {
  float c = cos(uTurn), s = sin(uTurn);
  mat2 turn = mat2(c, -s, s, c);
  vec3 p = aPlace;
  vNormal = aNormal;
  vModel = aNormal;
  vAxis = vec3(0.0, 1.0, 0.0);
  p.xz = turn * p.xz;
  vNormal.xz = turn * vNormal.xz;
  vWorld = p + uPlace;
  vSpot = aLook.yz;
  vFinish = aLook.x;
  gl_Position = uMatrix * vec4(vWorld, 1.0);
}`

export const TOOL_FRAGMENT = `${HEAD}${PALETTE}${LIGHT}${IRON}
#define PAIR ${PAIR.toFixed(1)}
in vec3 vNormal, vWorld, vModel;
/** The y axis of the model, which knurls, threads and brushing follow. */
in vec3 vAxis;
in vec2 vSpot;
in float vFinish;
out vec4 color;
uniform vec3 uEye;
uniform float uShow, uCelsius, uTurn;
void main() {
  vec3 v = normalize(uEye - vWorld);
  vec3 n = normalize(vNormal);
  if (uShow > 3.5) {
    float facing = abs(dot(n, v));
    color = vec4(uShow > 4.5 ? vec3(0.05, 0.12, 0.2) * (0.12 + pow(1.0 - facing, 2.0)) : iron(0.1 + 0.06 * facing), 1.0);
    return;
  }
  vec3 base = vec3(0.68, 0.7, 0.73);
  float rough = 0.13;
  vec3 streak = vec3(0.0);
  vec3 c;
  if (vFinish < 0.5) { base = vec3(0.115, 0.122, 0.135); rough = 0.3; }
  else if (vFinish > 3.5 && vFinish < 4.5) { base = vec3(0.025); rough = 0.4; }
  else if (vFinish > 1.5 && vFinish < 2.5) {
    vec2 q = vec2(vSpot.x + vSpot.y, vSpot.x - vSpot.y) * 2.1;
    float clear = smoothstep(0.7, 0.25, max(fwidth(q.x), fwidth(q.y)));
    vec2 slope = (fract(q) - 0.5) * 2.0;
    slope = sign(slope) * smoothstep(0.1, 0.45, abs(slope)) * clear * 0.5;
    vec3 around = normalize(cross(n, vAxis) + 0.0001);
    n = normalize(n + around * (slope.x + slope.y) + vAxis * (slope.x - slope.y));
    base = vec3(0.4, 0.41, 0.43);
    rough = 0.26;
  } else if (vFinish > 4.5 && vFinish < 5.5) {
    float q = vSpot.y * 1.5 + atan(vModel.z, vModel.x) / 6.2831853;
    float clear = smoothstep(0.5, 0.2, fwidth(vSpot.y * 1.5));
    float slope = (abs(fract(q) - 0.5) * 4.0 - 1.0);
    n = normalize(n + vAxis * (fract(q) < 0.5 ? 0.75 : -0.75) * smoothstep(1.0, 0.6, abs(slope)) * clear);
    rough = 0.2;
  } else if (vFinish > 0.5 && vFinish < 1.5) streak = normalize(cross(n, vAxis * 0.9 + vec3(0.31, 0.0, 0.3))) * 0.035;
  c = steel(base, rough, vWorld, n, v, streak);
  if ((vFinish > 2.5 && vFinish < 3.5) || vFinish > 5.5) {
    vec3 paint = vFinish > 5.5 ? HAZARD : mix(vec3(0.012), HAZARD, stripes((vSpot.x + vSpot.y) / PAIR));
    c = steel(paint * 0.55, 0.28, vWorld, n, v, vec3(0.0)) + paint * (0.06 + 0.38 * max(dot(n, uSun), 0.0) * sunlight(vWorld, n));
  }
  color = vec4(c, 1.0);
}`

/** Places a model with a frame: the columns are its axes and its origin. */
export const FRAME_VERTEX = `${HEAD}
layout(location = 0) in vec3 aPlace;
layout(location = 1) in vec3 aNormal;
layout(location = 2) in vec3 aLook;
uniform mat4 uMatrix, uFrame;
out vec3 vNormal, vWorld, vModel;
out vec3 vAxis;
out vec2 vSpot;
out float vFinish;
void main() {
  vWorld = (uFrame * vec4(aPlace, 1.0)).xyz;
  vNormal = mat3(uFrame) * aNormal;
  vModel = aNormal;
  vAxis = uFrame[1].xyz;
  vSpot = aLook.yz;
  vFinish = aLook.x;
  gl_Position = uMatrix * vec4(vWorld, 1.0);
}`

export const TOOL_SHADOW = `${HEAD}
void main() {}`

/** Stress on the real, thinner cross-section against the logarithmic strain. It holds until a neck forms at the highest load. */
function trueCurve(points: number[]) {
  let top = 1
  for (let i = 1; i < points.length; i += 2) if (points[i] > points[top]) top = i
  const out: number[] = []
  for (let i = 0; i < top; i += 2) out.push(100 * Math.log(1 + points[i] / 100), points[i + 1] * (1 + points[i] / 100))
  return out
}

export class Lab implements Scene {
  orbit: Orbit = { yaw: 0.5, pitch: 0.16, distance: 90, nearest: 24, farthest: 170, low: -0.6, high: 1.3, drift: 0.02, fov: 0.55, spread: 0.45 }
  surfaces = true
  bloom = 0.1
  settle = 90
  programs: Program[]
  private skin: Program
  private chip: Program
  private xray: Program
  private tool: Program
  private shadows: Program[]
  private rig?: Rig
  private specimen: Specimen
  private dents: number[][] = []
  private crumbs: ReturnType<Device["stream"]>
  private models = new Map<string, { stream: ReturnType<Device["stream"]>; count: number }>()
  /** Steps of the simulation in a sixtieth of a second. They stay the same for a whole test, so that it never changes its speed. */
  private steps = 5
  private owed = 0
  private hush = 0
  private curve: number[] = []
  private sent = 0
  private told = 0
  private rest = 0
  private hand = false
  private leaving = false
  private yielded = 0
  private broke = 0
  private quiet = 0
  private struck = false
  /** Temperature of the specimen, which follows the oven. */
  private celsius = 20
  /** Curves of the last specimens in the same test. */
  private earlier: { name: string; test: number; points: number[] }[] = []

  constructor(private device: Device, private kernel: Kernel) {
    this.skin = device.program(SPECIMEN_VERTEX, SKIN_FRAGMENT)
    this.chip = device.program(CHIP_VERTEX, SKIN_FRAGMENT)
    this.tool = device.program(TOOL_VERTEX, TOOL_FRAGMENT)
    this.xray = device.program(SPECIMEN_VERTEX, XRAY_FRAGMENT)
    this.shadows = [SPECIMEN_VERTEX, CHIP_VERTEX, TOOL_VERTEX].map((vertex) => device.program(vertex, TOOL_SHADOW))
    this.programs = [this.skin, this.chip, this.tool, this.xray, ...this.shadows]
    this.specimen = new Specimen(device)
    this.crumbs = device.stream([4], 1)
  }

  enter() {
    this.told = 0
  }

  private begin(frame: Frame) {
    const { settings } = frame
    if (this.rig && this.curve.length > 40) {
      const { test } = this.rig
      const name = this.title
      const kept = this.earlier.filter((run) => run.test === test && run.name !== name).slice(-2)
      this.earlier = [...kept, { name, test, points: this.curve }]
    }
    this.rig ??= new Rig(this.kernel)
    this.rig.begin(settings.test, settings.metal)
    this.steps = frame.detail < 0.55 ? 3 : 5
    this.owed = 0
    this.curve = []
    this.dents = []
    this.celsius = 20
    this.rest = this.yielded = this.broke = 0
    this.hand = this.leaving = this.struck = false
    this.sent = 0
    this.told = 0
    frame.report("load", 0)
    const [distance, spread] = VIEWS[settings.test]
    this.orbit.distance = distance
    this.orbit.spread = spread
  }

  private leave(frame: Frame) {
    if (this.leaving) return
    this.leaving = true
    frame.fadeThen(() => this.begin(frame))
  }

  act(_key: string, frame: Frame) {
    this.leave(frame)
  }

  click(frame: Frame) {
    const { eye } = frame.camera
    const ray = frame.camera.ray(frame.pointer.x, frame.pointer.y)
    const met = this.rig?.aimed(eye, ray) ?? -1
    if (this.rig?.hit(eye, ray)) {
      if (met >= 0 && METALS[this.rig.metal].snap) this.dent(met)
      this.struck = true
      this.ring(frame, 0.8)
    }
  }

  /** Leaves a small hollow on the surface next to a point. */
  private dent(point: number) {
    const { body, test } = this.rig!
    const { bar, size, long } = body.shape
    let [s, u, v] = body.rest(point)
    if (bar) {
      if (Math.abs(u) / size[0] > Math.abs(v) / size[1]) u = Math.sign(u) * size[0]
      else v = Math.sign(v) * size[1]
    } else if (test === DENT && s > 3.4) s = long
    else {
      const wide = (test === CRUSH || test === DENT ? size[0] : 3.25 + Math.max(0, Math.abs(s) - 12) * 0.45) / Math.max(0.1, Math.hypot(u, v))
      u *= wide
      v *= wide
    }
    this.dents = [...this.dents.slice(-4), [u, v, s, 0.3]]
  }

  private ring(frame: Frame, strength: number) {
    const metal = METALS[this.rig!.metal]
    frame.sounds.ring(pitch(metal.stiffness, metal.density, 160, 10), metal.loss + (this.rig!.failed ? 0.01 : 0), strength, 0.25)
  }

  /** Cracks sound as bonds break. Magnesium also clicks as it bends, because its crystals twin. */
  private listen(frame: Frame, before: { broken: number; failed: boolean; load: number }) {
    const rig = this.rig!
    const glass = METALS[rig.metal].snap === 0
    const fresh = rig.broken - before.broken
    this.quiet = Math.max(0, this.quiet - frame.dt)
    this.hush = Math.max(0, this.hush - frame.dt)
    if (rig.knock > 7 && this.hush === 0) {
      this.ring(frame, Math.min(0.7, rig.knock / 45))
      this.hush = 0.12
    }
    if (rig.failed && !before.failed) {
      frame.sounds.crack(glass ? 6500 : 2400, glass ? 0.7 : 0.35, 1, "break")
      this.ring(frame, 0.5)
      this.quiet = 0.3
    } else if (rig.test === IMPACT && Math.abs(rig.load) > 1 && Math.abs(before.load) <= 1 && !rig.failed) this.ring(frame, 0.9)
    else if (this.quiet === 0 && fresh > 0) {
      frame.sounds.crack(glass ? 7000 : 3400, 0.08, Math.min(0.6, 0.1 + fresh * 0.02), "tick")
      this.quiet = 0.07
    } else if (this.quiet === 0 && METALS[rig.metal].name.startsWith("Mg") && !rig.finished && Math.abs(rig.load) > rig.peak * 0.8 && rig.reach > 3 && Math.random() < 0.12) {
      frame.sounds.crack(8000, 0.03, 0.16, null)
      this.quiet = 0.1
    }
  }

  update(frame: Frame) {
    const { settings, dt } = frame
    if (!this.rig) this.begin(frame)
    const rig = this.rig!
    if (rig.test !== settings.test || rig.metal !== settings.metal) this.leave(frame)
    if (settings.load !== this.sent) {
      this.hand = true
      this.sent = settings.load
    }
    if (dt > 0) {
      this.owed = Math.min(2, this.owed + dt * 60)
      const turns = Math.floor(this.owed + 0.01)
      this.owed = Math.max(0, this.owed - turns)
      const pull = rig.load
      const before = { broken: rig.broken, failed: rig.failed, load: rig.load }
      this.celsius = soak(this.celsius, settings.temperature, dt)
      const soaking = !this.hand && rig.ticks === 0 && Math.abs(this.celsius - settings.temperature) > 4
      let knock = 0
      for (let i = 0; i < turns && !soaking; i++) {
        rig.step(rig.test === IMPACT ? 1 : this.steps, this.celsius, this.hand ? (settings.load / 100) * rig.furthest : null)
        knock = Math.max(knock, rig.knock)
      }
      rig.knock = knock
      if (!this.hand && rig.test !== FATIGUE) {
        const share = Math.min(100, Math.round((rig.travel / rig.furthest) * 100))
        if (share >= this.sent + 2) frame.report("load", (this.sent = share))
      }
      this.listen(frame, before)
      this.note(pull)
      if (rig.finished) this.rest += dt
      if (this.rest > 4.5 && settings.repeat && !this.hand) this.leave(frame)
    }
    if (dt > 0) rig.wrap()
    this.specimen.update(rig.body)
    if (rig.chips) this.crumbs.write(rig.loose)
    if (frame.time - this.told > 0.12 || !this.told || dt === 0 && this.told !== frame.time) {
      this.told = frame.time
      this.tell(frame)
    }
  }

  private note(before: number) {
    const rig = this.rig!
    const { curve } = this
    const x = rig.reach
    const last = curve.length - 2
    const gap = Math.hypot((x - (curve[last] ?? -9)) / (rig.test === FATIGUE ? 0.2 : 0.4), (rig.load - (curve[last + 1] ?? 0)) / Math.max(rig.peak * 0.03, 0.01))
    if (gap > 1 && !(rig.failed && this.rest > 0.6)) curve.push(x, rig.load)
    if (curve.length > 900) curve.splice(0, 2)
    if (!this.yielded && !this.struck && rig.test === PULL && rig.travel > 0.6) {
      const middle = curve.findIndex((value, i) => i % 2 === 0 && value > x / 2)
      const early = curve[middle + 1] / curve[middle]
      if (middle > 0 && (rig.load - curve[middle + 1]) / (x - curve[middle]) < early * 0.42) this.yielded = before
    }
    if (rig.failed && !this.broke) this.broke = x
  }

  /** The metal, with its temperature when it is not cold. */
  private get title() {
    const rig = this.rig!
    return METALS[rig.metal].name + (rig.hottest > 30 ? `, ${this.celsius.toFixed(0)} °C` : "")
  }

  private get warm() {
    return warming(METALS[this.rig!.metal], this.celsius, this.rig!.hottest)
  }

  private get span() {
    return Math.max(20, this.warm * 0.7)
  }

  private tell(frame: Frame) {
    const rig = this.rig!
    const metal = METALS[rig.metal]
    const unit = AXES[rig.test][0].split(", ")[1]
    const digits = unit === "MPa" ? 0 : 1
    const lines: string[] = []
    if (rig.test === IMPACT) lines.push(`${Math.round(rig.energy * 100)}% of the hammer's energy absorbed`)
    else if (rig.test === FATIGUE) lines.push(rig.failed ? `Broke in cycle ${rig.cycles + 1}` : `Cycle ${rig.cycles + 1}`)
    else {
      if (this.yielded) lines.push(`Yield ${this.yielded.toFixed(0)}`)
      if (rig.peak > 0) lines.push(`Peak ${rig.peak.toFixed(digits)} ${unit}`)
      if (this.broke) lines.push(`Broke at ${this.broke.toFixed(1)} ${AXES[rig.test][1].split(", ")[1]}`)
    }
    const left = softening(metal, this.celsius, rig.hottest)
    const hot = this.celsius > 30
    if (!hot && left > 0.99 && rig.test === PULL) lines.push(`Handbook ${metal.yield} / ${metal.peak} MPa, ${metal.stretch}%`)
    if (metal.snap && (hot || left <= 0.99)) lines.push(`Yield strength at ${this.celsius.toFixed(0)} °C: ${(metal.yield * left).toFixed(0)} MPa`)
    if (metal.keeps < 1 && rig.hottest > 230) lines.push("The heat has softened it for good")
    const readings = { load: `${rig.measured.toFixed(1).replace("-", "−").replace("−0.0", "0.0")} ${rig.test === TWIST ? "N·m" : "kN"}`, temperature: `${this.celsius.toFixed(0)} °C` }
    const colors = frame.settings.view === 4 ? { stops: IRON_STOPS, low: `${this.celsius.toFixed(0)} °C`, high: `${(this.celsius + this.span).toFixed(0)} °C` } : undefined
    const value = `${rig.load.toFixed(digits)} ${unit}`
    if (frame.settings.graph === 2) {
      const strength = (item: typeof metal) => (item.yield * softening(item, this.celsius)) / item.density
      return frame.curve({
        points: [], axes: ["Strength for its weight, kN·m/kg", "Material"], value: `${this.celsius.toFixed(0)} °C`, readings, colors,
        note: "kN·m/kg, from handbook yield strength\nHeat changes the order",
        bars: METALS.map((item) => ({ name: item.name, value: strength(item), chosen: item === metal })).toSorted((a, b) => b.value - a.value),
      })
    }
    if (frame.settings.graph === 1 && rig.test === PULL) {
      const points = trueCurve(this.curve)
      const high = points.length ? points[points.length - 1] : 0
      return frame.curve({
        points, axes: ["True stress, MPa", "True strain, %"], value, readings, colors,
        note: `True stress ${high.toFixed(0)} MPa\nUses the thinner bar, up to the neck`, also: [{ name: "Test curve", points: this.curve.slice() }],
      })
    }
    const name = this.title
    frame.curve({ points: this.curve.slice(), axes: AXES[rig.test], value, readings, colors, note: lines.join("\n"), also: this.earlier.filter((run) => run.test === rig.test && run.name !== name).slice(-2) })
  }

  draw(frame: Frame) {
    const { gl } = this.device
    const { camera, settings, light, tint } = frame
    const rig = this.rig!
    const tall = rig.test === PULL || rig.test === TWIST || rig.test === FATIGUE
    const level = FLOOR[rig.test] - (rig.test === BEND || rig.test === IMPACT ? 1.2 : 0)
    let fine = false
    const drum = rig.test === DENT ? 2 : rig.test === CRUSH ? 1 : 0
    const tools = rig.shown
    const touch = Array.from({ length: 4 }, (_, i) => (tools[i * 8] === 1 && !drum ? [tools[i * 8 + 1], tools[i * 8 + 2], tools[i * 8 + 4], 0] : [0, 0, 0, 0]))
    if (rig.struck) touch[3] = rig.struck
    const state = {
      ...this.specimen.values(rig.body, drum, tall || rig.test === IMPACT),
      uTint: tint, uLimit: rig.limit, uShow: settings.view, uCelsius: this.celsius, uWarm: this.warm, uSpan: this.span, uGlass: METALS[rig.metal].snap === 0,
      uMarks: rig.test === PULL ? 1 : rig.test === TWIST ? 2 : 0, uFree: rig.pieces > 0, uPlain: 0,
      uPress: drum === 2 ? [tools[2], tools[4], 0, 18 * rig.limit] : [Math.min(16, tools[2] + 8), 0, 0, 18 * rig.limit * Math.min(1, Math.abs(rig.load) / Math.max(rig.peak, 1))],
      "uTools[0]": touch.flat(), "uDents[0]": Array.from({ length: 5 }, (_, i) => this.dents[i] ?? [0, 0, 0, 0]).flat(),
    }
    const parts = (skin: Program, chip: Program, tool: Program, clear: boolean, use: (program: Program) => Program) => {
      this.tools(use(tool), tall)
      use(skin)
      const draw = () => this.specimen.draw(skin, rig.body, fine, drum)
      if (clear) {
        gl.enable(gl.BLEND)
        gl.blendFuncSeparate(gl.ONE, gl.ONE_MINUS_SRC_ALPHA, gl.ONE, gl.ONE)
        gl.enable(gl.CULL_FACE)
        gl.cullFace(gl.FRONT)
        draw()
        gl.cullFace(gl.BACK)
      }
      draw()
      gl.disable(gl.CULL_FACE)
      if (rig.chips) {
        use(chip)
        this.crumbs.bind()
        gl.drawArraysInstanced(gl.TRIANGLES, 0, 12, rig.chips)
      }
      gl.disable(gl.BLEND)
      this.device.bare()
    }
    if (settings.view > 3) {
      const look = light.look()
      const room = light.room
      light.room = 0
      frame.backdrop(0)
      light.room = room
      this.device.bare()
      gl.enable(gl.DEPTH_TEST)
      const values = { ...state, ...light.look().world, uMatrix: look.matrix, uEye: look.eye }
      if (settings.view === 4) parts(this.skin, this.chip, this.tool, false, (program) => light.bind(program.use(values)))
      else {
        this.xray.use({ ...state, uMatrix: look.matrix, uEye: look.eye, uDense: 0.55 / (rig.test === DENT ? 16 : rig.test === CRUSH ? 12 : 7) })
        gl.enable(gl.BLEND)
        gl.blendFunc(gl.ONE, gl.ONE)
        gl.disable(gl.DEPTH_TEST)
        this.specimen.draw(this.xray, rig.body, true, drum)
        this.device.bare()
        this.tools(light.bind(this.tool.use(values)), tall)
        gl.disable(gl.BLEND)
      }
      return
    }
    const [skin, chip, tool] = this.shadows
    light.shine(tall ? 32 : 20, level, 0.14, (view, projection) => {
      const matrix = multiply(projection, view)
      parts(skin, chip, tool, false, (program) => program.use({ ...state, uPlain: 1, uMatrix: matrix }))
    })
    frame.backdrop(0.55, true)
    this.device.gl.enable(this.device.gl.DEPTH_TEST)
    const show = (look: Look) => parts(this.skin, this.chip, this.tool, !!state.uGlass, (program) => light.bind(program.use({ ...state, ...look.world, uMatrix: look.matrix, uEye: look.eye })))
    light.floor(show, tall ? [17, 17] : rig.test === BEND ? [28, 13.5] : rig.test === IMPACT ? [26, 13.5] : [18.5, 18.5])
    this.device.bare()
    fine = light.quality > 0.3
    show(light.look())
  }

  private model(name: string, make: () => Model) {
    let model = this.models.get(name)
    if (!model) {
      const { corners, order } = indexed(make())
      model = { stream: this.device.stream([3, 3, 3]), count: order.length }
      model.stream.write(corners, true)
      model.stream.index(order)
      this.models.set(name, model)
    }
    return model
  }

  private tools(program: Program, tall: boolean) {
    const { gl } = this.device
    const rig = this.rig!
    const floor = FLOOR[rig.test]
    const put = (name: string, make: () => Model, place: Vec3 = [0, 0, 0], turn = 0) => {
      const { stream, count } = this.model(name, make)
      program.use({ uPlace: place, uTurn: turn })
      stream.bind()
      gl.drawElements(gl.TRIANGLES, count, gl.UNSIGNED_INT, 0)
    }
    if (tall) {
      put("lower grip", lowerGrip)
      put("upper grip", upperGrip, [0, rig.grip, 0], rig.angle)
      return
    }
    if (rig.test === BEND || rig.test === IMPACT) put(`bed ${rig.test}`, () => bed(floor, rig.test === BEND ? 23 : 21))
    const tools = rig.shown
    for (let i = 0; i < 4; i++) {
      const [kind, x, y, z, radius] = tools.subarray(i * 8, i * 8 + 5)
      const place: Vec3 = [x, y, z]
      if (kind === 1 && i > 0) put(`anvil ${rig.test}`, () => anvil(radius, y - floor), place)
      if (kind === 1 && i === 0) rig.test === IMPACT ? put("hammer", hammer, place) : put("ram", ram, place)
      if (kind === 2) put("ball", () => ball(radius), place)
      if (kind === 3) put("upper plate", upperPlate, place)
      if (kind === 4) put(`lower plate ${radius}`, () => lowerPlate(radius), place)
    }
  }
}
