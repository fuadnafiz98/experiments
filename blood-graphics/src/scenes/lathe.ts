import type { Device, Program } from "../engine/gl"
import { HEAD, PALETTE, SCREEN } from "../engine/glsl"
import { pitch } from "./elements"
import type { Frame, Scene } from "./scene"
import { band, MAIN, sight, STAND, stand, VIEW } from "./studies"

/** A ball of rounded discs. The second axis runs through their middles. */
const SHOW = `${HEAD}${PALETTE}${VIEW}
uniform float uGrooves, uDepth, uSince, uBands;
${band([
  [0, "0.002, 0.003, 0.012"], [0.14, "0.003, 0.004, 0.02"], [0.26, "0.005, 0.015, 0.22"], [0.34, "0.004, 0.16, 0.3"], [0.42, "0.02, 0.36, 0.42"], [0.5, "0.004, 0.05, 0.2"],
  [0.58, "0.003, 0.004, 0.02"], [0.68, "0.02, 0.02, 0.2"], [0.75, "0.26, 0.2, 0.75"], [0.8, "0.75, 0.85, 0.95"], [0.84, "0.05, 0.3, 0.5"], [0.92, "0.004, 0.006, 0.04"], [1, "0.002, 0.003, 0.012"],
])}
float depth(float y) {
  float x = abs(y) - uSince * 1.1;
  return uDepth + 0.05 * exp(-x * x * 40.0) * exp(-uSince * 1.3);
}
float solid(vec3 p) {
  float u = abs(fract(p.y * uGrooves + 0.5) - 0.5) * 2.0;
  return length(p) - 1.0 + depth(p.y) * u * u;
}
vec4 trace(vec3 o, vec3 d) {
  float b = dot(o, d), h = b * b - dot(o, o) + 1.0;
  float dot_size = uLens.y / uSize.y;
  if (h < 0.0) return vec4(0.0);
  h = sqrt(h);
  float t = max(-b - h, 0.0), end = -b + h, near = 1.0, at = t;
  float most = uDepth + 0.05 * exp(-uSince * 1.3);
  float care = 1.0 / sqrt(1.0 + 16.0 * most * most * uGrooves * uGrooves);
  for (int i = 0; i < 120; i++) {
    float gap = solid(o + d * t) * care;
    float share = gap / (t * dot_size);
    if (share < near) { near = share; at = t; }
    if (share < 0.03 || t > end) break;
    t += max(gap, 0.0004);
  }
  if (near >= 1.0) return vec4(0.0);
  vec3 p = o + d * at;
  vec2 e = vec2(1.0, -1.0) * 0.0007;
  vec3 n = normalize(e.xyy * solid(p + e.xyy) + e.yyx * solid(p + e.yyx) + e.yxy * solid(p + e.yxy) + e.xxx * solid(p + e.xxx));
  float facing = clamp(dot(n, -d), 0.0, 1.0);
  vec3 q = seen(world(reflect(d, n)));
  float flow = q.y * 0.62 - q.x * 0.2 + 0.13 * sin(q.x * 2.6 + uTime * 0.35) + 0.09 * sin(q.z * 3.7 + q.y * 1.7 - uTime * 0.27);
  float u = abs(fract(p.y * uGrooves + 0.5) - 0.5) * 2.0;
  float deep = clamp(depth(p.y) * uGrooves * 1.6, 0.0, 1.0);
  vec3 c = band(flow * uBands + 0.36) * mix(1.0, 1.15 - u * u * 0.95, deep);
  vec3 round = normalize(p);
  float edge = pow(1.0 - clamp(dot(round, -d), 0.0, 1.0), 3.0);
  float rim = pow(1.0 - facing, 4.0);
  c = mix(c, uNatural > 0.5 ? mix(vec3(0.03, 0.16, 0.6), vec3(0.42, 0.14, 0.6), smoothstep(0.2, -0.8, seen(world(round)).y)) : tint(0.3), clamp(rim * 0.4 + edge * 0.12, 0.0, 1.0));
  float cover = 1.0 - smoothstep(0.1, 1.0, near);
  return vec4(c * 1.5, 1.0) * cover;
}
${MAIN}`

export class Lathe implements Scene {
  orbit = STAND
  bloom = 0.22
  programs: Program[]
  private look: Program
  private since = 9
  private turn = 0
  private speed = 0

  constructor(private device: Device) {
    this.look = device.program(SCREEN, SHOW)
    this.programs = [this.look]
  }

  enter() {}

  click(frame: Frame) {
    this.since = 0
    this.speed += 2.6
    frame.sounds.ring(pitch(110, 8.5, 230, 10), 0.002, 0.7, 0.3)
  }

  update(frame: Frame) {
    const { dt, settings } = frame
    this.since = Math.min(9, this.since + dt)
    this.speed += (settings.spin * 0.011 - this.speed) * (1 - Math.exp(-dt * 1.4))
    this.turn += this.speed * dt
  }

  draw(frame: Frame) {
    const { settings } = frame
    const { turn } = this
    const breath = settings.breathe ? 0.5 - 0.5 * Math.cos(turn * 1.3 + 1.7) : 1
    const lean = 0.78 + 0.35 * Math.sin(turn * 0.31)
    const near = 0.42 - 0.62 * Math.cos(turn * 0.65 + 0.4)
    this.look.use({
      ...sight(frame), ...stand([Math.sin(lean), Math.cos(lean), near]),
      uGrooves: settings.grooves / 2, uDepth: 0.004 + breath * settings.depth * 0.0018, uSince: this.since, uBands: 0.5 + settings.bands * 0.011,
    })
    this.device.fill()
  }
}
