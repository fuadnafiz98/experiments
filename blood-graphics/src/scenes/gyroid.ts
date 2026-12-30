import type { Device, Program } from "../engine/gl"
import { HEAD, PALETTE, SCREEN } from "../engine/glsl"
import type { Vec3 } from "../engine/math"
import { pitch } from "./elements"
import type { Frame, Scene } from "./scene"

const FRAGMENT = `${HEAD}${PALETTE}
in vec2 vUv;
out vec4 color;
uniform sampler2D uNoise;
uniform vec3 uRight, uUp, uBack, uEye;
uniform vec2 uLens;
uniform vec2 uShift;
uniform vec4 uHit;
uniform float uKind, uForm, uCell, uWall, uGrade;
float sheet(vec3 p) {
  vec3 q = p * uCell;
  vec3 s = sin(q), c = cos(q);
  if (uKind < 0.5) return dot(s, c.yzx) * 0.62;
  if (uKind < 1.5) return (s.x * s.y * s.z + s.x * c.y * c.z + c.x * s.y * c.z + c.x * c.y * s.z) * 0.78;
  return (c.x + c.y + c.z) * 0.55;
}
float wall(vec3 p) {
  float grade = clamp(0.5 + p.y * 0.5, 0.0, 1.0);
  return uWall * mix(1.0, 0.18 + 1.75 * grade, uGrade);
}
vec3 moved(vec3 p) {
  if (uHit.w > 8.5) return p;
  vec3 out1 = p - uHit.xyz;
  float r = length(out1) + 0.001;
  float x = r - uHit.w * 1.3;
  return p + out1 / r * x * exp(-x * x * 26.0) * 0.55 * exp(-uHit.w * 0.9) / (0.6 + r);
}
float hull(vec3 p) {
  if (uForm < 0.5) {
    vec3 q = abs(p) - 0.86;
    return length(max(q, 0.0)) + min(max(q.x, max(q.y, q.z)), 0.0) - 0.06;
  }
  if (uForm < 1.5) return length(p) - 1.12;
  vec2 q = abs(vec2(length(p.xz), p.y)) - vec2(0.82, 1.0);
  return length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - 0.05;
}
float solid(vec3 p) { p = moved(p); return max((abs(sheet(p)) - wall(p)) / uCell, hull(p)); }
vec3 room(vec3 d) {
  float a = atan(d.z, d.x);
  float haze = textureLod(uNoise, vec2(a / 6.2831853, d.y * 0.4), 0.0).r;
  vec3 c = tint(0.05 + d.y * 0.42 + a * 0.16 + haze * 0.4) * (0.1 + 0.75 * haze * haze);
  c += tint(0.55 + a * 0.16) * 2.6 * smoothstep(0.9, 0.98, sin(a * 2.0)) * smoothstep(0.95, 0.4, abs(d.y));
  c += vec3(3.4, 3.2, 3.1) * smoothstep(0.78, 0.93, d.y);
  return c;
}
void main() {
  vec2 s = vUv * 2.0 - 1.0;
  vec3 d = normalize(uRight * (s.x + uShift.x) * uLens.x + uUp * (s.y + uShift.y) * uLens.y - uBack);
  float b = dot(uEye, d);
  float h = b * b - dot(uEye, uEye) + 2.62;
  if (h < 0.0) discard;
  h = sqrt(h);
  float t = max(-b - h, 0.0);
  float end = -b + h;
  float glow = 0.0;
  bool found = false;
  for (int i = 0; i < 110; i++) {
    vec3 p = uEye + d * t;
    vec3 q = moved(p);
    float skin = hull(q);
    float k = skin > 0.05 ? skin : max((abs(sheet(q)) - wall(q)) / uCell, skin);
    if (k < 0.0009 * t) { found = true; break; }
    if (skin < 0.0) glow += 0.013 * exp(-k * 34.0);
    t += max(k * 0.82, 0.0012);
    if (t > end) break;
  }
  vec3 inner = tint(0.78 + s.y * 0.2);
  if (!found) {
    color = vec4(inner * glow * 1.4, min(glow, 0.5));
    return;
  }
  vec3 p = uEye + d * t;
  vec2 e = vec2(1.0, -1.0) * 0.0016;
  vec3 n = normalize(e.xyy * solid(p + e.xyy) + e.yyx * solid(p + e.yyx) + e.yxy * solid(p + e.yxy) + e.xxx * solid(p + e.xxx));
  float facing = max(dot(n, -d), 0.0);
  vec3 r = reflect(d, n);
  float shade = clamp(solid(p + n * 0.05) / 0.05, 0.0, 1.0) * 0.55 + clamp(solid(p + n * 0.14) / 0.14, 0.0, 1.0) * 0.45;
  vec3 sun = normalize(uRight * -0.6 + vec3(0.0, 1.0, 0.0) + uBack * 0.35);
  float lit = 1.0;
  float far = 0.03;
  for (int i = 0; i < 12; i++) {
    float gap = solid(p + n * 0.012 + sun * far);
    lit = min(lit, clamp(0.5 + 9.0 * gap / far, 0.0, 1.0));
    far += clamp(gap, 0.02, 0.2);
    if (lit < 0.02 || far > 1.6) break;
  }
  float open = clamp(solid(p + r * 0.12) / 0.12, 0.0, 1.0);
  float depth = clamp(-hull(p) * 1.5, 0.0, 1.0);
  float grain = textureLod(uNoise, p.xy * 1.7 + p.z * 0.9, 0.0).g;
  vec3 film = mix(vec3(0.75, 0.78, 0.85), tint(p.y * 0.3 + facing * 0.7 + grain * 0.2 + 0.55) * 1.3, 0.72);
  float rim = pow(1.0 - facing, 4.0);
  float wave = distance(p, uHit.xyz) - uHit.w * 1.3;
  vec3 c = tint(0.3) * 1.1 * exp(-wave * wave * 30.0) * exp(-uHit.w * 0.9) + room(r) * mix(film * 1.2, vec3(1.1), rim) * (0.15 + 0.85 * shade) * (0.3 + 0.7 * open);
  c *= 0.45 + 0.55 * lit;
  float shine = max(dot(n, normalize(sun - d)), 0.0);
  c += film * vec3(1.0, 0.94, 0.86) * (0.7 * max(dot(n, sun), 0.0) + 2.2 * pow(shine, 60.0)) * lit * shade;
  c += film * 0.05 * shade;
  c += inner * depth * depth * (0.28 + 0.8 * (1.0 - shade)) * 0.75;
  color = vec4(min(c, vec3(7.0)) + inner * glow * 0.5, 1.0);
}`

export class Gyroid implements Scene {
  orbit = { yaw: 0.65, pitch: 0.42, distance: 4.5, nearest: 1.9, farthest: 8, low: -1.4, high: 1.4, drift: 0.13, fov: 0.62 }
  bloom = 0.26
  programs: Program[]
  private lattice: Program

  constructor(private device: Device) {
    this.lattice = device.program(SCREEN, FRAGMENT)
    this.programs = [this.lattice]
  }

  private place: Vec3 = [0, 0, 0]
  private since = 9

  enter() {}

  click(frame: Frame) {
    const { eye } = frame.camera
    const ray = frame.camera.ray(frame.pointer.x, frame.pointer.y)
    const b = eye[0] * ray[0] + eye[1] * ray[1] + eye[2] * ray[2]
    const h = b * b - (eye[0] ** 2 + eye[1] ** 2 + eye[2] ** 2) + 1.25
    if (h < 0) return
    const t = -b - Math.sqrt(h)
    this.place = [0, 1, 2].map((k) => eye[k] + ray[k] * t) as Vec3
    this.since = 0
    frame.sounds.ring(pitch(70, 2.7, 260, 8), 0.004, 0.7, 0.3)
  }

  update(frame: Frame) {
    this.since = Math.min(9, this.since + frame.dt)
  }

  draw(frame: Frame) {
    const { gl } = this.device
    const { camera, settings } = frame
    frame.backdrop(1.1)
    gl.enable(gl.BLEND)
    gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA)
    this.lattice.use({
      uRight: camera.right, uUp: camera.up, uBack: camera.back, uEye: camera.eye, uShift: camera.shift,
      uLens: [camera.tangent * camera.aspect, camera.tangent], uTint: frame.tint, uHit: [...this.place, this.since],
      uKind: settings.kind, uForm: settings.form, uCell: settings.cells * Math.PI, uWall: 0.1 + (settings.wall / 100) * 0.7,
      uGrade: settings.grade / 100,
    }).texture("uNoise", 0, frame.noise)
    this.device.fill()
    gl.disable(gl.BLEND)
  }
}
