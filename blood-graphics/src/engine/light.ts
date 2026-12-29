import type { Camera } from "./camera"
import type { Device, Program, Target } from "./gl"
import { HEAD, PALETTE, SCREEN } from "./glsl"
import { multiply, normalize, type Vec3 } from "./math"

const SIZE = 1024

/** One broad key light with soft shadows, a coloured rim light and a dim room. Needs `PALETTE`. */
export const LIGHT = `
uniform highp sampler2DShadow uShadow;
uniform mat4 uShadowMatrix;
uniform vec3 uSun, uUpward, uRim;
uniform float uReach, uQuality;
const vec3 KEY = vec3(1.0, 0.94, 0.86);
float dither() { return fract(52.9829189 * fract(dot(gl_FragCoord.xy, vec2(0.06711056, 0.00583715)))); }
float sunlight(vec3 p, vec3 n) {
  vec3 q = (uShadowMatrix * vec4(p + n * uReach * 0.014, 1.0)).xyz;
  if (any(lessThan(q, vec3(0.01))) || any(greaterThan(q, vec3(0.99)))) return 1.0;
  float turn = dither() * 6.2831853;
  float sum = 0.0;
  float taps = floor(mix(3.0, 8.0, uQuality));
  for (int i = 0; i < 8; i++) {
    if (float(i) >= taps) break;
    float r = sqrt((float(i) + 0.5) / taps) * 0.0075;
    float a = turn + float(i) * 2.39996323;
    sum += texture(uShadow, vec3(q.xy + vec2(cos(a), sin(a)) * r, q.z - 0.0015));
  }
  return sum / taps;
}
vec3 studio(vec3 r) {
  float up = dot(r, uUpward);
  vec3 c = tint(0.6 + up * 0.25) * (0.05 + 0.34 * smoothstep(-0.2, 0.9, up));
  c += tint(0.88) * 1.8 * smoothstep(0.78, 0.94, dot(r, uRim));
  return c;
}
vec3 surface(vec3 base, float rough, vec3 p, vec3 n, vec3 v) {
  float nl = max(dot(n, uSun), 0.0);
  float lit = nl > 0.0 ? sunlight(p, n) : 0.0;
  float nv = clamp(dot(n, v), 0.02, 1.0);
  float nh = max(dot(n, normalize(v + uSun)), 0.0);
  float a = rough * rough;
  float d = nh * nh * (a * a - 1.0) + 1.0;
  float spread = a * a / (3.14159265 * d * d);
  float mask = 0.5 / max(mix(2.0 * nl * nv, nl + nv, a), 0.05);
  vec3 mirror = base + (1.0 - base) * pow(1.0 - nv, 5.0) * (1.0 - rough);
  vec3 c = mirror * studio(reflect(-v, n)) + KEY * mirror * min(spread * mask, 6.0) * nl * lit * 2.2;
  return c + base * (0.03 + 0.09 * (0.5 + 0.5 * dot(n, uUpward)) + KEY * 0.62 * nl * lit);
}`

const FLOOR_VERTEX = `${HEAD}
uniform mat4 uMatrix;
uniform float uLevel, uReach;
out vec3 vWorld;
void main() {
  vec2 q = vec2(float(gl_VertexID & 1), float(gl_VertexID >> 1)) * 2.0 - 1.0;
  vWorld = vec3(q.x * uReach * 4.0, uLevel, q.y * uReach * 4.0);
  gl_Position = uMatrix * vec4(vWorld, 1.0);
}`

const FLOOR_FRAGMENT = `${HEAD}${PALETTE}${LIGHT}
in vec3 vWorld;
out vec4 color;
uniform vec3 uEye;
void main() {
  vec3 v = normalize(uEye - vWorld);
  float far = length(vWorld.xz) / uReach;
  float lit = sunlight(vWorld, vec3(0.0, 1.0, 0.0));
  float pool = exp(-far * far * 0.75);
  float edge = pow(1.0 - max(v.y, 0.0), 4.0);
  vec3 c = vec3(0.006, 0.007, 0.01) + (KEY * 0.075 + tint(0.62) * 0.02) * pool * lit;
  c += studio(reflect(-v, vec3(0.0, 1.0, 0.0))) * (0.03 + 0.2 * edge);
  color = vec4(c, (0.86 - 0.4 * edge) * smoothstep(3.4, 1.4, far));
}`

const AIR = `${HEAD}${PALETTE}${LIGHT}
in vec2 vUv;
out vec4 color;
uniform sampler2D uDepth;
uniform vec2 uLens, uShift, uPlanes, uStep;
uniform float uFar, uRays, uTall;
float away(vec2 uv) { return uPlanes.y / (textureLod(uDepth, uv, 0.0).r * 2.0 - 1.0 + uPlanes.x); }
vec3 place(vec2 uv, float z) { return vec3((uv * 2.0 - 1.0 + uShift) * uLens, -1.0) * z; }
vec3 spot(vec2 uv) {
  uv = (floor(uv / uStep) + 0.5) * uStep;
  return place(uv, away(uv));
}
void main() {
  vec2 here = (floor(vUv / uStep + 0.25) + 0.5) * uStep;
  vec3 p = spot(here);
  float z = -p.z;
  float turn = dither();
  float open = 1.0;
  if (z < uFar * 1.6) {
    vec3 r = spot(here + vec2(uStep.x, 0.0)) - p;
    vec3 l = p - spot(here - vec2(uStep.x, 0.0));
    vec3 u = spot(here + vec2(0.0, uStep.y)) - p;
    vec3 d = p - spot(here - vec2(0.0, uStep.y));
    vec3 n = normalize(cross(abs(r.z) < abs(l.z) ? r : l, abs(u.z) < abs(d.z) ? u : d));
    float wide = uReach * 0.16;
    float across = min(wide / z * uTall, 0.16);
    float sum = 0.0;
    float taps = floor(mix(5.0, 9.0, uQuality));
    for (int i = 0; i < 9; i++) {
      if (float(i) >= taps) break;
      float s = (float(i) + turn) / taps;
      float a = (float(i) * 2.39996323 + turn * 6.2831853);
      vec2 at = here + vec2(cos(a) * uLens.y / uLens.x, sin(a)) * s * across;
      vec3 to = spot(at) - p;
      float near = dot(to, to);
      sum += max(dot(to, n) - 0.02 * wide, 0.0) / (near + 0.02 * wide * wide) * smoothstep(wide * wide * 2.0, 0.0, near);
    }
    open = clamp(1.0 - sum / taps * wide * 1.8, 0.12, 1.0);
  }
  vec3 heading = place(vUv, 1.0);
  float start = uFar - uReach * 1.3;
  float stop = min(z, uFar + uReach * 1.6);
  float glow = 0.0;
  float marks = floor(mix(5.0, 12.0, uQuality));
  for (int i = 0; i < 12; i++) {
    if (float(i) >= marks) break;
    float t = mix(start, stop, (float(i) + turn) / marks);
    vec3 q = (uShadowMatrix * vec4(heading * max(t, 0.0), 1.0)).xyz;
    float beam = smoothstep(0.46, 0.08, length(q.xy - 0.5)) * step(0.0, q.z) * step(q.z, 1.0);
    if (beam > 0.0) glow += beam * texture(uShadow, vec3(q.xy, q.z - 0.0015));
  }
  glow *= max(stop - start, 0.0) / (uReach * 2.9) / marks;
  color = vec4((KEY * 0.7 + tint(0.62) * 0.3) * glow * uRays, open);
}`

const JOIN = `${HEAD}
in vec2 vUv;
out vec4 color;
uniform sampler2D uAir, uDepth;
uniform vec2 uStep, uPlanes;
float away(vec2 uv) { return uPlanes.y / (textureLod(uDepth, uv, 0.0).r * 2.0 - 1.0 + uPlanes.x); }
void main() {
  float z = away(vUv);
  vec4 sum = textureLod(uAir, vUv, 0.0) * 0.05;
  float total = 0.05;
  for (int i = 0; i < 8; i++) {
    float a = float(i) * 0.78539816 + 0.39;
    vec2 at = vUv + vec2(cos(a), sin(a)) * uStep * ((i & 1) == 0 ? 1.2 : 2.6);
    float w = exp(-abs(away(at) - z) / z * 60.0);
    sum += textureLod(uAir, at, 0.0) * w;
    total += w;
  }
  color = sum / total;
}`

const shift = new Float32Array([0.5, 0, 0, 0, 0, 0.5, 0, 0, 0, 0, 0.5, 0, 0.5, 0.5, 0.5, 1])

export type Look = { view: Float32Array; matrix: Float32Array; eye: Vec3; space: Record<string, number | Vec3 | Float32Array>; world: Record<string, number | Vec3 | Float32Array> }

/** The light of a scene: its shadow map, the floor that receives the shadow, contact shadows and visible rays. */
export class Light {
  used = false
  private quality = 1
  private floorProgram: Program
  private air: Program
  private join: Program
  private map: WebGLTexture
  private frame: WebGLFramebuffer
  private half?: Target
  private reach = 1
  private level = 0
  private rays = 0
  private sun: Vec3 = [0, 1, 0]
  private rim: Vec3 = [0, 0, 1]
  private matrix = new Float32Array(16)
  private camera!: Camera
  private tint!: Float32Array
  private output!: Target

  constructor(private device: Device) {
    const { gl } = device
    this.floorProgram = device.program(FLOOR_VERTEX, FLOOR_FRAGMENT)
    this.air = device.program(SCREEN, AIR)
    this.join = device.program(SCREEN, JOIN)
    this.map = device.texture(SIZE, SIZE, gl.DEPTH_COMPONENT24, gl.LINEAR)
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_COMPARE_MODE, gl.COMPARE_REF_TO_TEXTURE)
    this.frame = gl.createFramebuffer()
    gl.bindFramebuffer(gl.FRAMEBUFFER, this.frame)
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.DEPTH_ATTACHMENT, gl.TEXTURE_2D, this.map, 0)
    gl.drawBuffers([gl.NONE])
    gl.bindFramebuffer(gl.FRAMEBUFFER, null)
  }

  get programs() {
    return [this.floorProgram, this.air, this.join]
  }

  start(camera: Camera, tint: Float32Array, output: Target, quality: number) {
    Object.assign(this, { camera, tint, output, quality, used: false })
  }

  resize(width: number, height: number) {
    this.half?.dispose()
    this.half = this.device.target(Math.max(2, width >> 1), Math.max(2, height >> 1), true)
  }

  /**
   * Draws the shadow map. The light keeps its place beside the camera, as if the object turned on a stand.
   * `cast` draws every object that blocks light, with the view, the projection and the pixels per unit of the light.
   */
  shine(reach: number, level: number, rays: number, cast: (view: Float32Array, projection: Float32Array, pixels: number) => void) {
    const { gl } = this.device
    const { right, back } = this.camera
    const flat = normalize([back[0], 0, back[2]])
    const from = (side: number, up: number, front: number) => normalize([right[0] * side + flat[0] * front, up, right[2] * side + flat[2] * front])
    this.used = true
    this.reach = reach
    this.level = level
    this.rays = rays
    this.sun = from(-0.62, 1, 0.42)
    this.rim = from(0.85, 0.35, -0.55)
    const [x, y, z] = this.sun
    const side = normalize([z, 0, -x])
    const up: Vec3 = [y * side[2], z * side[0] - x * side[2], -y * side[0]]
    const view = new Float32Array([side[0], up[0], x, 0, 0, up[1], y, 0, side[2], up[2], z, 0, 0, 0, 0, 1])
    const projection = new Float32Array([1 / reach, 0, 0, 0, 0, 1 / reach, 0, 0, 0, 0, -0.4 / reach, 0, 0, 0, 0, 1])
    this.matrix = multiply(shift, multiply(projection, view))
    gl.bindFramebuffer(gl.FRAMEBUFFER, this.frame)
    gl.viewport(0, 0, SIZE, SIZE)
    gl.enable(gl.DEPTH_TEST)
    gl.depthMask(true)
    gl.clear(gl.DEPTH_BUFFER_BIT)
    this.device.bare()
    cast(view, projection, SIZE / 2 / reach)
    gl.bindFramebuffer(gl.FRAMEBUFFER, this.output.frame)
    gl.viewport(0, 0, this.output.width, this.output.height)
  }

  /** The camera, or its mirror image under the floor, with the light in both view space and world space. */
  look(mirrored = false): Look {
    const { camera, reach } = this
    const flip = mirrored ? -1 : 1
    const drop = mirrored ? 2 * this.level : 0
    const flipped = new Float32Array([1, 0, 0, 0, 0, flip, 0, 0, 0, 0, 1, 0, 0, drop, 0, 1])
    const { right, up, back, eye } = camera
    const home = new Float32Array([...right, 0, ...up, 0, ...back, 0, ...eye, 1])
    const turned = (a: Vec3): Vec3 => [right, up, back].map((axis) => axis[0] * a[0] + axis[1] * a[1] * flip + axis[2] * a[2]) as Vec3
    return {
      view: multiply(camera.view, flipped),
      matrix: multiply(camera.matrix, flipped),
      eye: [eye[0], eye[1] * flip + drop, eye[2]],
      space: { uShadowMatrix: multiply(this.matrix, multiply(flipped, home)), uSun: turned(this.sun), uRim: turned(this.rim), uUpward: turned([0, 1, 0]), uReach: reach, uQuality: this.quality },
      world: { uShadowMatrix: this.matrix, uSun: this.sun, uRim: this.rim, uUpward: [0, 1, 0], uReach: reach, uQuality: this.quality },
    }
  }

  bind(program: Program) {
    return program.texture("uShadow", 3, this.map)
  }

  /** Draws the mirror image first, then the floor over it. */
  floor(mirror: (look: Look) => void) {
    const { gl } = this.device
    const { camera } = this
    if (camera.eye[1] < this.level + this.reach * 0.02) return
    if (this.quality > 0.05) mirror(this.look(true))
    gl.enable(gl.BLEND)
    gl.blendFuncSeparate(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA, gl.ONE, gl.ONE)
    this.device.bare()
    this.bind(this.floorProgram.use({ ...this.look().world, uMatrix: camera.matrix, uLevel: this.level, uEye: camera.eye, uTint: this.tint }))
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4)
    gl.disable(gl.BLEND)
  }

  /** Adds contact shadows and the rays that the objects cut out of the light. */
  finish(depth: WebGLTexture) {
    const { device, camera, half, output } = this
    if (!this.used || !half) return
    const { gl } = device
    const planes = [camera.projection[10], camera.projection[14]]
    gl.disable(gl.DEPTH_TEST)
    gl.disable(gl.BLEND)
    gl.bindFramebuffer(gl.FRAMEBUFFER, half.frame)
    gl.viewport(0, 0, half.width, half.height)
    this.bind(this.air.use({
      ...this.look().space, uTint: this.tint, uPlanes: planes, uLens: [camera.tangent * camera.aspect, camera.tangent], uShift: camera.shift,
      uStep: [1 / output.width, 1 / output.height], uFar: camera.distance, uRays: this.rays, uTall: 0.5 / camera.tangent,
    })).texture("uDepth", 0, depth)
    device.fill()
    gl.bindFramebuffer(gl.FRAMEBUFFER, output.open)
    gl.viewport(0, 0, output.width, output.height)
    gl.enable(gl.BLEND)
    gl.blendFunc(gl.ONE, gl.SRC_ALPHA)
    this.join.use({ uStep: [1 / half.width, 1 / half.height], uPlanes: planes }).texture("uAir", 0, half.texture).texture("uDepth", 1, depth)
    device.fill()
    gl.disable(gl.BLEND)
  }
}
