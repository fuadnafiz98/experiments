import type { Device, Program } from "../engine/gl"
import { HEAD, PALETTE, SCREEN } from "../engine/glsl"
import { pitch } from "./elements"
import type { Frame, Scene } from "./scene"
import { band, MAIN, sight, STAND, stand, VIEW } from "./studies"

const MOST = 5

const SHOW = `${HEAD}${PALETTE}${VIEW}
uniform vec4 uRings[${MOST}];
uniform float uCount, uRadius, uTube, uBands, uReach;
${band([
  [0, "0.002, 0.002, 0.006"], [0.1, "0.004, 0.004, 0.02"], [0.17, "0.03, 0.04, 0.85"], [0.24, "1.5, 1.5, 1.6"], [0.33, "1.7, 1.6, 1.5"], [0.38, "1.3, 0.1, 0.012"],
  [0.44, "0.9, 0.05, 0.02"], [0.5, "0.03, 0.04, 0.75"], [0.58, "0.002, 0.002, 0.008"], [0.64, "0.003, 0.003, 0.01"], [0.652, "0.55, 0.45, 1.2"], [0.664, "0.003, 0.003, 0.01"],
  [0.76, "0.012, 0.028, 0.006"], [0.84, "0.35, 0.4, 0.75"], [0.9, "0.03, 0.03, 0.4"], [1, "0.002, 0.002, 0.006"],
])}
float ring(vec3 p, vec4 it) {
  p.y -= it.x;
  float h = dot(p.xz, it.yz);
  vec3 flat_part = p - vec3(it.y, 0.0, it.z) * h;
  return length(vec2(length(flat_part) - uRadius, h)) - uTube;
}
float solid(vec3 p) {
  float d = ring(p, uRings[0]);
  for (int i = 1; i < int(uCount + 0.5); i++) d = min(d, ring(p, uRings[i]));
  return d;
}
float others(vec3 p, int own) {
  float d = 9.0;
  for (int i = 0; i < int(uCount + 0.5); i++) if (i != own) d = min(d, ring(p, uRings[i]));
  return d;
}
vec4 trace(vec3 o, vec3 d) {
  float b = dot(o, d), h = b * b - dot(o, o) + uReach * uReach;
  if (h < 0.0) return vec4(0.0);
  h = sqrt(h);
  float t = max(-b - h, 0.0), end = -b + h, gap = 1.0;
  float dot_size = uLens.y / uSize.y;
  float near = 1.0, at = t;
  for (int i = 0; i < 96; i++) {
    gap = solid(o + d * t);
    float share = gap / (t * dot_size);
    if (share < near) { near = share; at = t; }
    if (share < 0.03 || t > end) break;
    t += gap;
  }
  if (near >= 1.0) return vec4(0.0);
  vec3 p = o + d * at;
  vec2 e = vec2(1.0, -1.0) * 0.0009;
  vec3 n = normalize(e.xyy * solid(p + e.xyy) + e.yyx * solid(p + e.yyx) + e.yxy * solid(p + e.yxy) + e.xxx * solid(p + e.xxx));
  float facing = clamp(dot(n, -d), 0.0, 1.0);
  vec3 r = reflect(d, n);
  int own = 0;
  for (int i = 1; i < int(uCount + 0.5); i++) if (ring(p, uRings[i]) < ring(p, uRings[own])) own = i;
  float open = 1.0, far = 0.0;
  for (int i = 0; i < 20; i++) {
    float space = others(p + r * far, own);
    open = min(open, 6.0 * space / (0.12 + far));
    far += max(space * 0.7, 0.012);
    if (open < 0.02 || far > 2.0) break;
  }
  open = smoothstep(0.0, 1.0, open);
  float close = smoothstep(-0.02, 0.2, others(p, own));
  vec3 q = seen(world(r));
  float flow = q.y * 0.55 + q.x * 0.3 + 0.2 * sin(q.x * 2.6 + uTime * 0.31) + 0.13 * sin(q.z * 3.3 - q.y * 2.0 + uTime * 0.23);
  vec3 c = band(flow * uBands + 0.08);
  c = mix(c * vec3(0.16, 0.15, 0.3), c, 0.15 + 0.85 * open) * (0.35 + 0.65 * close);
  float rim = pow(1.0 - facing, 4.0);
  c = mix(c, (uNatural > 0.5 ? vec3(0.2, 0.17, 0.75) : tint(0.4)) * 1.1, rim * 0.75);
  float cover = 1.0 - smoothstep(0.1, 1.0, near);
  return vec4(c, 1.0) * cover;
}
${MAIN}`

export class Rings implements Scene {
  orbit = { ...STAND, yaw: 0.1, pitch: 0.12 }
  bloom = 0.2
  programs: Program[]
  private look: Program
  private turn = 0
  private speed = 0
  private wobble = 0
  private push = 0

  constructor(private device: Device) {
    this.look = device.program(SCREEN, SHOW)
    this.programs = [this.look]
  }

  enter() {}

  click(frame: Frame) {
    this.speed += frame.pointer.x < 0 ? -9 : 9
    this.push = 1
    frame.sounds.ring(pitch(200, 7.8, 200, 9), 0.0012, 0.8, 0.2)
  }

  update(frame: Frame) {
    const { dt, settings } = frame
    const rest = settings.spin * 0.012
    this.speed += (rest - this.speed) * (1 - Math.exp(-dt * 1.1))
    this.turn += this.speed * dt
    this.wobble += dt * (0.25 + settings.spin * 0.012)
    this.push *= Math.exp(-dt * 1.6)
  }

  draw(frame: Frame) {
    const { settings } = frame
    const count = settings.count + 2
    const gap = count === 2 ? 1 : 1.27
    const reach = 1.12
    const thick = 0.13 + settings.thickness * 0.0016
    const radius = reach / (1 + ((count - 1) * gap) / 2 + thick)
    const swing = this.wobble
    const rings = new Float32Array(MOST * 4)
    for (let i = 0; i < count; i++) {
      const angle = this.turn + i * Math.PI * 0.5 + 0.38 * Math.sin(swing * 0.9 + i * 2.1) + 0.1 * this.push * Math.sin(frame.time * 9 + i * 2)
      rings.set([(i - (count - 1) / 2) * gap * radius, Math.cos(angle), Math.sin(angle), 0], i * 4)
    }
    const lean = 0.88 + 0.16 * Math.sin(swing * 0.37)
    this.look.use({
      ...sight(frame), ...stand([-Math.sin(lean), Math.cos(lean), 0.25 * Math.sin(swing * 0.53 + 0.6)]),
      uRings: rings, uCount: count, uRadius: radius, uTube: thick * radius, uBands: 0.35 + settings.bands * 0.012, uReach: reach + 0.01,
    })
    this.device.fill()
  }
}
