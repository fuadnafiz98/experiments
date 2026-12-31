import type { Device, Program, Target } from "../engine/gl"
import { HEAD, PALETTE, SCREEN } from "../engine/glsl"
import type { Block, Kernel } from "../engine/kernel"
import type { Frame, Scene } from "./scene"

const WIDTH = 480
const HEIGHT = 288
const SPAN = 1.6

const RELIEF = `
uniform sampler2D uField;
uniform float uClock;
float relief(vec4 f) {
  float age = clamp((uClock - f.z) * 0.45, 0.0, 1.0);
  float trunk = 0.45 + 0.55 * exp(-f.z * 0.9);
  float solid = smoothstep(0.02, 0.98, f.x);
  return solid * trunk * (0.55 + 0.45 * age) * 0.075;
}`

const VERTEX = `${HEAD}${RELIEF}
uniform mat4 uMatrix;
uniform float uStride;
out vec2 vPlace;
out vec3 vWorld;
void main() {
  vec2 grid = vec2(float(gl_VertexID >> 1), float(gl_InstanceID + (gl_VertexID & 1))) * uStride;
  vPlace = (grid + 0.5) / vec2(${WIDTH}.0, ${HEIGHT}.0);
  float h = relief(textureLod(uField, vPlace, 0.0));
  vWorld = vec3((vPlace.x - 0.5) * 2.0 * ${SPAN}, h, (vPlace.y - 0.5) * 2.0 * ${SPAN} * ${HEIGHT}.0 / ${WIDTH}.0);
  gl_Position = uMatrix * vec4(vWorld, 1.0);
}`

const SUN = "normalize(vec3(-0.6, 0.42, -0.5))"
/** Slopes and shadows change no faster than the crystals, so they need twice their grid and not every pixel of the screen. */
const FINER = 2
const SHADE = `${HEAD}${RELIEF}
in vec2 vUv;
out vec4 color;
uniform float uMode;
void main() {
  vec2 texel = 1.0 / vec2(${WIDTH}.0, ${HEIGHT}.0);
  float cell = 2.0 * ${SPAN} / ${WIDTH}.0;
  float hx = relief(textureLod(uField, vUv + vec2(texel.x, 0.0), 0.0)) - relief(textureLod(uField, vUv - vec2(texel.x, 0.0), 0.0));
  float hz = relief(textureLod(uField, vUv + vec2(0.0, texel.y), 0.0)) - relief(textureLod(uField, vUv - vec2(0.0, texel.y), 0.0));
  float high = relief(textureLod(uField, vUv, 0.0));
  vec3 sun = ${SUN};
  float lit = 1.0;
  if (uMode < 0.5) for (int i = 1; i <= 9; i++) {
    float reach = 0.012 * float(i);
    vec2 at = vUv + sun.xz * reach / vec2(2.0 * ${SPAN}, 2.0 * ${SPAN} * ${HEIGHT}.0 / ${WIDTH}.0);
    lit = min(lit, 1.0 - clamp((relief(textureLod(uField, at, 0.0)) - high - sun.y * reach) * 90.0 / float(i), 0.0, 1.0));
    if (lit <= 0.0) break;
  }
  color = vec4(vec2(hx, hz) / (2.0 * cell), lit, 1.0);
}`

const FRAGMENT = `${HEAD}${PALETTE}${RELIEF}
in vec2 vPlace;
in vec3 vWorld;
out vec4 color;
uniform sampler2D uNoise, uShade;
uniform vec3 uEye;
uniform float uMode;
vec3 heat(float t) {
  t = clamp(t, 0.0, 1.0);
  vec3 c = mix(vec3(0.02, 0.0, 0.16), vec3(0.45, 0.0, 0.75), smoothstep(0.0, 0.25, t));
  c = mix(c, vec3(1.3, 0.05, 0.25), smoothstep(0.2, 0.5, t));
  c = mix(c, vec3(1.5, 0.42, 0.02), smoothstep(0.45, 0.75, t));
  return mix(c, vec3(1.7, 1.25, 0.12), smoothstep(0.72, 1.0, t));
}
vec3 room(vec3 d) {
  float band = 0.5 + 0.5 * sin(d.x * 3.4 + d.z * 2.1);
  vec3 c = tint(0.1 + d.y * 0.45 + band * 0.3) * (0.25 + 0.75 * band);
  c += vec3(1.5) * smoothstep(0.9, 0.99, dot(d, normalize(vec3(-0.6, 0.75, -0.5))));
  c += tint(0.7) * 2.2 * smoothstep(0.86, 0.98, dot(d, normalize(vec3(0.7, 0.55, 0.2))));
  return c;
}
void main() {
  vec4 f = texture(uField, vPlace);
  vec3 shade = texture(uShade, vPlace).rgb;
  vec2 drift = vec2(0.0);
  float n1 = texture(uNoise, vPlace * vec2(1.7, 1.0) * 1.3 + drift).r;
  float n2 = texture(uNoise, vPlace * vec2(1.7, 1.0) * 1.3 - drift * 1.7 + vec2(n1 * 0.12, 0.3)).g;
  float solid = smoothstep(0.25, 0.75, f.x);
  float front = 4.0 * f.x * (1.0 - f.x);
  vec2 at = vPlace * vec2(1.7, 1.0) * 0.8 + drift * 1.5;
  float sx = texture(uNoise, at + vec2(0.02, 0.0)).r - texture(uNoise, at - vec2(0.02, 0.0)).r;
  float sy = texture(uNoise, at + vec2(0.0, 0.02)).r - texture(uNoise, at - vec2(0.0, 0.02)).r;
  vec2 wave = vec2(sx, sy) * 0.9 * (1.0 - solid);
  vec3 n = normalize(vec3(-shade.r - wave.x, 1.0, -shade.g - wave.y));
  vec3 v = normalize(uEye - vWorld);
  vec3 r = reflect(-v, n);
  vec3 sun = ${SUN};
  float lit = shade.b;
  float facing = max(dot(n, v), 0.0);
  float fresnel = 0.35 + 0.65 * pow(1.0 - facing, 4.0);
  vec3 c;
  if (uMode < 0.5) {
    float film = f.w * 1.9 + (1.0 - facing) * 0.75 + f.z * 0.22;
    vec3 metal = tint(film);
    vec3 crystal = metal * room(r) * (0.55 + fresnel) * 1.15 + metal * 0.1;
    float vein = pow(1.0 - abs(n1 * 2.0 - 1.0), 5.0);
    vec3 molten = tint(0.72 + n2 * 0.16 + vPlace.x * 0.22) * (0.05 + 0.24 * vein + 0.45 * f.y * f.y);
    molten += room(r) * 0.03;
    c = mix(molten, crystal, solid) * 1.0;
    c *= 0.35 + 0.65 * lit;
    c += metal * vec3(1.0, 0.94, 0.86) * 0.55 * max(dot(n, sun), 0.0) * lit * solid;
    c += tint(f.w * 1.9 + 0.5) * front * (0.3 + 2.2 * f.y * f.y);
  } else if (uMode < 1.5) {
    float level = abs(fract(f.y * 14.0) - 0.5) * 2.0;
    float shade = mix(1.0, pow(n.y, 3.0) * 0.8, solid);
    c = heat(f.y * 0.86) * shade * (0.6 + 0.6 * smoothstep(0.75, 1.0, level) * (1.0 - solid)) + tint(f.w * 1.9) * front * 0.5;
  } else {
    float ring = 0.5 + 0.5 * cos(f.z * 42.0);
    float slope = 1.0 - n.y;
    c = tint(f.w * 1.6 + f.z * 0.35) * (front * 2.6 + pow(slope, 0.7) * 1.3 + solid * 0.16 * pow(ring, 6.0) * 5.0);
    c += tint(0.3 + n2) * 0.015 * (1.0 - solid);
  }
  vec2 edge = smoothstep(vec2(0.012, 0.02), vec2(0.06, 0.1), min(vPlace, 1.0 - vPlace));
  color = vec4(min(c, vec3(4.0)) * edge.x * edge.y, 1.0);
}`

export class Dendrites implements Scene {
  orbit = { yaw: 0, pitch: 0.98, distance: 2.45, nearest: 0.9, farthest: 4.5, low: 0.3, high: 1.5, drift: 0.025, fov: 0.72 }
  bloom = 0.32
  settle = 300
  programs: Program[]
  private surface: Program
  private light: Program
  private shade!: Target
  private phase!: Block
  private heat!: Block
  private cosine!: Block
  private sine!: Block
  private born!: Block
  private grain!: Block
  private image!: Block
  private texture!: WebGLTexture
  private tick = 0
  private solid = 0
  private crystals = 0
  private cost = 0.8
  private waiting = 0
  private leaving = false

  constructor(private device: Device, private kernel: Kernel) {
    this.surface = device.program(VERTEX, FRAGMENT)
    this.light = device.program(SCREEN, SHADE)
    this.programs = [this.surface, this.light]
  }

  enter() {
    const { kernel, device } = this
    if (this.image) return
    ;[this.phase, this.heat, this.cosine, this.sine, this.born, this.grain] = Array.from({ length: 6 }, () => kernel.reserve(WIDTH * HEIGHT))
    this.image = kernel.reserve(WIDTH * HEIGHT * 2)
    this.texture = device.texture(WIDTH, HEIGHT, device.gl.RGBA16F, device.gl.LINEAR)
    this.shade = device.target(WIDTH * FINER, HEIGHT * FINER, true)
  }

  private get planes() {
    return [this.phase, this.heat, this.cosine, this.sine, this.born, this.grain]
  }

  private seed(x: number, y: number) {
    this.kernel.call("dendrites_seed", this.phase, this.cosine, this.sine, this.grain, x, y, 3, Math.random() * 6.28)
  }

  private restart(count: number) {
    const { kernel } = this
    this.tick = 0
    this.waiting = 0
    this.crystals = count
    this.leaving = false
    kernel.call("dendrites_clear", ...this.planes, 1)
    const turn = Math.random()
    for (let i = 0; i < count; i++) {
      const u = (turn + 0.5 + i * 0.7548776662) % 1
      const v = (turn * 0.7 + 0.5 + i * 0.5698402909) % 1
      this.seed(40 + u * (WIDTH - 80), 34 + v * (HEIGHT - 68))
    }
  }

  act(key: string, frame: Frame) {
    if (key === "restart") this.leave(frame)
  }

  private leave(frame: Frame) {
    if (this.leaving) return
    this.leaving = true
    frame.fadeThen(() => this.restart(frame.settings.crystals))
  }

  click(frame: Frame) {
    const { camera, pointer } = frame
    const ray = camera.ray(pointer.x, pointer.y)
    if (ray[1] > -0.01) return
    const t = -camera.eye[1] / ray[1]
    const x = ((camera.eye[0] + ray[0] * t) / (2 * SPAN) + 0.5) * WIDTH
    const y = ((camera.eye[2] + ray[2] * t) / ((2 * SPAN * HEIGHT) / WIDTH) + 0.5) * HEIGHT
    if (x < 8 || y < 8 || x > WIDTH - 8 || y > HEIGHT - 8) return
    this.seed(x, y)
  }

  update(frame: Frame) {
    const { settings, dt } = frame
    const { kernel, device } = this
    if (!this.crystals) this.restart(settings.crystals)
    if (this.crystals !== settings.crystals) this.leave(frame)
    if (dt > 0) {
      const steps = Math.max(1, Math.min(Math.round(settings.speed * dt * 60), Math.floor((3 + 4 * frame.detail) / this.cost)))
      const start = performance.now()
      const folds = settings.metal ? 6 : 4
      for (let i = 0; i < steps; i++)
        kernel.call("dendrites_step", ...this.planes, folds, (settings.cooling / 100) * 1.2, 0.1, this.tick++)
      this.cost += ((performance.now() - start) / steps - this.cost) * 0.1
      if (this.solid > 0.82 || this.tick > 9000) this.waiting += dt
      if (this.waiting > 5) this.leave(frame)
    }
    this.solid = kernel.call("dendrites_image", this.phase, this.heat, this.born, this.grain, this.image)
    device.upload(this.texture, WIDTH, HEIGHT, device.gl.RGBA, device.gl.HALF_FLOAT, kernel.halves(this.image))
    const { gl } = device
    gl.disable(gl.DEPTH_TEST)
    gl.disable(gl.BLEND)
    gl.bindFramebuffer(gl.FRAMEBUFFER, this.shade.frame)
    gl.viewport(0, 0, this.shade.width, this.shade.height)
    gl.invalidateFramebuffer(gl.FRAMEBUFFER, [gl.COLOR_ATTACHMENT0])
    this.light.use({ uClock: this.tick * 0.001, uMode: settings.view }).texture("uField", 0, this.texture)
    device.fill()
  }

  draw(frame: Frame) {
    const { device } = this
    const { gl } = device
    const { camera } = frame
    frame.backdrop(0.35)
    gl.enable(gl.DEPTH_TEST)
    const stride = frame.detail < 0.8 ? 2 : 1
    this.surface.use({
      uStride: stride,
      uMatrix: camera.matrix, uEye: camera.eye, uTint: frame.tint, uTime: frame.time,
      uClock: this.tick * 0.001, uMode: frame.settings.view,
    })
    this.surface.texture("uField", 0, this.texture).texture("uNoise", 1, frame.noise).texture("uShade", 2, this.shade.texture)
    device.bare()
    gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, (WIDTH / stride) * 2, HEIGHT / stride - 1)
  }
}
