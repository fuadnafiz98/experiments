import type { Camera } from "./camera"
import type { Device, Program, Target } from "./gl"
import { HEAD, PALETTE, RANDOM, SCREEN } from "./glsl"
import { multiply, normalize, type Vec3 } from "./math"


/** One broad key light with soft shadows, a coloured rim light and a dim room. Needs `PALETTE`. */
export const LIGHT = `
uniform highp sampler2DShadow uShadow;
uniform highp sampler2D uBlockers;
uniform mat4 uShadowMatrix;
uniform vec3 uSun, uUpward, uRim;
uniform float uReach, uNarrow, uQuality, uRoom, uFine;
const vec3 KEY = vec3(1.0, 0.94, 0.86);
/** A turn by the golden angle, which spreads readings evenly over a disc. */
const mat2 GOLDEN = mat2(-0.73736888, 0.67549029, -0.67549029, -0.73736888);
const vec3 HAZARD = vec3(1.0, 0.65, 0.015);
/** Black (0) and yellow (1) stripes of equal width, blended where they are too fine to see. */
float stripes(float q) {
  float thin = fwidth(q);
  float wave = abs(fract(q) - 0.5) * 2.0;
  return mix(smoothstep(0.5 - thin, 0.5 + thin, wave), 0.5, smoothstep(0.35, 0.8, thin));
}
float dither() { return fract(52.9829189 * fract(dot(gl_FragCoord.xy, vec2(0.06711056, 0.00583715)))); }
float shaded(vec3 p, vec3 n) {
  vec3 q = (uShadowMatrix * vec4(p + n * uReach * uNarrow * 0.014, 1.0)).xyz;
  if (any(lessThan(q, vec3(0.01))) || any(greaterThan(q, vec3(0.99)))) return 1.0;
  bool soft = uQuality > 0.35;
  float turn = soft ? dither() * 6.2831853 : 0.6;
  float sum = 0.0;
  float wide = 0.0014;
  if (soft) {
    float gap = 0.0, met = 0.0;
    vec2 way = vec2(cos(turn), sin(turn));
    for (int i = 0; i < 6; i++) {
      float r = sqrt((float(i) + 0.5) / 6.0) * 0.022;
      float z = textureLod(uBlockers, q.xy + way * r, 0.0).r;
      way = GOLDEN * way;
      if (z < q.z - 0.002 * uNarrow) { gap += q.z - z; met += 1.0; }
    }
    if (met < 0.5) return 1.0;
    wide = clamp(gap / met * 0.5 / uNarrow, 0.0012, 0.022);
    if (met > 5.5 && wide < 0.011) return 0.0;
  }
  float taps = soft ? floor(mix(6.0, 14.0, uQuality * uQuality)) : 4.0;
  vec2 way = vec2(cos(turn), sin(turn));
  for (int i = 0; i < 14; i++) {
    if (float(i) >= taps) break;
    float r = sqrt((float(i) + 0.5) / taps) * wide;
    sum += texture(uShadow, vec3(q.xy + way * r, q.z - 0.0015 * uNarrow));
    way = GOLDEN * way;
  }
  return sum / taps;
}
float known = -1.0;
/** Sunlight at the pixel. It is worked out once, although several materials ask for it. */
float sunlight(vec3 p, vec3 n) {
  if (known < 0.0) known = shaded(p, n);
  return known;
}
float panel(vec3 r, vec3 towards, vec2 size, float soft) {
  float ahead = dot(r, towards);
  if (ahead <= 0.05) return 0.0;
  vec3 side = normalize(cross(uUpward, towards));
  vec2 q = abs(vec2(dot(r, side), dot(r, cross(towards, side))) / ahead);
  vec2 edge = smoothstep(size + soft, max(size - soft, 0.0), q);
  return edge.x * edge.y;
}
vec3 studio(vec3 r, float rough) {
  float up = dot(r, uUpward);
  float soft = 0.05 + rough * 0.9;
  if (uRoom > 0.5) {
    vec3 c = mix(vec3(0.05, 0.036, 0.026), vec3(0.03, 0.036, 0.05), smoothstep(-0.3, 0.6, up)) * (1.0 + smoothstep(0.2, -0.6, up));
    float ahead = dot(r, uRim);
    vec3 side = normalize(cross(uUpward, uRim));
    vec2 q = vec2(dot(r, side), up) / max(ahead, 0.05);
    vec2 bars = smoothstep(vec2(-rough), vec2(0.08 + rough * 1.2), 1.0 - abs(fract(q * vec2(3.0, 2.6)) - 0.5) * 2.0);
    c += vec3(0.62, 0.8, 1.0) * 2.0 * panel(r, normalize(uRim + uUpward * 0.35), vec2(0.62, 0.42), soft) * mix(bars.x * bars.y, 0.8, smoothstep(0.2, 0.6, rough)) / (1.0 + rough);
    c += vec3(1.0, 0.75, 0.5) * 2.9 * panel(r, uSun, vec2(0.3, 0.3), soft) / (1.0 + rough * 1.6);
    vec3 lamp = normalize(uSun * 0.35 - uRim * 0.8 + uUpward * 0.3);
    return c + vec3(1.0, 0.5, 0.2) * 1.4 * panel(r, lamp, vec2(0.06, 0.7), soft);
  }
  vec3 c = tint(0.6 + up * 0.25) * (0.04 + 0.26 * smoothstep(-0.1, 0.95, up));
  c *= mix(0.35, 1.0, smoothstep(0.0, 0.16 + rough * 0.6, abs(up + 0.04)));
  c += KEY * 0.05 * smoothstep(0.0, -0.7, up);
  c += KEY * 2.1 * panel(r, uSun, vec2(0.5, 0.36), soft) / (1.0 + rough * 1.4);
  c += mix(vec3(1.0), tint(0.88), 0.7) * 1.7 * panel(r, uRim, vec2(0.12, 0.9), soft) / (1.0 + rough * 1.4);
  vec3 fill = normalize(uUpward * 0.25 - uRim);
  c += vec3(0.75, 0.85, 1.0) * 0.5 * panel(r, fill, vec2(0.1, 0.7), soft);
  return c;
}
vec3 studio(vec3 r) { return studio(r, 0.35); }
/** Surroundings for polished metal: bright panels with sharp edges in a dark room. */
vec3 stage(vec3 r, float rough) {
  if (uRoom > 0.5) return studio(r, rough) * 1.15;
  float up = dot(r, uUpward);
  float soft = 0.02 + rough * 0.8;
  vec3 c = mix(vec3(0.02, 0.022, 0.028), vec3(0.085, 0.095, 0.12), smoothstep(-0.1, 1.0, up));
  c = mix(c, vec3(0.05, 0.052, 0.058), smoothstep(0.02 + soft * 0.4, -0.06 - soft * 0.4, up));
  c += vec3(0.1, 0.11, 0.13) * exp(-up * up * mix(140.0, 12.0, rough));
  float weaker = 1.0 + rough * 1.3;
  float fade = 0.35 + 0.65 * smoothstep(0.2, 1.0, up);
  c += vec3(1.0, 0.965, 0.92) * 1.95 * fade * panel(r, uSun, vec2(0.62, 0.5), soft) / weaker;
  c += vec3(0.82, 0.9, 1.0) * 1.7 * panel(r, uRim, vec2(0.1, 1.2), soft) / weaker;
  vec3 left = normalize(uUpward * 0.12 - uRim);
  c += vec3(0.95, 0.97, 1.0) * 1.05 * panel(r, left, vec2(0.13, 1.0), soft) / weaker;
  vec3 front = normalize(cross(uUpward, uRim));
  c += vec3(1.0, 0.98, 0.95) * 0.4 * (panel(r, normalize(front + uUpward * 0.35), vec2(0.7, 0.16), soft) + panel(r, normalize(uUpward * 0.35 - front), vec2(0.7, 0.16), soft));
  return c;
}
/** Metal without any paint-like scatter. The streak spreads the reflection along a direction, as fine grinding does. */
vec3 steel(vec3 base, float rough, vec3 p, vec3 n, vec3 v, vec3 streak) {
  vec3 near = p / uReach * 0.42;
  float nl = max(dot(n, uSun), 0.0);
  float lit = nl > 0.0 ? sunlight(p, n) : 0.0;
  float nv = clamp(dot(n, v), 0.02, 1.0);
  vec3 c = stage(normalize(reflect(-v, n) + near), rough);
  if (uFine > 0.5 && dot(streak, streak) > 0.0001)
  {
    float pairs = uQuality > 0.7 ? 3.0 : 1.0;
    float total = 1.0;
    for (float i = 1.0; i <= pairs; i++) {
      vec3 lean = streak * i / pairs * (pairs > 1.0 ? 1.25 : 1.0);
      float w = pairs > 1.0 ? exp(-i * i * 0.2) : 0.75;
      c += w * (stage(normalize(reflect(-v, normalize(n + lean)) + near), rough) + stage(normalize(reflect(-v, normalize(n - lean)) + near), rough));
      total += 2.0 * w;
    }
    c /= total;
  }
  float nh = max(dot(n, normalize(v + uSun)), 0.0);
  float a = max(rough * rough, 0.02);
  float d = nh * nh * (a * a - 1.0) + 1.0;
  float spread = a * a / (3.14159265 * d * d) * 0.5 / max(mix(2.0 * nl * nv, nl + nv, a), 0.05);
  vec3 mirror = base + (1.0 - base) * pow(1.0 - nv, 5.0) * (1.0 - rough);
  return mirror * (c * mix(0.5, 1.0, max(lit, 1.0 - nl)) + KEY * min(spread, 5.0) * nl * lit * 1.3) + base * KEY * 0.12 * nl * lit;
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
  vec3 c = mirror * studio(reflect(-v, n), rough) + KEY * mirror * min(spread * mask, 6.0) * nl * lit * 1.8;
  return c + base * (0.03 + 0.09 * (0.5 + 0.5 * dot(n, uUpward)) + KEY * 0.5 * nl * lit);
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

const FLOOR_FRAGMENT = `${HEAD}${PALETTE}${LIGHT}${RANDOM}
in vec3 vWorld;
out vec4 color;
uniform vec3 uEye;
uniform vec4 uLane;
float cloud(vec2 p) {
  vec2 i = floor(p), f = fract(p);
  f = f * f * (3.0 - 2.0 * f);
  return mix(mix(hash(vec3(i, 1.0)), hash(vec3(i + vec2(1.0, 0.0), 1.0)), f.x), mix(hash(vec3(i + vec2(0.0, 1.0), 1.0)), hash(vec3(i + 1.0, 1.0)), f.x), f.y);
}
void main() {
  vec3 v = normalize(uEye - vWorld);
  float far = length(vWorld.xz) / uReach;
  float lit = sunlight(vWorld, vec3(0.0, 1.0, 0.0));
  float edge = pow(1.0 - max(v.y, 0.0), 4.0);
  float pool = exp(-far * far * 0.75);
  vec3 c = vec3(0.006, 0.007, 0.01) + (KEY * 0.075 + tint(0.62) * 0.02) * pool * lit;
  float gloss = 1.0;
  if (uRoom > 0.5) {
    vec2 q = vWorld.xz / uReach;
    float fine = 1.0 - smoothstep(0.002, 0.012, length(fwidth(q)));
    float stain = cloud(q * 3.0) * 0.5 + cloud(q * 8.0 + 7.0) * 0.3 + cloud(q * 21.0) * 0.2;
    float grit = mix(0.5, cloud(q * 170.0) * 0.6 + cloud(q * 80.0) * 0.4, fine);
    vec2 cell = abs(fract(q / 1.7 + 0.31) - 0.5);
    vec2 thin = max(fwidth(q / 1.7), 0.0008);
    vec2 seam = smoothstep(0.4975 - thin * 1.5, 0.4975 + thin * 0.5, cell);
    float gap = max(seam.x * min(1.0, 0.003 / thin.x), seam.y * min(1.0, 0.003 / thin.y));
    vec3 base = mix(vec3(0.05, 0.047, 0.045), vec3(0.115, 0.108, 0.1), stain) * (0.72 + 0.56 * grit) * (1.0 - 0.8 * gap);
    c = base * (vec3(1.0, 0.76, 0.5) * (0.05 + 1.35 * pool * lit) + vec3(0.03, 0.045, 0.07));
    gloss = smoothstep(0.42, 0.66, stain) * (1.0 - gap);
  }
  float cover = 0.0;
  if (uLane.x > 0.0) {
    vec2 out_ = abs(vWorld.xz - uLane.zw) - uLane.xy;
    float away = max(out_.x, out_.y) / 2.6;
    float thin = fwidth(away);
    cover = smoothstep(0.0, thin, away) * smoothstep(1.0, 1.0 - thin, away);
    float worn = cloud(vWorld.xz * 0.9) * 0.6 + cloud(vWorld.xz * 4.3) * 0.4;
    cover *= 0.96 - 0.4 * smoothstep(0.62, 0.8, worn);
    vec3 paint = mix(vec3(0.012), HAZARD, stripes((vWorld.x + vWorld.z) / 4.4));
    c = mix(c, paint * (0.04 + 0.42 * (0.25 + 0.75 * pool) * lit), cover);
    gloss *= 1.0 - 0.5 * cover;
  }
  c += studio(reflect(-v, vec3(0.0, 1.0, 0.0)), uRoom > 0.5 ? 0.3 : 0.2) * (0.03 + 0.2 * edge) * gloss;
  color = vec4(c, max(mix(0.98, 0.86 - 0.4 * edge, gloss), cover * 0.96) * smoothstep(3.4, 1.4, far));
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
/** Red is the light of the rays, green how open the place is to the room, and blue its distance for the pass that joins them. */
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
    float wide = min(uReach * 0.16, uFar * 0.1);
    float across = min(wide / z * uTall, 0.16);
    float sum = 0.0;
    float taps = floor(mix(5.0, 18.0, uQuality * uQuality));
    float angle = turn * 6.2831853;
    vec2 way = vec2(cos(angle), sin(angle));
    for (int i = 0; i < 18; i++) {
      if (float(i) >= taps) break;
      float s = (float(i) + turn) / taps;
      vec2 at = here + vec2(way.x * uLens.y / uLens.x, way.y) * s * across;
      way = GOLDEN * way;
      vec3 to = spot(at) - p;
      float near = dot(to, to);
      sum += max(dot(to, n) - 0.02 * wide, 0.0) / (near + 0.02 * wide * wide) * smoothstep(wide * wide * 2.0, 0.0, near);
    }
    open = clamp(1.0 - sum / taps * wide * 1.8, 0.12, 1.0);
  }
  float glow = 0.0;
  if (uRays > 0.0) {
    vec3 heading = place(vUv, 1.0);
    float start = uFar - uReach * 1.3;
    float stop = min(z, uFar + uReach * 1.6);
    float marks = floor(mix(5.0, 12.0, uQuality));
    for (int i = 0; i < 12; i++) {
      if (float(i) >= marks) break;
      float t = mix(start, stop, (float(i) + turn) / marks);
      vec3 q = (uShadowMatrix * vec4(heading * max(t, 0.0), 1.0)).xyz;
      float beam = smoothstep(0.46, 0.08, length(q.xy - 0.5)) * step(0.0, q.z) * step(q.z, 1.0);
      if (beam > 0.0) glow += beam * texture(uShadow, vec3(q.xy, q.z - 0.0015));
    }
    glow *= max(stop - start, 0.0) / (uReach * 2.9) / marks * uRays;
  }
  color = vec4(glow, open, z, 1.0);
}`

const JOIN = `${HEAD}${PALETTE}
in vec2 vUv;
out vec4 color;
uniform sampler2D uAir, uDepth;
uniform vec2 uPlanes;
uniform float uRoom;
const vec3 KEY = vec3(1.0, 0.94, 0.86);
/** Each pixel of the small picture carries its own distance, so only those on the same surface as this pixel count. */
void main() {
  float z = uPlanes.y / (textureLod(uDepth, vUv, 0.0).r * 2.0 - 1.0 + uPlanes.x);
  ivec2 most = textureSize(uAir, 0) - 1;
  vec2 place = vUv * vec2(most + 1) - 0.5, f = fract(place);
  ivec2 first = ivec2(floor(place)) - 1;
  vec4 across = vec4(1.0 - f.x, 1.0, 1.0, f.x), down = vec4(1.0 - f.y, 1.0, 1.0, f.y);
  vec2 sum = vec2(0.0);
  float total = 0.0;
  for (int i = 0; i < 16; i++) {
    vec3 air = texelFetch(uAir, clamp(first + ivec2(i & 3, i >> 2), ivec2(0), most), 0).rgb;
    float w = (exp(-abs(air.b - z) / z * 60.0) + 0.0001) * across[i & 3] * down[i >> 2];
    sum += air.rg * w;
    total += w;
  }
  sum /= total;
  color = vec4((uRoom > 0.5 ? vec3(1.0, 0.68, 0.4) : KEY * 0.7 + tint(0.62) * 0.3) * sum.r, sum.g);
}`

const shift = new Float32Array([0.5, 0, 0, 0, 0, 0.5, 0, 0, 0, 0, 0.5, 0, 0.5, 0.5, 0.5, 1])

export type Look = { view: Float32Array; matrix: Float32Array; eye: Vec3; space: Record<string, number | Vec3 | Float32Array>; world: Record<string, number | Vec3 | Float32Array> }

/** The light of a scene: its shadow map, the floor that receives the shadow, contact shadows and visible rays. */
export class Light {
  used = false
  private dense = false
  quality = 1
  /** 0 for the studio, 1 for the workshop. */
  room = 0
  private floorProgram: Program
  private air: Program
  private join: Program
  private map?: WebGLTexture
  private size = 0
  /** Whether there is room for finer shadows, rounder shapes and brushed reflections. */
  fine = false
  private frame: WebGLFramebuffer
  private plain: WebGLSampler
  private half?: Target
  private reach = 1
  private span = 1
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
    this.plain = gl.createSampler()
    gl.samplerParameteri(this.plain, gl.TEXTURE_MIN_FILTER, gl.NEAREST)
    gl.samplerParameteri(this.plain, gl.TEXTURE_MAG_FILTER, gl.NEAREST)
    gl.bindSampler(4, this.plain)
    this.frame = gl.createFramebuffer()
    this.sharpen(1024)
  }

  /** Makes the shadow map with the given size. */
  private sharpen(size: number) {
    if (this.size === size) return
    const { gl } = this.device
    this.size = size
    gl.deleteTexture(this.map ?? null)
    this.map = this.device.texture(size, size, gl.DEPTH_COMPONENT24, gl.LINEAR)
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_COMPARE_MODE, gl.COMPARE_REF_TO_TEXTURE)
    gl.bindFramebuffer(gl.FRAMEBUFFER, this.frame)
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.DEPTH_ATTACHMENT, gl.TEXTURE_2D, this.map, 0)
    gl.drawBuffers([gl.NONE])
    gl.bindFramebuffer(gl.FRAMEBUFFER, null)
  }

  get programs() {
    return [this.floorProgram, this.air, this.join]
  }

  start(camera: Camera, tint: Float32Array, output: Target, quality: number, room: number) {
    Object.assign(this, { camera, tint, output, quality, room, used: false })
    this.fine = this.dense && quality > 0.25
  }

  resize(width: number, height: number, ratio: number) {
    this.dense = ratio > 1.05
    this.sharpen(this.dense ? 2048 : 1024)
    this.half?.dispose()
    this.half = this.device.target(Math.max(2, width >> 1), Math.max(2, height >> 1), true)
  }

  /**
   * Draws the shadow map. This comes before anything else in a frame, because the scene starts empty after it. The light keeps its place beside the camera, as if the object turned on a stand.
   * `focus` is a place and the half size of the area around it that gets all of the shadow map. Without it the map covers the whole reach.
   * `cast` draws every object that blocks light, with the view, the projection and the pixels per unit of the light.
   */
  shine(reach: number, level: number, rays: number, cast: (view: Float32Array, projection: Float32Array, pixels: number) => void, focus?: { at: Vec3; half: number }) {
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
    const half = Math.min(focus?.half ?? reach, reach)
    this.span = half / reach
    const step = (half * 2) / this.size
    const middle = [side, up].map((axis) => focus ? -Math.round((axis[0] * focus.at[0] + axis[1] * focus.at[1] + axis[2] * focus.at[2]) / step) * step / half : 0)
    const projection = new Float32Array([1 / half, 0, 0, 0, 0, 1 / half, 0, 0, 0, 0, -0.4 / reach, 0, middle[0], middle[1], 0, 1])
    this.matrix = multiply(shift, multiply(projection, view))
    gl.bindFramebuffer(gl.FRAMEBUFFER, this.output.frame)
    gl.invalidateFramebuffer(gl.FRAMEBUFFER, [gl.COLOR_ATTACHMENT0, gl.DEPTH_ATTACHMENT])
    gl.bindFramebuffer(gl.FRAMEBUFFER, this.frame)
    gl.viewport(0, 0, this.size, this.size)
    gl.enable(gl.DEPTH_TEST)
    gl.depthMask(true)
    gl.clear(gl.DEPTH_BUFFER_BIT)
    this.device.bare()
    cast(view, projection, this.size / 2 / half)
    gl.bindFramebuffer(gl.FRAMEBUFFER, this.output.frame)
    gl.viewport(0, 0, this.output.width, this.output.height)
    gl.clearColor(0, 0, 0, 0)
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT)
  }

  /** The camera, or its mirror image under the floor, with the light in both view space and world space. The faint image
   * on the floor does without soft shadows and brushed streaks. */
  look(mirrored = false): Look {
    const { camera, reach } = this
    const flip = mirrored ? -1 : 1
    const drop = mirrored ? 2 * this.level : 0
    const flipped = new Float32Array([1, 0, 0, 0, 0, flip, 0, 0, 0, 0, 1, 0, 0, drop, 0, 1])
    const level = { uQuality: mirrored ? Math.min(0.3, this.quality) : this.quality, uFine: this.fine && !mirrored ? 1 : 0, uRoom: this.room, uNarrow: this.span }
    const { right, up, back, eye } = camera
    const home = new Float32Array([...right, 0, ...up, 0, ...back, 0, ...eye, 1])
    const turned = (a: Vec3): Vec3 => [right, up, back].map((axis) => axis[0] * a[0] + axis[1] * a[1] * flip + axis[2] * a[2]) as Vec3
    return {
      view: multiply(camera.view, flipped),
      matrix: multiply(camera.matrix, flipped),
      eye: [eye[0], eye[1] * flip + drop, eye[2]],
      space: { uShadowMatrix: multiply(this.matrix, multiply(flipped, home)), uSun: turned(this.sun), uRim: turned(this.rim), uUpward: turned([0, 1, 0]), uReach: reach, ...level },
      world: { uShadowMatrix: this.matrix, uSun: this.sun, uRim: this.rim, uUpward: [0, 1, 0], uReach: reach, ...level },
    }
  }

  bind(program: Program) {
    return program.texture("uShadow", 3, this.map!).texture("uBlockers", 4, this.map!)
  }

  /** Draws the mirror image first, then the floor over it. `lane` is the half size of a striped safety line around the object, and its middle if that is not the origin. */
  floor(mirror: (look: Look) => void, lane = [0, 0]) {
    const uLane = [...lane, 0, 0].slice(0, 4)
    const { gl } = this.device
    const { camera } = this
    if (camera.eye[1] < this.level + this.reach * 0.02) return
    if (this.quality > 0.05) mirror(this.look(true))
    gl.enable(gl.BLEND)
    gl.blendFuncSeparate(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA, gl.ONE, gl.ONE)
    this.device.bare()
    this.bind(this.floorProgram.use({ ...this.look().world, uMatrix: camera.matrix, uLevel: this.level, uEye: camera.eye, uTint: this.tint, uLane }))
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
    gl.invalidateFramebuffer(gl.FRAMEBUFFER, [gl.COLOR_ATTACHMENT0])
    this.bind(this.air.use({
      ...this.look().space, uPlanes: planes, uLens: [camera.tangent * camera.aspect, camera.tangent], uShift: camera.shift,
      uStep: [1 / output.width, 1 / output.height], uFar: camera.distance, uRays: this.rays * (this.room > 0 ? 1.4 : 1), uTall: 0.5 / camera.tangent,
    })).texture("uDepth", 0, depth)
    device.fill()
    gl.bindFramebuffer(gl.FRAMEBUFFER, output.open)
    gl.viewport(0, 0, output.width, output.height)
    gl.enable(gl.BLEND)
    gl.blendFunc(gl.ONE, gl.SRC_ALPHA)
    this.join.use({ uPlanes: planes, uTint: this.tint, uRoom: this.room }).texture("uAir", 0, half.texture).texture("uDepth", 1, depth)
    device.fill()
    gl.disable(gl.BLEND)
  }
}
