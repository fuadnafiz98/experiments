import type { Orbit } from "../engine/camera"
import type { Device, Program } from "../engine/gl"
import { HEAD, PALETTE, RANDOM } from "../engine/glsl"
import type { Kernel } from "../engine/kernel"
import { multiply, type Vec3 } from "../engine/math"
import { LIGHT, type Look } from "../engine/light"
import { HEATED } from "../engine/metal"
import { METALS } from "./alloys"
import { AXES, BEND, CRUSH, DENT, FATIGUE, FLOOR, IMPACT, PULL, Rig, TWIST } from "./rig"
import { anvil, ball, bed, hammer, lowerGrip, lowerPlate, ram, upperGrip, upperPlate, type Model } from "./parts"
import { pitch } from "./elements"
import type { Frame, Scene } from "./scene"

const VIEWS = [[84, 0.45], [62, 1.1], [74, 1.3], [84, 0.45], [62, 1.3], [66, 1.3], [84, 0.45]]

/** Cuts every triangle of the surface into nine and moves the new corners onto the round shape. */
const SKIN_VERTEX = `${HEAD}
layout(location = 0) in vec4 aPlace0;
layout(location = 1) in vec4 aNormal0;
layout(location = 2) in vec4 aFirst0;
layout(location = 3) in vec4 aSide0;
layout(location = 4) in vec4 aPlace1;
layout(location = 5) in vec4 aNormal1;
layout(location = 6) in vec4 aFirst1;
layout(location = 7) in vec4 aSide1;
layout(location = 8) in vec4 aPlace2;
layout(location = 9) in vec4 aNormal2;
layout(location = 10) in vec4 aFirst2;
layout(location = 11) in vec4 aSide2;
uniform mat4 uMatrix;
uniform float uRound, uCuts;
out vec3 vWorld, vNormal, vFirst, vSide;
out vec2 vState;
flat out float vFace;
void main() {
  int row = int(sqrt(float(gl_VertexID / 3)) + 0.0001);
  int spot = gl_VertexID / 3 - row * row;
  int corner = gl_VertexID % 3;
  ivec2 at = ivec2(row, spot / 2);
  if ((spot & 1) == 0) at += corner == 0 ? ivec2(0) : corner == 1 ? ivec2(1, 0) : ivec2(1, 1);
  else at += corner == 0 ? ivec2(0) : corner == 1 ? ivec2(1, 1) : ivec2(0, 1);
  vec3 w = vec3(uCuts - float(at.x), float(at.x - at.y), float(at.y)) / uCuts;
  vec4 place = aPlace0 * w.x + aPlace1 * w.y + aPlace2 * w.z;
  vec4 normal = aNormal0 * w.x + aNormal1 * w.y + aNormal2 * w.z;
  vFirst = aFirst0.xyz * w.x + aFirst1.xyz * w.y + aFirst2.xyz * w.z;
  vSide = aSide0.xyz * w.x + aSide1.xyz * w.y + aSide2.xyz * w.z;
  if (uRound > 0.5) {
    float wide = dot(w, vec3(length(aFirst0.xz), length(aFirst1.xz), length(aFirst2.xz)));
    float now = length(vFirst.xz);
    float more = min(wide - now, 0.4);
    place.xyz += vSide * more / max(length(vSide), 0.3);
    vFirst.xz *= 1.0 + more / max(now, 0.1);
  }
  vWorld = place.xyz;
  vNormal = normal.xyz;
  vState = vec2(place.w, normal.w);
  vFace = aFirst0.w;
  gl_Position = uMatrix * vec4(vWorld, 1.0);
}`

/** Loose chips as small splinters that turn as they move. */
const CHIP_VERTEX = `${HEAD}
layout(location = 0) in vec4 aPlace;
uniform mat4 uMatrix;
out vec3 vWorld, vNormal, vFirst, vSide;
out vec2 vState;
flat out float vFace;
const vec3 TIPS[4] = vec3[4](vec3(1.0, 1.0, 1.0), vec3(1.0, -1.0, -1.0), vec3(-1.0, 1.0, -1.0), vec3(-1.0, -1.0, 1.0));
void main() {
  int side = gl_VertexID / 3;
  float n = float(gl_InstanceID);
  vec3 p = TIPS[(side + 1 + gl_VertexID % 3) % 4] * vec3(0.5 + fract(n * 0.37), 0.7, 0.4 + fract(n * 0.61));
  float a = n * 2.4 + aPlace.y * 0.9, b = n * 1.7 + (aPlace.x + aPlace.z) * 0.7;
  mat3 turn = mat3(cos(a), sin(a), 0.0, -sin(a), cos(a), 0.0, 0.0, 0.0, 1.0) * mat3(1.0, 0.0, 0.0, 0.0, cos(b), sin(b), 0.0, -sin(b), cos(b));
  vNormal = turn * -TIPS[side];
  vFirst = p + n;
  vSide = vec3(0.0);
  vWorld = aPlace.xyz + turn * p * aPlace.w;
  vState = vec2(0.0);
  vFace = 9.0;
  gl_Position = uMatrix * vec4(vWorld, 1.0);
}`

/** Adds up how much metal lies behind each pixel, as an X-ray does: far faces add their distance and near faces take it away. */
const XRAY_FRAGMENT = `${HEAD}
in vec3 vWorld, vNormal, vFirst;
in vec2 vState;
flat in float vFace;
out vec4 color;
uniform vec3 uEye;
uniform float uDense;
void main() {
  vec3 v = uEye - vWorld;
  float far = length(v);
  float rim = pow(1.0 - abs(dot(normalize(vNormal), v / far)), 3.0) * (vFace > 8.5 ? 1.6 : 0.5);
  color = vec4(vec3(0.3, 0.66, 1.0) * ((gl_FrontFacing ? -far : far) * uDense + rim * 0.05), 0.0);
}`

const IRON = `
vec3 iron(float t) {
  t = clamp(t, 0.0, 1.0);
  vec3 c = vec3(smoothstep(0.0, 0.55, t), smoothstep(0.3, 0.95, t), 0.48 * smoothstep(0.0, 0.25, t) * smoothstep(0.5, 0.2, t) + smoothstep(0.8, 1.0, t));
  return c * c * 1.5;
}`

const SKIN_FRAGMENT = `${HEAD}${PALETTE}${LIGHT}${HEATED}${RANDOM}${IRON}
in vec3 vWorld, vNormal, vFirst, vSide;
in vec2 vState;
flat in float vFace;
out vec4 color;
uniform vec3 uEye, uHalf;
uniform float uLimit, uShow, uCelsius, uGlass, uRound;
float grain(vec3 p) {
  vec3 i = floor(p), f = fract(p);
  f = f * f * (3.0 - 2.0 * f);
  return mix(mix(mix(hash(i), hash(i + vec3(1, 0, 0)), f.x), mix(hash(i + vec3(0, 1, 0)), hash(i + vec3(1, 1, 0)), f.x), f.y),
    mix(mix(hash(i + vec3(0, 0, 1)), hash(i + vec3(1, 0, 1)), f.x), mix(hash(i + vec3(0, 1, 1)), hash(i + vec3(1, 1, 1)), f.x), f.y), f.z);
}
/** Bends the direction close to an edge, so that the edge catches the light like a real broken edge. */
vec3 bevel(vec3 n) {
  if (vFace > 5.5) return n;
  const float WIDE = 0.2;
  if (uRound > 0.5) {
    if (vFace < 0.5 || vFace > 2.5) return n;
    float more = smoothstep(uHalf.x - WIDE, uHalf.x, length(vFirst.xz));
    return normalize(n + normalize(vSide) * more);
  }
  vec3 first = vFace < 0.5 ? vec3(1, 0, 0) : vFace < 1.5 ? vec3(0, 1, 0) : vFace < 2.5 ? vec3(0, -1, 0) : vFace < 3.5 ? vec3(-1, 0, 0) : vFace < 4.5 ? vec3(0, 0, 1) : vec3(0, 0, -1);
  vec3 a = abs(first.x) > 0.5 ? vec3(0, 0, 1) : vec3(1, 0, 0);
  vec3 b = cross(first, a);
  vec3 more = smoothstep(uHalf - WIDE, uHalf, abs(vFirst)) * sign(vFirst);
  vec3 side = normalize(vSide);
  return normalize(n + side * dot(more, a) + cross(n, side) * dot(more, b));
}
vec3 bumps(vec3 p) { return vec3(grain(p), grain(p + 17.3), grain(p + 41.7)) * 2.0 - 1.0; }
void main() {
  vec3 v = normalize(uEye - vWorld);
  vec3 n = normalize(vNormal);
  bool torn = vFace > 8.5;
  float wear = clamp(vState.y * 1.6, 0.0, 1.0);
  float stress = clamp(vState.x / (18.0 * uLimit), 0.0, 1.6);
  float fine = 1.0 - smoothstep(0.02, 0.09, length(fwidth(vFirst)));
  bool chrome = uShow > 0.5 && uShow < 1.5;
  vec3 metal = chrome ? vec3(0.93, 0.94, 0.95) : vec3(0.84, 0.85, 0.87);
  float rough = 0.2;
  vec3 streak = vec3(0.0);
  if (!torn) n = bevel(n);
  if (uShow > 3.5) {
    float hot = 0.12 + (uCelsius - 20.0) / 900.0 + 0.85 * (1.0 - exp(-vState.y * 4.5)) + (torn ? 0.08 : 0.0);
    color = vec4(iron(hot) * (0.72 + 0.28 * max(dot(n, v), 0.0)), 1.0);
    return;
  }
  if (torn) {
    if (dot(n, v) < 0.0) n = -n;
    n = normalize(n + (bumps(vFirst * 2.3) * 0.5 + bumps(vFirst * 7.0) * 0.4 * fine + bumps(vFirst * 19.0) * 0.35 * fine) * (1.0 - uGlass * 0.85));
    rough = 0.42;
    metal *= 0.45 + 0.4 * grain(vFirst * 5.0);
  } else if (chrome) {
    n = normalize(n + (bumps(vFirst * 1.9) * wear * 0.1 + bumps(vFirst * 0.3) * 0.035));
    rough = mix(0.04, 0.2, wear);
  } else {
    bool end = vFace > 0.5 && vFace < 2.5;
    vec3 side = normalize(vSide);
    float line = uRound > 0.5 ? (end ? length(vFirst.xz) : vFirst.y) : vFace > 3.5 || vFace > 0.5 && vFace < 2.5 ? dot(vFirst.yz, vec2(1.0)) : vFirst.y;
    vec3 across = uRound > 0.5 ? (end ? side : normalize(cross(n, cross(vec3(0.0, 1.0, 0.0), n)))) : normalize(cross(n, side));
    float thin = fwidth(line);
    float cut = (grain(vec3(line * 34.0, 3.0, 7.0)) - 0.5) * smoothstep(0.03, 0.008, thin) + (grain(vec3(line * 11.0, 9.0, 2.0)) - 0.5) * 0.35 * smoothstep(0.09, 0.03, thin);
    n = normalize(n + (across * cut * 0.055 + bumps(vFirst * 1.9) * wear * 0.09 + bumps(vFirst * 5.0) * wear * 0.09) * (1.0 - uGlass));
    streak = across * 0.13;
    rough = mix(0.17, 0.34, wear);
  }
  vec3 c;
  float solid = 1.0;
  if (uGlass > 0.5) {
    float edge = 0.04 + 0.96 * pow(1.0 - clamp(abs(dot(n, v)), 0.0, 1.0), 5.0);
    vec3 through = studio(refract(-v, n, 0.66), 0.05) * vec3(0.55, 0.9, 0.82);
    c = through * 0.3 + vec3(0.004, 0.02, 0.018) + studio(reflect(-v, n), 0.02) * edge * 1.6;
    solid = 0.22 + 0.7 * edge;
    if (torn) {
      c += vec3(0.1, 0.17, 0.16) * (0.3 + 0.7 * sunlight(vWorld, n)) * (0.5 + grain(vFirst * 4.0));
      solid = 0.6;
    }
  } else c = steel(metal, rough, vWorld, n, v, streak);
  if (uShow > 1.5) {
    float level = uShow < 2.5 ? stress : clamp(vState.y * 2.2, 0.0, 1.0);
    vec3 paint = uShow < 2.5 ? tint(0.62 + level * 0.75) : tint(0.05 + level * 0.8);
    float cover = uShow < 2.5 ? smoothstep(0.03, 0.25, level) : smoothstep(0.02, 0.2, level);
    c = mix(c, surface(paint * 0.75, 0.4, vWorld, n, v) + paint * 0.12, cover * 0.9);
  }
  color = vec4(c + heated(uCelsius), uShow > 1.5 ? max(solid, 0.6) : solid);
}`

const TOOL_VERTEX = `${HEAD}
layout(location = 0) in vec3 aPlace;
layout(location = 1) in vec3 aNormal;
layout(location = 2) in vec3 aLook;
uniform mat4 uMatrix;
uniform vec3 uPlace;
uniform float uTurn;
out vec3 vNormal, vWorld;
out vec2 vSpot;
flat out float vFinish;
void main() {
  float c = cos(uTurn), s = sin(uTurn);
  mat2 turn = mat2(c, -s, s, c);
  vec3 p = aPlace;
  vNormal = aNormal;
  p.xz = turn * p.xz;
  vNormal.xz = turn * vNormal.xz;
  vWorld = p + uPlace;
  vSpot = aLook.yz;
  vFinish = aLook.x;
  gl_Position = uMatrix * vec4(vWorld, 1.0);
}`

const TOOL_FRAGMENT = `${HEAD}${PALETTE}${LIGHT}${IRON}
in vec3 vNormal, vWorld;
in vec2 vSpot;
flat in float vFinish;
out vec4 color;
uniform vec3 uEye;
uniform float uShow, uCelsius, uTurn;
void main() {
  vec3 v = normalize(uEye - vWorld);
  vec3 n = normalize(vNormal);
  if (uShow > 3.5) {
    float facing = abs(dot(n, v));
    color = vec4(uShow > 4.5 ? vec3(0.05, 0.12, 0.2) * (0.12 + pow(1.0 - facing, 2.0)) : iron(0.1 + 0.06 * facing + (uCelsius - 20.0) / 2400.0), 1.0);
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
    vec3 around = normalize(vec3(-n.z, 0.0, n.x) + 0.0001);
    n = normalize(n + around * (slope.x + slope.y) + vec3(0.0, 1.0, 0.0) * (slope.x - slope.y));
    base = vec3(0.4, 0.41, 0.43);
    rough = 0.26;
  } else if (vFinish > 4.5) {
    float q = vSpot.y * 1.5 + atan(n.z, n.x) / 6.2831853;
    float clear = smoothstep(0.5, 0.2, fwidth(vSpot.y * 1.5));
    float slope = (abs(fract(q) - 0.5) * 4.0 - 1.0);
    n = normalize(n + vec3(0.0, (fract(q) < 0.5 ? 0.75 : -0.75) * smoothstep(1.0, 0.6, abs(slope)) * clear, 0.0));
    rough = 0.2;
  } else if (vFinish > 0.5 && vFinish < 1.5) streak = normalize(cross(n, vec3(0.31, 0.9, 0.3))) * 0.035;
  c = steel(base, rough, vWorld, n, v, streak);
  if (vFinish > 2.5 && vFinish < 3.5) {
    vec3 paint = vec3(0.95, 0.2, 0.025);
    c = steel(paint * 0.55, 0.28, vWorld, n, v, vec3(0.0)) + paint * (0.035 + 0.3 * max(dot(n, uSun), 0.0) * sunlight(vWorld, n));
  }
  color = vec4(c, 1.0);
}`

const TOOL_SHADOW = `${HEAD}
void main() {}`

export class Lab implements Scene {
  orbit: Orbit = { yaw: 0.5, pitch: 0.16, distance: 90, nearest: 24, farthest: 170, low: -0.6, high: 1.3, drift: 0.02, fov: 0.55, spread: 0.45 }
  bloom = 0.1
  settle = 90
  programs: Program[]
  private skin: Program
  private chip: Program
  private xray: Program
  private tool: Program
  private shadows: Program[]
  private rig?: Rig
  private surface: ReturnType<Device["stream"]>
  private crumbs: ReturnType<Device["stream"]>
  private models = new Map<string, { stream: ReturnType<Device["stream"]>; count: number }>()
  private shake = 0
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

  constructor(private device: Device, private kernel: Kernel) {
    this.skin = device.program(SKIN_VERTEX, SKIN_FRAGMENT)
    this.chip = device.program(CHIP_VERTEX, SKIN_FRAGMENT)
    this.tool = device.program(TOOL_VERTEX, TOOL_FRAGMENT)
    this.xray = device.program(SKIN_VERTEX, XRAY_FRAGMENT)
    this.shadows = [SKIN_VERTEX, CHIP_VERTEX, TOOL_VERTEX].map((vertex) => device.program(vertex, TOOL_SHADOW))
    this.programs = [this.skin, this.chip, this.tool, this.xray, ...this.shadows]
    this.surface = device.stream(Array(12).fill(4), 1)
    this.crumbs = device.stream([4], 1)
  }

  enter() {
    this.told = 0
  }

  private begin(frame: Frame) {
    const { settings } = frame
    this.rig ??= new Rig(this.kernel)
    this.rig.begin(settings.test, settings.metal)
    this.curve = []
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
    if (this.rig?.hit(frame.camera.eye, frame.camera.ray(frame.pointer.x, frame.pointer.y))) {
      this.struck = true
      this.ring(frame, 0.8)
    }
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
    if (rig.failed && !before.failed) this.shake = 1
    if (rig.knock > 7 && this.hush === 0) {
      this.ring(frame, Math.min(0.7, rig.knock / 45))
      this.shake = Math.max(this.shake, Math.min(0.5, rig.knock / 60))
      this.hush = 0.12
    }
    if (rig.failed && !before.failed) {
      frame.sounds.crack(glass ? 6500 : 2400, glass ? 0.7 : 0.35, 1, "break")
      this.ring(frame, 0.5)
      this.quiet = 0.3
    } else if (rig.test === IMPACT && Math.abs(rig.load) > 1 && Math.abs(before.load) <= 1 && !rig.failed) {
      this.ring(frame, 0.9)
      this.shake = 0.8
    }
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
      const steps = rig.test === IMPACT ? 1 : frame.detail < 0.55 ? 3 : 5
      const pull = rig.load
      const before = { broken: rig.broken, failed: rig.failed, load: rig.load }
      rig.step(steps, settings.temperature, this.hand ? (settings.load / 100) * rig.furthest : null)
      if (!this.hand && rig.test !== FATIGUE) {
        const share = Math.min(100, Math.round((rig.travel / rig.furthest) * 100))
        if (share >= this.sent + 2) frame.report("load", (this.sent = share))
      }
      this.listen(frame, before)
      this.note(pull)
      if (rig.finished) this.rest += dt
      if (this.rest > 4.5 && settings.repeat && !this.hand) this.leave(frame)
    }
    this.shake *= Math.exp(-dt * 7)
    const sway = this.shake * 0.35
    this.orbit.target = [Math.sin(frame.time * 61) * sway, Math.sin(frame.time * 47) * sway, 0]
    if (dt > 0) rig.wrap()
    this.surface.write(rig.surface)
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
    if (rig.test === PULL && frame.settings.temperature < 60) lines.push(`Handbook ${metal.yield} / ${metal.peak} MPa, ${metal.stretch}%`)
    frame.curve({ points: this.curve.slice(), axes: AXES[rig.test], value: `${rig.load.toFixed(digits)} ${unit}`, note: lines.join("\n") })
  }

  draw(frame: Frame) {
    const { gl } = this.device
    const { camera, settings, light, tint } = frame
    const rig = this.rig!
    const tall = rig.test === PULL || rig.test === TWIST || rig.test === FATIGUE
    const level = FLOOR[rig.test] - (rig.test === BEND || rig.test === IMPACT ? 1.2 : 0)
    let cuts = light.fine ? 2 : 1
    const state = {
      uTint: tint, uLimit: rig.limit, uShow: settings.view, uCelsius: settings.temperature, uGlass: METALS[rig.metal].snap === 0, uRound: rig.test !== BEND && rig.test !== IMPACT,
      uHalf: rig.test === BEND ? [21, 2.9, 3.6] : rig.test === IMPACT ? [18, 3.6, 3.6] : [rig.test === CRUSH ? 6.3 : rig.test === DENT ? 10.5 : 5.4, 0, 0],
    }
    const parts = (skin: Program, chip: Program, tool: Program, clear: boolean, use: (program: Program) => Program) => {
      this.tools(use(tool), tall)
      use(skin).use({ uCuts: cuts })
      const draw = () => gl.drawArraysInstanced(gl.TRIANGLES, 0, cuts * cuts * 3, rig.corners / 3)
      this.surface.bind()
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
        this.xray.use({ uCuts: 3, uRound: state.uRound, uMatrix: look.matrix, uEye: look.eye, uDense: 0.55 / (rig.test === DENT ? 16 : rig.test === CRUSH ? 12 : 7) })
        gl.enable(gl.BLEND)
        gl.blendFunc(gl.ONE, gl.ONE)
        gl.disable(gl.DEPTH_TEST)
        this.surface.bind()
        gl.drawArraysInstanced(gl.TRIANGLES, 0, 27, rig.corners / 3)
        this.device.bare()
        this.tools(light.bind(this.tool.use(values)), tall)
        gl.disable(gl.BLEND)
      }
      return
    }
    const [skin, chip, tool] = this.shadows
    frame.backdrop(0.55, true)
    light.shine(tall ? 32 : 20, level, 0.14, (view, projection) => {
      const matrix = multiply(projection, view)
      parts(skin, chip, tool, false, (program) => program.use({ uMatrix: matrix, uRound: state.uRound }))
    })
    const show = (look: Look) => parts(this.skin, this.chip, this.tool, !!state.uGlass, (program) => light.bind(program.use({ ...state, ...look.world, uMatrix: look.matrix, uEye: look.eye })))
    light.floor(show)
    this.device.bare()
    cuts = light.fine ? 3 : 2
    show(light.look())
  }

  private model(name: string, make: () => Model) {
    let model = this.models.get(name)
    if (!model) {
      const values = new Float32Array(make())
      model = { stream: this.device.stream([3, 3, 3]), count: values.length / 9 }
      model.stream.write(values, true)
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
      gl.drawArrays(gl.TRIANGLES, 0, count)
    }
    if (tall) {
      put("lower grip", lowerGrip)
      put("upper grip", upperGrip, [0, rig.grip, 0], rig.angle)
      return
    }
    if (rig.test === BEND || rig.test === IMPACT) put(`bed ${rig.test}`, () => bed(floor, rig.test === BEND ? 23 : 21))
    for (let i = 0; i < 4; i++) {
      const [kind, x, y, z, radius] = rig.tools.subarray(i * 8, i * 8 + 5)
      const place: Vec3 = [x, y, z]
      if (kind === 1 && i > 0) put(`anvil ${rig.test}`, () => anvil(radius, y - floor), place)
      if (kind === 1 && i === 0) rig.test === IMPACT ? put("hammer", hammer, place) : put("ram", ram, place)
      if (kind === 2) put("ball", () => ball(radius), place)
      if (kind === 3) put("upper plate", upperPlate, place)
      if (kind === 4) put(`lower plate ${radius}`, () => lowerPlate(radius), place)
    }
  }
}
