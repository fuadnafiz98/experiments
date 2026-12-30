import type { Device, Program } from "../engine/gl"
import { HEAD, PALETTE, RANDOM } from "../engine/glsl"
import type { Block, Kernel } from "../engine/kernel"
import type { Look } from "../engine/light"
import { BALL, BALL_SHADOW, BALL_SIZE } from "../engine/metal"
import { age, RECIPES } from "./alloys"
import type { Frame, Scene } from "./scene"

const SAMPLES = 256
const LINES = 3
const MOST = 40
const WIDE = 5.6
const DEEP = 4.4
const GAP = 0.36
const ACROSS = Math.round((2 * WIDE) / GAP)
const ALONG = Math.round((2 * DEEP) / (GAP * 0.866))
const LAYERS = 4
const BALLS = 26
/** Line pull that frees a needle, and the push in MPa that stands for one unit of stress. */
const HOLD = 1.8
const UNIT = 150

const SHARED = `${BALL_SIZE}
uniform sampler2D uLines;
uniform mat4 uView, uProjection;
out vec3 vColor;
out vec3 vCentre;
out vec3 vGlow;
out float vRadius;
void ball(vec3 p, float radius) {
  vec4 view = uView * vec4(p, 1.0);
  vCentre = view.xyz;
  vRadius = radius;
  gl_Position = uProjection * view;
  gl_PointSize = ballSize(radius, -view.z);
}`

const ATOM_VERTEX = `${HEAD}${PALETTE}${RANDOM}${SHARED}
uniform float uTime, uMg, uSi;
void main() {
  int layer = gl_VertexID / ${ACROSS * ALONG};
  int cell = gl_VertexID % ${ACROSS * ALONG};
  int row = cell / ${ACROSS};
  float shift = float(row & 1) * 0.5 + float(layer) * 0.5;
  vec3 p = vec3((float(cell % ${ACROSS}) + shift) * ${GAP} - ${WIDE.toFixed(2)}, -float(layer) * ${(GAP * 0.82).toFixed(3)}, float(row) * ${(GAP * 0.866).toFixed(4)} - ${DEEP.toFixed(2)} + float(layer) * ${(GAP * 0.289).toFixed(4)});
  float light = 0.0;
  if (layer == 0) {
    float home = p.x;
    int s = clamp(int((p.z + ${DEEP.toFixed(2)}) / ${(2 * DEEP).toFixed(2)} * ${SAMPLES}.0), 0, ${SAMPLES - 1});
    for (int k = 0; k < ${LINES}; k++) {
      float d = home - texelFetch(uLines, ivec2(s, k), 0).r;
      p.x += ${GAP} * (0.5 - atan(d / 0.26) / 3.14159265);
      float near = exp(-d * d / 0.12);
      p.y += 0.17 * near;
      light += near;
    }
    p.x = mod(p.x + ${WIDE.toFixed(2)}, ${(ACROSS * GAP).toFixed(3)}) - ${WIDE.toFixed(2)};
  }
  float pick = hash(vec3(float(cell), float(layer), 3.0));
  float mg = step(pick, uMg);
  float si = step(1.0 - uSi, pick);
  vec3 c = tint(0.6 + p.x * 0.028 + p.z * 0.02) * 0.45 + vec3(0.1, 0.12, 0.16);
  c = mix(c, tint(0.05) * 1.4, mg);
  c = mix(c, tint(0.35) * 1.4, si);
  c *= layer == 0 ? 1.0 : 0.55 / float(layer);
  vColor = c;
  vGlow = tint(0.42) * light * 0.55 + (mg + si) * c * 0.35;
  p.xz += 0.008 * vec2(sin(uTime * (5.0 + 7.0 * fract(pick * 7.3)) + pick * 60.0) + sin(uTime * (6.0 + 9.0 * fract(pick * 13.7)) + pick * 210.0), cos(uTime * (5.0 + 8.0 * fract(pick * 19.1)) + pick * 90.0) + cos(uTime * (7.0 + 6.0 * fract(pick * 29.3)) + pick * 330.0));
  float fade = smoothstep(0.0, 0.5, min(${WIDE.toFixed(2)} - abs(p.x), ${DEEP.toFixed(2)} - abs(p.z)) + 0.2);
  bool buried = layer > 0 && abs(p.x) < ${(WIDE - 1).toFixed(2)} && abs(p.z) < ${(DEEP - 1).toFixed(2)};
  ball(p, 0.178 * fade);
  if (buried) gl_Position = vec4(2.0, 2.0, 2.0, 1.0);
}`

const NEEDLE_VERTEX = `${HEAD}${PALETTE}${SHARED}
uniform vec4 uNeedles[${MOST}];
void main() {
  vec4 needle = uNeedles[gl_InstanceID];
  int j = gl_VertexID / 2;
  float side = float(gl_VertexID & 1);
  float a = float(j) * 0.95 + side * 3.14159265;
  vec3 p = vec3(needle.x + cos(a) * 0.12, -0.75 + float(j) * 0.15, needle.y + sin(a) * 0.12);
  vColor = side > 0.5 ? tint(0.05) * 1.3 : tint(0.35) * 1.3;
  vGlow = vColor * (0.25 + 1.8 * needle.w);
  ball(p, needle.z * 0.135);
}`

const LINE_VERTEX = `${HEAD}
uniform sampler2D uLines;
uniform mat4 uMatrix;
uniform vec3 uEye;
out float vSide;
out float vFade;
void main() {
  int i = gl_VertexID >> 1;
  float side = float(gl_VertexID & 1) * 2.0 - 1.0;
  float x = texelFetch(uLines, ivec2(i, gl_InstanceID), 0).r;
  float next = texelFetch(uLines, ivec2(min(i + 1, ${SAMPLES - 1}), gl_InstanceID), 0).r;
  float z = (float(i) + 0.5) / ${SAMPLES}.0 * ${(2 * DEEP).toFixed(2)} - ${DEEP.toFixed(2)};
  vec3 p = vec3(x, 0.24, z);
  vec3 across = normalize(cross(vec3(next - x, 0.0, ${((2 * DEEP) / SAMPLES).toFixed(5)}), uEye - p));
  vSide = side;
  vFade = smoothstep(0.0, 0.6, ${WIDE.toFixed(2)} - abs(x));
  gl_Position = uMatrix * vec4(p + across * side * 0.13, 1.0);
}`

const LINE_FRAGMENT = `${HEAD}${PALETTE}
in float vSide;
in float vFade;
out vec4 color;
void main() {
  float d = abs(vSide);
  color = vec4((tint(0.42) * exp(-d * d * 5.0) * 1.6 + vec3(1.6) * smoothstep(0.28, 0.1, d)) * vFade, 1.0);
}`

export class Slip implements Scene {
  orbit = { yaw: 0.25, pitch: 0.82, distance: 13.5, nearest: 5, farthest: 24, low: 0.12, high: 1.5, drift: 0.015, fov: 0.72, spread: 1.0 }
  bloom = 0.36
  settle = 200
  programs: Program[]
  private atoms: Program
  private needle: Program
  private line: Program
  private shadows: Program[]
  private lines!: Block
  private spare!: Block
  private needles!: Block
  private passed!: Block
  private texture!: WebGLTexture
  private uniform = new Float32Array(MOST * 4)
  private grown: number[][] = []
  private placed: number[][] = []
  private made = ""
  private recipe = 1
  private crossed = 0
  private told = 0
  private stuck = 0

  constructor(private device: Device, private kernel: Kernel) {
    this.atoms = device.program(ATOM_VERTEX, BALL)
    this.needle = device.program(NEEDLE_VERTEX, BALL)
    this.line = device.program(LINE_VERTEX, LINE_FRAGMENT)
    this.shadows = [device.program(ATOM_VERTEX, BALL_SHADOW), device.program(NEEDLE_VERTEX, BALL_SHADOW)]
    this.programs = [this.atoms, this.needle, this.line, ...this.shadows]
  }

  enter() {
    this.told = 0
    if (this.lines) return
    const { kernel, device } = this
    this.lines = kernel.reserve(SAMPLES * LINES)
    this.spare = kernel.reserve(SAMPLES)
    this.needles = kernel.reserve(MOST * 4)
    this.passed = kernel.reserve(MOST * LINES)
    this.texture = device.texture(SAMPLES, LINES, device.gl.R32F, device.gl.NEAREST)
    const lines = kernel.floats(this.lines)
    for (let k = 0; k < LINES; k++) lines.fill(-WIDE - 0.4 - k * 3.2, k * SAMPLES, (k + 1) * SAMPLES)
  }

  act() {
    this.placed = []
    this.made = ""
  }

  click(frame: Frame) {
    const { camera, pointer } = frame
    const ray = camera.ray(pointer.x, pointer.y)
    const t = -camera.eye[1] / ray[1]
    const x = camera.eye[0] + ray[0] * t
    const z = camera.eye[2] + ray[2] * t
    if (t < 0 || Math.abs(x) > WIDE - 0.3 || Math.abs(z) > DEEP - 0.2) return
    this.placed.push([x, z, 1.15])
    if (this.placed.length > MOST / 2) this.placed.shift()
    this.made = ""
  }

  private plant(needles: number, size: number) {
    const count = Math.round(Math.min(1.7, needles) * 14)
    this.grown = Array.from({ length: Math.min(count, MOST - this.placed.length) }, (_, i) => [
      (((i * 0.7548776662 + 0.31) % 1) * 2 - 1) * (WIDE - 1.1), (((i * 0.5698402909 + 0.17) % 1) * 2 - 1) * (DEEP - 0.35), size,
    ])
    const all = [...this.grown, ...this.placed]
    const store = this.kernel.floats(this.needles)
    store.fill(0)
    this.uniform.fill(0)
    const lines = this.kernel.floats(this.lines)
    const passed = this.kernel.floats(this.passed)
    all.forEach(([x, z, wide], i) => {
      const sample = Math.min(SAMPLES - 1, Math.floor(((z + DEEP) / (2 * DEEP)) * SAMPLES))
      store.set([x - 0.22, sample, Math.round(4 * wide), 0], i * 4)
      this.uniform.set([x, z, wide, 0], i * 4)
      for (let k = 0; k < LINES; k++) passed[k * MOST + i] = lines[k * SAMPLES + sample] > x - 0.2 ? 2 : 0
    })
  }

  update(frame: Frame) {
    const { settings, dt } = frame
    const { kernel, device } = this
    if (settings.recipe !== this.recipe) {
      this.recipe = settings.recipe
      frame.report("mg", RECIPES[this.recipe].mg)
      frame.report("si", RECIPES[this.recipe].si)
    }
    const aged = age(settings.mg, settings.si, settings.celsius, settings.hours)
    const key = [settings.mg, settings.si, settings.celsius, settings.hours, this.placed.length].join()
    if (key !== this.made) {
      this.plant(aged.needles, aged.size)
      this.made = key
      this.told = 0
    }
    if (dt > 0) {
      const push = Math.max(0, settings.push - 40) / UNIT
      kernel.call("slip_step", this.lines, this.spare, this.needles, this.passed, SAMPLES, push, HOLD, 2 * DEEP, dt * 0.85)
    }
    const lines = kernel.floats(this.lines)
    const passed = kernel.floats(this.passed)
    let stuck = 0
    let freed = 0
    for (let k = 0; k < LINES; k++) {
      const line = lines.subarray(k * SAMPLES, (k + 1) * SAMPLES)
      if (Math.min(...line) > WIDE + 0.5) {
        const last = Math.min(-WIDE - 0.6, Math.min(...lines) - 3.2)
        line.fill(last)
        passed.fill(0, k * MOST, (k + 1) * MOST)
        this.crossed++
      }
    }
    for (let i = 0; i < MOST; i++) {
      let held = 0
      for (let k = 0; k < LINES; k++) if (passed[k * MOST + i] === 1) held = 1
      if (!held && this.uniform[i * 4 + 3] > 0.5) freed++
      stuck += held
      if (!held && this.uniform[i * 4 + 3] > 0.5) this.uniform[i * 4 + 3] = 0.49
      this.uniform[i * 4 + 3] += (held - this.uniform[i * 4 + 3]) * Math.min(1, dt * 8)
    }
    if (freed && dt > 0) frame.sounds.crack(5200, 0.05, 0.25, "tick")
    this.stuck = stuck
    device.upload(this.texture, SAMPLES, LINES, device.gl.RED, device.gl.FLOAT, lines)
    if (!this.told || frame.time - this.told > 0.4) {
      this.told = frame.time
      const points: number[] = []
      for (let i = 0; i <= 48; i++) points.push(i, age(settings.mg, settings.si, settings.celsius, i).strength)
      frame.curve({
        points, axes: ["Estimated strength, MPa", "Ageing, h"], value: `${aged.strength.toFixed(0)} MPa`,
        note: `${this.stuck} needles holding\n${this.crossed} lines crossed`, mark: settings.hours,
      })
    }
  }

  draw(frame: Frame) {
    const { device } = this
    const { gl } = device
    const { camera, settings, light, tint } = frame
    const loose = 1 - Math.min(1, age(settings.mg, settings.si, settings.celsius, settings.hours).needles) * 0.8
    const state = { uTint: tint, uTime: frame.time, uMg: settings.mg * 0.011 * loose, uSi: settings.si * 0.0096 * loose, uRough: 0.4, uNeedles: this.uniform }
    const balls = (programs: Program[], shared: Parameters<Program["use"]>[0], bind: (program: Program) => Program) => {
      bind(programs[0].use({ ...state, ...shared })).texture("uLines", 0, this.texture)
      gl.drawArrays(gl.POINTS, 0, ACROSS * ALONG * LAYERS)
      bind(programs[1].use({ ...state, ...shared }))
      gl.drawArraysInstanced(gl.POINTS, 0, BALLS, this.grown.length + this.placed.length)
    }
    light.shine(7.6, -1.35, 0.07, (view, projection, pixels) =>
      balls(this.shadows, { uView: view, uProjection: projection, uPixels: pixels, uFlat: 1 }, (program) => program))
    frame.backdrop(0.55, true)
    gl.enable(gl.DEPTH_TEST)
    const show = (look: Look) =>
      balls([this.atoms, this.needle], { ...look.space, uView: look.view, uProjection: camera.projection, uPixels: (0.5 * frame.height) / camera.tangent, uFlat: 0 }, (program) => light.bind(program))
    light.floor(show)
    device.bare()
    show(light.look())
    gl.enable(gl.BLEND)
    gl.blendFunc(gl.ONE, gl.ONE)
    gl.depthMask(false)
    this.line.use({ uMatrix: camera.matrix, uEye: camera.eye, uTint: tint }).texture("uLines", 0, this.texture)
    gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, SAMPLES * 2, LINES)
    gl.depthMask(true)
    gl.disable(gl.BLEND)
  }
}
