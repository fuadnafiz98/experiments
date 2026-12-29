import type { Orbit } from "../engine/camera"
import type { Device, Program } from "../engine/gl"
import { HEAD, PALETTE, RANDOM } from "../engine/glsl"
import type { Kernel } from "../engine/kernel"
import { multiply, type Vec3 } from "../engine/math"
import { LIGHT, type Look } from "../engine/light"
import { HEATED } from "../engine/metal"
import { METALS } from "./alloys"
import { AXES, BEND, CRUSH, DENT, FATIGUE, FLOOR, IMPACT, PULL, Rig, TWIST } from "./rig"
import { pitch } from "./elements"
import type { Frame, Scene } from "./scene"

const SIDES = 48
const VIEWS = [[84, 0.45], [62, 1.1], [74, 1.3], [84, 0.45], [62, 1.3], [66, 1.3], [84, 0.45]]

const SKIN_VERTEX = `${HEAD}
layout(location = 0) in vec4 aPlace;
layout(location = 1) in vec4 aNormal;
layout(location = 2) in vec4 aFirst;
uniform mat4 uMatrix;
out vec3 vWorld, vNormal, vFirst;
out vec2 vState;
flat out float vFace;
void main() {
  vWorld = aPlace.xyz;
  vNormal = aNormal.xyz;
  vFirst = aFirst.xyz;
  vState = vec2(aPlace.w, aNormal.w);
  vFace = aFirst.w;
  gl_Position = uMatrix * vec4(vWorld, 1.0);
}`

/** Loose chips as small splinters that turn as they move. */
const CHIP_VERTEX = `${HEAD}
layout(location = 0) in vec4 aPlace;
uniform mat4 uMatrix;
out vec3 vWorld, vNormal, vFirst;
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
in vec3 vWorld, vNormal, vFirst;
in vec2 vState;
flat in float vFace;
out vec4 color;
uniform vec3 uEye;
uniform float uLimit, uShow, uCelsius, uGlass, uRound;
float grain(vec3 p) {
  vec3 i = floor(p), f = fract(p);
  f = f * f * (3.0 - 2.0 * f);
  return mix(mix(mix(hash(i), hash(i + vec3(1, 0, 0)), f.x), mix(hash(i + vec3(0, 1, 0)), hash(i + vec3(1, 1, 0)), f.x), f.y),
    mix(mix(hash(i + vec3(0, 0, 1)), hash(i + vec3(1, 0, 1)), f.x), mix(hash(i + vec3(0, 1, 1)), hash(i + vec3(1, 1, 1)), f.x), f.y), f.z);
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
  vec3 metal = chrome ? vec3(0.9, 0.91, 0.93) : vec3(0.5, 0.515, 0.54);
  float rough = 0.26;
  if (uShow > 3.5) {
    float hot = 0.12 + (uCelsius - 20.0) / 900.0 + 0.85 * (1.0 - exp(-vState.y * 4.5)) + (torn ? 0.08 : 0.0);
    color = vec4(iron(hot) * (0.72 + 0.28 * max(dot(n, v), 0.0)), 1.0);
    return;
  }
  if (torn) {
    if (dot(n, v) < 0.0) n = -n;
    n = normalize(n + (bumps(vFirst * 2.3) * 0.55 + bumps(vFirst * 7.0) * 0.5 * fine) * (1.0 - uGlass * 0.85));
    rough = 0.55;
    metal *= 0.55 + 0.45 * grain(vFirst * 5.0);
  } else if (chrome) {
    n = normalize(n + (bumps(vFirst * 1.9) * wear * 0.1 + bumps(vFirst * 0.3) * 0.035));
    rough = mix(0.04, 0.2, wear);
  } else {
    bool end = vFace > 0.5 && vFace < 2.5;
    float line = uRound > 0.5 ? (end ? length(vFirst.xz) : vFirst.y) : (end ? vFirst.z : vFirst.y + vFirst.z * 0.37);
    float cut = grain(vec3(line * 9.0, 3.0, 7.0)) + grain(vec3(line * 23.0, 1.0, 5.0)) * fine - 0.75;
    vec3 across = uRound > 0.5 ? (end ? vec3(normalize(vFirst.xz + 0.001), 0.0).xzy : vec3(0.0, 1.0, 0.0)) : (end ? vec3(0.0, 0.0, 1.0) : vec3(0.0, 1.0, 0.0));
    n = normalize(n + (across * cut * 0.1 + bumps(vFirst * 1.9) * wear * 0.16 + bumps(vFirst * 4.5) * wear * 0.12) * (1.0 - uGlass));
    rough = mix(0.24, 0.46, wear) + cut * 0.05;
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
  } else if (chrome && !torn) {
    float nl = max(dot(n, uSun), 0.0);
    c = metal * studio(reflect(-v, n), rough) * mix(0.55, 1.0, sunlight(vWorld, n)) * (uRoom > 1.5 ? 0.75 : 1.3) + KEY * 0.04 * nl;
  } else c = surface(metal, rough, vWorld, n, v);
  if (uShow > 1.5) {
    float level = uShow < 2.5 ? stress : clamp(vState.y * 2.2, 0.0, 1.0);
    vec3 paint = uShow < 2.5 ? tint(0.62 + level * 0.75) : tint(0.05 + level * 0.8);
    float cover = uShow < 2.5 ? smoothstep(0.03, 0.25, level) : smoothstep(0.02, 0.2, level);
    c = mix(c, surface(paint * 0.75, 0.4, vWorld, n, v) + paint * 0.12, cover * 0.9);
  }
  color = vec4(c + heated(uCelsius), uShow > 1.5 ? max(solid, 0.6) : solid);
}`

const TOOL_VERTEX = `${HEAD}
uniform mat4 uMatrix;
uniform vec3 uPlace, uSize;
uniform float uTurn, uBall;
out vec3 vNormal, vWorld, vLocal;
void main() {
  int step = gl_VertexID % 2;
  float angle = float(gl_VertexID / 2) / ${SIDES}.0 * 6.2831853;
  int ring = gl_InstanceID + step;
  vec2 p;
  vec2 n;
  if (uBall > 0.5) {
    float t = float(ring) / 16.0 * 3.14159265;
    p = vec2(sin(t), cos(t));
    n = p;
  } else {
    p = ring == 0 ? vec2(0.0, 1.0) : ring == 1 ? vec2(0.94, 1.0) : ring == 2 ? vec2(1.0, 0.92) : ring == 3 ? vec2(1.0, -0.92) : ring == 4 ? vec2(0.94, -1.0) : vec2(0.0, -1.0);
    n = gl_InstanceID == 0 ? vec2(0.0, 1.0) : gl_InstanceID == 4 ? vec2(0.0, -1.0) : gl_InstanceID == 1 ? vec2(0.7, 0.7) : gl_InstanceID == 3 ? vec2(0.7, -0.7) : vec2(1.0, 0.0);
  }
  vec3 at = vec3(cos(angle) * p.x * uSize.x, p.y * uSize.y, sin(angle) * p.x * uSize.x);
  vec3 normal = vec3(cos(angle) * n.x, n.y, sin(angle) * n.x);
  vLocal = vec3(angle, uSize.z > 0.5 ? 0.0 : p.x, p.y);
  if (uSize.z < 0.0) {
    vec2 q = vec2(cos(angle), sin(angle));
    q /= max(abs(q.x), abs(q.y));
    at = vec3(q.x * p.x * uSize.x, p.y * uSize.y, -q.y * p.x * uSize.z);
  }
  if (uSize.z > 0.5) { at = at.xzy; normal = normal.xzy; }
  float c = cos(uTurn), s = sin(uTurn);
  at.xz = mat2(c, -s, s, c) * at.xz;
  normal.xz = mat2(c, -s, s, c) * normal.xz;
  vNormal = normal;
  vWorld = at + uPlace;
  gl_Position = uMatrix * vec4(vWorld, 1.0);
}`

const TOOL_FRAGMENT = `${HEAD}${PALETTE}${LIGHT}${IRON}
in vec3 vNormal, vWorld, vLocal;
out vec4 color;
uniform vec3 uEye;
uniform vec3 uSize;
uniform float uBall, uShow, uCelsius;
void main() {
  vec3 n = normalize(vNormal);
  if (uSize.z < 0.0) {
    n = normalize(cross(dFdx(vWorld), dFdy(vWorld)));
    if (dot(n, uEye - vWorld) < 0.0) n = -n;
  }
  float grip = uSize.z != 0.0 || uBall > 0.5 || uSize.x < 5.0 || uSize.x > 8.0 ? 0.0 : smoothstep(0.55, 0.9, sin(vLocal.x * 24.0)) * step(0.97, vLocal.y) * step(abs(vLocal.z), 0.7);
  vec3 c = surface(mix(uSize.z < 0.0 ? vec3(0.16, 0.18, 0.22) : vec3(0.42, 0.43, 0.46), vec3(0.08), grip), uSize.z < 0.0 ? 0.38 : 0.2, vWorld, n, normalize(uEye - vWorld));
  if (uShow > 3.5) {
    float facing = abs(dot(n, normalize(uEye - vWorld)));
    c = uShow > 4.5 ? vec3(0.05, 0.12, 0.2) * (0.16 + pow(1.0 - facing, 2.0)) : iron(0.1 + 0.06 * facing + (uCelsius - 20.0) / 2400.0);
  }
  color = vec4(c, 1.0);
}`

const TOOL_SHADOW = `${HEAD}
void main() {}`

export class Lab implements Scene {
  orbit: Orbit = { yaw: 0.5, pitch: 0.16, distance: 90, nearest: 24, farthest: 170, low: -0.6, high: 1.3, drift: 0.02, fov: 0.55, spread: 0.45 }
  bloom = 0.3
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
    this.surface = device.stream([4, 4, 4])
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
    const level = FLOOR[rig.test]
    const state = {
      uTint: tint, uLimit: rig.limit, uShow: settings.view, uCelsius: settings.temperature, uGlass: METALS[rig.metal].snap === 0, uRound: rig.test !== BEND && rig.test !== IMPACT,
    }
    const parts = (skin: Program, chip: Program, tool: Program, clear: boolean, use: (program: Program) => Program) => {
      this.device.bare()
      this.tools(use(tool), tall, level)
      use(skin)
      this.surface.bind()
      if (clear) {
        gl.enable(gl.BLEND)
        gl.blendFuncSeparate(gl.ONE, gl.ONE_MINUS_SRC_ALPHA, gl.ONE, gl.ONE)
        gl.enable(gl.CULL_FACE)
        gl.cullFace(gl.FRONT)
        gl.drawArrays(gl.TRIANGLES, 0, rig.corners)
        gl.cullFace(gl.BACK)
      }
      gl.drawArrays(gl.TRIANGLES, 0, rig.corners)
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
        this.xray.use({ uMatrix: look.matrix, uEye: look.eye, uDense: 0.55 / (rig.test === DENT ? 16 : rig.test === CRUSH ? 12 : 7) })
        gl.enable(gl.BLEND)
        gl.blendFunc(gl.ONE, gl.ONE)
        gl.disable(gl.DEPTH_TEST)
        this.surface.bind()
        gl.drawArrays(gl.TRIANGLES, 0, rig.corners)
        this.device.bare()
        this.tools(light.bind(this.tool.use(values)), tall, level)
        gl.disable(gl.BLEND)
      }
      return
    }
    const [skin, chip, tool] = this.shadows
    frame.backdrop(0.55)
    light.shine(tall ? 32 : 20, level, 0.14, (view, projection) => {
      const matrix = multiply(projection, view)
      parts(skin, chip, tool, false, (program) => program.use({ uMatrix: matrix }))
    })
    const show = (look: Look) => parts(this.skin, this.chip, this.tool, !!state.uGlass, (program) => light.bind(program.use({ ...state, ...look.world, uMatrix: look.matrix, uEye: look.eye })))
    light.floor(show)
    this.device.bare()
    show(light.look())
  }

  /** Draws the tools. A size with a negative last value makes a block. */
  private tools(program: Program, tall: boolean, level: number) {
    const { gl } = this.device
    const rig = this.rig!
    const put = (place: Vec3, size: Vec3, turn = 0, ball = false) => {
      program.use({ uPlace: place, uSize: size, uTurn: turn, uBall: ball })
      gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, (SIDES + 1) * 2, ball ? 16 : 5)
    }
    if (tall) {
      const top = 21 + rig.grip
      put([0, -19.9, 0], [6.1, 1.6, 0])
      put([0, -23.2, 0], [7.4, 1.7, 0])
      put([0, -25.2, 0], [10, 0.45, -10])
      put([0, top - 1.1, 0], [6.1, 1.6, 0], rig.angle)
      put([0, top + 2.2, 0], [7.4, 1.7, 0], rig.angle)
      put([0, top + 14, 0], [2.6, 10.2, 0], rig.angle)
      return
    }
    for (let i = 0; i < 4; i++) {
      const [kind, x, y, z, radius] = rig.tools.subarray(i * 8, i * 8 + 5)
      if (kind === 1) {
        put([x, y, z], [radius, 6.5, 1])
        if (i > 0) put([x, (y - radius * 0.3 + level) / 2, z], [radius * 0.8, (y - radius * 0.3 - level) / 2, -5.6])
        else if (rig.test === IMPACT) {
          put([x, y + radius * 0.4 + 1.3, z], [radius * 0.85, 1.4, -6])
          put([x, y + 7.4, z], [5.6, 4, -6.4])
        } else {
          put([x, y + 3.6, z], [radius * 0.9, 3.2, -6])
          put([x, y + 16, z], [2.2, 10, 0])
        }
      }
      if (kind === 2) {
        put([x, y, z], [radius, radius, 0], 0, true)
        put([x, y + radius + 1.4, z], [radius * 0.86, 3, 0])
        put([x, y + radius + 13, z], [2, 9, 0])
      }
      if (kind === 3) {
        put([x, y + 1, z], [radius, 1, 0])
        put([x, y + 12, z], [4, 10, 0])
      }
      if (kind === 4) put([x, y - 1, z], [radius, 1, 0])
    }
  }
}
