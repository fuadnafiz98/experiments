import type { Device, Program } from "../engine/gl"
import { HEAD, PALETTE } from "../engine/glsl"
import type { Kernel } from "../engine/kernel"
import { multiply, type Vec3 } from "../engine/math"
import { LIGHT, type Look } from "../engine/light"
import { BALL, BALL_SHADOW, BALL_SIZE, HEATED } from "../engine/metal"
import { METALS } from "./alloys"
import { AXES, BEND, CRUSH, DENT, FATIGUE, IMPACT, PULL, Rig, TWIST } from "./rig"
import { pitch } from "./elements"
import type { Frame, Scene } from "./scene"

const COLUMNS = 100
const ROWS = 100
const SIDES = 48
/** Height of the floor under the crush, bend, dent and impact tests. */
const STANDS: Record<number, number> = { [CRUSH]: -10.6, [BEND]: -14, [DENT]: -6.85, [IMPACT]: -14 }
const VIEWS = [[90, 0.45], [46, 1.1], [70, 1.3], [90, 0.45], [56, 1.3], [62, 1.3], [90, 0.45]]

const POINT_VERTEX = `${HEAD}${PALETTE}${HEATED}${BALL_SIZE}
uniform sampler2D uState;
uniform mat4 uView, uProjection;
uniform float uLimit, uShow, uCelsius, uGlass;
out vec3 vColor;
out vec3 vCentre;
out vec3 vGlow;
out float vRadius;
void main() {
  ivec2 at = ivec2((gl_VertexID * 2) % ${COLUMNS}, (gl_VertexID * 2) / ${COLUMNS});
  vec4 place = texelFetch(uState, at, 0);
  vec4 more = texelFetch(uState, at + ivec2(1, 0), 0);
  float stress = clamp(place.w / (18.0 * uLimit), 0.0, 1.6);
  float wear = clamp(more.y * 2.2, 0.0, 1.0);
  vec3 metal = mix(vec3(0.62, 0.68, 0.78), vec3(0.25, 0.75, 0.85), uGlass);
  vec3 c = metal;
  if (uShow < 0.5) c = mix(metal * 0.4, tint(0.62 + stress * 0.75) * 1.15, smoothstep(0.03, 0.3, stress));
  else if (uShow < 1.5) c = mix(metal * 0.45, tint(0.05 + wear * 0.8) * 1.3, smoothstep(0.02, 0.2, wear));
  if (more.w > 0.5) c = mix(c, vec3(0.16, 0.18, 0.24), 0.75);
  vColor = c;
  vGlow = heated(uCelsius) + tint(0.15 + more.z * 0.3) * more.z * more.z * 3.0;
  if (uShow < 0.5) vGlow += c * smoothstep(0.75, 1.3, stress) * 0.35;
  vec4 view = uView * vec4(place.xyz, 1.0);
  vCentre = view.xyz;
  vRadius = 0.56;
  gl_Position = uProjection * view;
  gl_PointSize = ballSize(vRadius, -view.z);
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
  if (uSize.z > 0.5) { at = at.xzy; normal = normal.xzy; }
  float c = cos(uTurn), s = sin(uTurn);
  at.xz = mat2(c, -s, s, c) * at.xz;
  normal.xz = mat2(c, -s, s, c) * normal.xz;
  vNormal = normal;
  vWorld = at + uPlace;
  gl_Position = uMatrix * vec4(vWorld, 1.0);
}`

const TOOL_FRAGMENT = `${HEAD}${PALETTE}${LIGHT}
in vec3 vNormal, vWorld, vLocal;
out vec4 color;
uniform vec3 uEye;
uniform float uBall;
void main() {
  vec3 n = normalize(vNormal);
  float grip = uBall > 0.5 ? 0.0 : smoothstep(0.55, 0.9, sin(vLocal.x * 24.0)) * step(0.97, vLocal.y) * step(abs(vLocal.z), 0.7);
  vec3 c = surface(mix(vec3(0.3, 0.32, 0.36), vec3(0.08), grip), 0.34, vWorld, n, normalize(uEye - vWorld));
  color = vec4(c, 1.0);
}`

const TOOL_SHADOW = `${HEAD}
void main() {}`

export class Lab implements Scene {
  orbit = { yaw: 0.5, pitch: 0.16, distance: 90, nearest: 24, farthest: 170, low: -0.6, high: 1.3, drift: 0.05, fov: 0.55, spread: 0.45 }
  bloom = 0.3
  settle = 90
  programs: Program[]
  private points: Program
  private tool: Program
  private shadows: Program[]
  private rig?: Rig
  private texture!: WebGLTexture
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
    this.points = device.program(POINT_VERTEX, BALL)
    this.tool = device.program(TOOL_VERTEX, TOOL_FRAGMENT)
    this.shadows = [device.program(POINT_VERTEX, BALL_SHADOW), device.program(TOOL_VERTEX, TOOL_SHADOW)]
    this.programs = [this.points, this.tool, ...this.shadows]
  }

  enter() {
    this.texture ??= this.device.texture(COLUMNS, ROWS, this.device.gl.RGBA32F, this.device.gl.NEAREST)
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
    const { gl } = this.device
    this.device.upload(this.texture, COLUMNS, ROWS, gl.RGBA, gl.FLOAT, rig.points)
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
    const level = tall ? -25.7 : STANDS[rig.test]
    const [points, tool] = this.shadows
    const state = { uTint: tint, uLimit: rig.limit, uShow: settings.view, uCelsius: settings.temperature, uGlass: METALS[rig.metal].snap === 0, uRough: 0.42 }
    frame.backdrop(0.55)
    light.shine(tall ? 32 : 20, level, 0.14, (view, projection, pixels) => {
      points.use({ ...state, uView: view, uProjection: projection, uPixels: pixels, uFlat: 1 }).texture("uState", 0, this.texture)
      gl.drawArrays(gl.POINTS, 0, rig.count)
      this.tools(tool.use({ uMatrix: multiply(projection, view) }), tall, level)
    })
    const show = (look: Look) => {
      light.bind(this.points.use({ ...state, ...look.space, uView: look.view, uProjection: camera.projection, uPixels: (0.5 * frame.height) / camera.tangent, uFlat: 0 }))
        .texture("uState", 0, this.texture)
      gl.drawArrays(gl.POINTS, 0, rig.count)
      this.tools(light.bind(this.tool.use({ ...look.world, uMatrix: look.matrix, uEye: look.eye, uTint: tint })), tall, level)
    }
    light.floor(show)
    this.device.bare()
    show(light.look())
  }

  private tools(program: Program, tall: boolean, level: number) {
    const { gl } = this.device
    const rig = this.rig!
    const put = (place: Vec3, size: Vec3, turn = 0, ball = false) => {
      program.use({ uPlace: place, uSize: size, uTurn: turn, uBall: ball })
      gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, (SIDES + 1) * 2, ball ? 16 : 5)
    }
    if (tall) {
      put([0, -23.4, 0], [6.6, 2.2, 0])
      put([0, 23.4 + rig.grip, 0], [6.6, 2.2, 0], rig.angle)
      return
    }
    for (let i = 0; i < 4; i++) {
      const [kind, x, y, z, radius] = rig.tools.subarray(i * 8, i * 8 + 5)
      if (kind === 1) {
        put([x, y, z], [radius, 6.5, 1])
        if (i > 0) for (const side of [-4.6, 4.6]) put([x, (y + level) / 2, z + side], [radius * 0.62, (y - level) / 2, 0])
      }
      if (kind === 2) put([x, y, z], [radius, radius, 0], 0, true)
      if (kind === 3) put([x, y + 1, z], [radius, 1, 0])
      if (kind === 4) put([x, y - 1, z], [radius, 1, 0])
    }
  }
}
