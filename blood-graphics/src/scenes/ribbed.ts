import type { Device, Program } from "../engine/gl"
import { HEAD, PALETTE, SCREEN } from "../engine/glsl"
import { FLAT } from "./fluid"
import type { Frame, Scene } from "./scene"
import { band } from "./studies"

const COUNT = 7

/** Every rib is a lens. It shows the soft colours behind it from a place that depends on where the ray enters the rib. */
const SHOW = `${HEAD}${PALETTE}
in vec2 vUv;
out vec4 color;
uniform vec4 uBlobs[${COUNT}], uTap;
uniform vec2 uSpan, uAngle;
uniform float uRibs, uBend, uRelief;
${band([
  [0, "0.66, 0.6, 0.45"], [0.2, "0.7, 0.62, 0.47"], [0.3, "0.8, 0.2, 0.2"], [0.38, "0.5, 0.035, 0.22"], [0.52, "0.16, 0.018, 0.32"], [0.7, "0.05, 0.014, 0.44"], [0.88, "0.02, 0.008, 0.2"], [1, "0.003, 0.002, 0.016"],
])}
float field(vec2 p) {
  float sum = 0.0;
  for (int i = 0; i < ${COUNT}; i++) {
    vec2 q = p - uBlobs[i].xy;
    sum += uBlobs[i].w * exp(-dot(q, q) / (uBlobs[i].z * uBlobs[i].z));
  }
  float r = distance(p, uTap.xy) - uTap.z * 0.9;
  return sum + 0.34 * exp(-r * r * 60.0) * exp(-uTap.z * 1.5);
}
void main() {
  vec2 p = (vUv * 2.0 - 1.0) * uSpan;
  float at = dot(p, uAngle) * uRibs;
  float u = fract(at) - 0.5;
  float soft = fwidth(at);
  float shift = u * uBend;
  vec2 q = p + uAngle * shift;
  vec3 c = vec3(0.0);
  for (int i = -1; i <= 1; i++) {
    float split = float(i) * uBend * 0.05;
    float t = clamp(field(q + uAngle * split) * 0.7 + 0.02, 0.0, 0.995);
    c += band(t) * (i < 0 ? vec3(1.0, 0.0, 0.0) : i == 0 ? vec3(0.0, 1.0, 0.0) : vec3(0.0, 0.0, 1.0));
  }
  float side = u * 2.0;
  float shade = 0.94 - 0.62 * smoothstep(-0.25, 1.0, side) + 0.2 * exp(-(side + 0.55) * (side + 0.55) * 9.0);
  float seam = smoothstep(0.5, 0.5 - max(0.1, soft * 1.2), abs(u));
  float clear = clamp(1.4 - soft * 1.6, 0.0, 1.0);
  c *= mix(0.72, mix(1.0, shade * (0.3 + 0.7 * seam), uRelief), clear);
  c += vec3(0.5, 0.48, 0.6) * 0.09 * uRelief * exp(-(side + 0.62) * (side + 0.62) * 60.0) * clear;
  color = vec4(c, 1.0);
}`

export class Ribbed implements Scene {
  orbit = FLAT
  bloom = 0.06
  grab = true
  programs: Program[]
  private look: Program
  private clock = 0
  private hand = [0, 0, 0]
  private tap = [0, 0, 9, 0]

  constructor(private device: Device) {
    this.look = device.program(SCREEN, SHOW)
    this.programs = [this.look]
  }

  enter() {}

  /** Half the size of the screen, where its shorter side is 2 long. */
  private span({ camera: { aspect } }: Frame) {
    return [Math.max(1, aspect), Math.max(1, 1 / aspect)]
  }

  click(frame: Frame) {
    const [x, y] = this.span(frame)
    this.tap = [frame.pointer.x * x, frame.pointer.y * y, 0, 0]
  }

  update(frame: Frame) {
    const { dt, settings, pointer } = frame
    const [x, y] = this.span(frame)
    this.clock += dt * settings.speed * 0.012
    this.tap[2] = Math.min(9, this.tap[2] + dt)
    const ease = 1 - Math.exp(-dt * 9)
    if (pointer.held) {
      if (this.hand[2] < 0.05) this.hand = [pointer.x * x, pointer.y * y, this.hand[2]]
      this.hand[0] += (pointer.x * x - this.hand[0]) * ease
      this.hand[1] += (pointer.y * y - this.hand[1]) * ease
    }
    this.hand[2] += ((pointer.held ? 1.1 : 0) - this.hand[2]) * (1 - Math.exp(-dt * (pointer.held ? 5 : 1.2)))
  }

  draw(frame: Frame) {
    const { settings } = frame
    const [x, y] = this.span(frame)
    const t = this.clock
    const blobs = new Float32Array(COUNT * 4)
    for (let i = 0; i < COUNT - 1; i++) {
      const turn = i * 2.39996 + 0.7
      const far = 0.95 * Math.sqrt((i + 0.35) / (COUNT - 1))
      blobs.set([
        x * (far * Math.cos(turn) + 0.26 * Math.sin(t * (0.5 + i * 0.07) + i * 1.9)),
        y * (far * Math.sin(turn) + 0.26 * Math.cos(t * (0.43 + i * 0.09) + i * 2.7)),
        (0.3 + 0.1 * Math.sin(t * 0.6 + i * 1.3) + 0.1 * (i % 3)) * Math.sqrt(x * y),
        0.78 + 0.34 * Math.sin(t * 0.37 + i * 2.2),
      ], i * 4)
    }
    blobs.set([this.hand[0], this.hand[1], 0.42, this.hand[2]], (COUNT - 1) * 4)
    const angle = (settings.angle / 180) * Math.PI
    this.look.use({
      uTint: frame.tint, uNatural: frame.natural, uBlobs: blobs, uTap: this.tap, uSpan: [x, y], uAngle: [Math.cos(angle), Math.sin(angle)],
      uRibs: settings.ribs / 2, uBend: settings.bend * 0.0045, uRelief: 0.95,
    })
    this.device.fill()
  }
}
