import type { Device, Program } from "../engine/gl"
import { HEAD, PALETTE, SCREEN } from "../engine/glsl"
import type { Block, Kernel } from "../engine/kernel"
import type { Frame, Scene } from "./scene"

const SIZE = 64
const SLICES = 8
const STATES = [
  { n: 2, l: 1, m: 0 },
  { n: 3, l: 2, m: 0 },
  { n: 4, l: 2, m: 1 },
  { n: 4, l: 3, m: 2 },
  { n: 5, l: 3, m: 1 },
  { n: 6, l: 4, m: 3 },
]

const FRAGMENT = `${HEAD}
precision highp sampler3D;
${PALETTE}
in vec2 vUv;
out vec4 color;
uniform sampler3D uFrom, uTo;
uniform vec3 uRight, uUp, uBack, uEye, uPhase;
uniform vec2 uLens, uPeak;
uniform vec2 uShift;
uniform float uTime, uBlend, uDensity, uCut;
vec2 turn(vec2 a, float t) {
  float c = cos(t), s = sin(t);
  return vec2(a.x * c - a.y * s, a.x * s + a.y * c);
}
void main() {
  vec2 s = vUv * 2.0 - 1.0;
  vec3 d = normalize(uRight * (s.x + uShift.x) * uLens.x + uUp * (s.y + uShift.y) * uLens.y - uBack);
  vec3 a = (-1.0 - uEye) / d;
  vec3 b = (1.0 - uEye) / d;
  vec3 low = min(a, b), high = max(a, b);
  float near = max(max(low.x, low.y), max(low.z, 0.0));
  float far = min(high.x, min(high.y, high.z));
  if (far <= near) discard;
  const int STEPS = 72;
  float size = 3.4641 / float(STEPS);
  float jitter = fract(52.9829189 * fract(dot(gl_FragCoord.xy, vec2(0.06711056, 0.00583715))) + uTime * 7.31);
  vec3 c = vec3(0.0);
  float clear = 1.0;
  float t = near + jitter * size;
  for (int i = 0; i < STEPS; i++) {
    if (t > far || clear < 0.02) break;
    vec3 p = uEye + d * t;
    t += size;
    if (uCut > 0.5 && p.x > 0.0 && p.z > 0.0) continue;
    vec3 q = p * 0.5 + 0.5;
    vec2 one = texture(uFrom, q).rg * uPeak.x;
    vec2 two = texture(uTo, q).rg * uPeak.y;
    vec2 wave = turn(one, uPhase.x) * cos(uBlend * 1.5707963) + turn(two, uPhase.y) * sin(uBlend * 1.5707963);
    float power = dot(wave, wave);
    float cloud = power / (power + 0.05) * (0.22 + power * 2.6);
    float ring = 0.62 + 0.38 * sin(sqrt(power) * 46.0 - uTime * 2.4);
    float phase = atan(wave.y, wave.x) / 6.2831853;
    vec3 hue = tint(phase + sqrt(power) * 0.35 + uTime * 0.03);
    float amount = cloud * ring * uDensity * size * 7.0;
    float cover = 1.0 - exp(-amount);
    c += (hue * 1.15 + vec3(1.0, 0.9, 0.95) * 0.8 * smoothstep(0.45, 1.0, power)) * cover * clear;
    clear *= 1.0 - cover * 0.8;
  }
  color = vec4(c, 1.0 - clear);
}`

type Cloud = { texture: WebGLTexture; peak: number; state: number; slice: number }

export class Orbitals implements Scene {
  orbit = { yaw: 0.6, pitch: 0.3, distance: 2.55, nearest: 1.1, farthest: 7, low: -1.45, high: 1.45, drift: 0.16, fov: 0.72 }
  bloom = 0.3
  programs: Program[]
  private volume: Program
  private block!: Block
  private from!: Cloud
  private to!: Cloud
  private blend = 0
  private rest = 0
  private phases = [0, 0]

  constructor(private device: Device, private kernel: Kernel) {
    this.volume = device.program(SCREEN, FRAGMENT)
    this.programs = [this.volume]
  }

  enter() {
    if (this.block) return
    this.block = this.kernel.reserve(SIZE ** 3 * 2)
    this.from = this.cloud()
    this.to = this.cloud()
  }

  private cloud(): Cloud {
    const { gl } = this.device
    const texture = gl.createTexture()
    gl.bindTexture(gl.TEXTURE_3D, texture)
    gl.texStorage3D(gl.TEXTURE_3D, 1, gl.RG16F, SIZE, SIZE, SIZE)
    for (const side of [gl.TEXTURE_WRAP_S, gl.TEXTURE_WRAP_T, gl.TEXTURE_WRAP_R]) gl.texParameteri(gl.TEXTURE_3D, side, gl.CLAMP_TO_EDGE)
    gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_MIN_FILTER, gl.LINEAR)
    gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_MAG_FILTER, gl.LINEAR)
    return { texture, peak: 0, state: -1, slice: SIZE }
  }

  private bake(cloud: Cloud, slices: number) {
    const { gl } = this.device
    const { n, l, m } = STATES[cloud.state]
    const last = Math.min(SIZE, cloud.slice + slices)
    const extent = n * (n + 1) * 1.95 + 5
    const peak = this.kernel.call("orbital_bake", this.block, SIZE, cloud.slice, last, extent, n, l, m, 0.55)
    cloud.peak = Math.max(cloud.peak, peak)
    const area = SIZE * SIZE * 2
    gl.activeTexture(gl.TEXTURE0)
    gl.bindTexture(gl.TEXTURE_3D, cloud.texture)
    gl.texSubImage3D(
      gl.TEXTURE_3D, 0, 0, 0, cloud.slice, SIZE, SIZE, last - cloud.slice, gl.RG, gl.FLOAT,
      this.kernel.floats(this.block), cloud.slice * area,
    )
    cloud.slice = last
  }

  click(frame: Frame) {
    frame.report("state", (frame.settings.state + 1) % 6)
  }

  update(frame: Frame) {
    const { settings, dt } = frame
    this.rest += dt
    if (settings.cycle && this.rest > 9) {
      this.rest = 0
      frame.report("state", (settings.state + 1) % STATES.length)
    }
    if (this.from.state < 0) {
      this.from = { ...this.from, state: settings.state, slice: 0, peak: 0 }
      this.bake(this.from, SIZE)
    }
    if (this.blend === 0 && settings.state !== this.from.state && settings.state !== this.to.state)
      this.to = { ...this.to, state: settings.state, slice: 0, peak: 0 }
    if (this.to.slice < SIZE) this.bake(this.to, SLICES)
    else if (this.to.state >= 0 && this.to.state !== this.from.state) {
      this.blend += Math.max(dt, 1 / 120) * 0.45
      if (this.blend >= 1) {
        ;[this.from, this.to] = [this.to, this.from]
        this.phases.reverse()
        this.to.state = -1
        this.blend = 0
      }
    }
    ;[this.from, this.to].forEach((cloud, i) => {
      if (cloud.state >= 0) this.phases[i] = (this.phases[i] + (dt * 5) / STATES[cloud.state].n ** 1.5) % (2 * Math.PI)
    })
  }

  draw(frame: Frame) {
    const { gl } = this.device
    const { camera, settings } = frame
    frame.backdrop(1)
    gl.enable(gl.BLEND)
    gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA)
    const eased = this.blend * this.blend * (3 - 2 * this.blend)
    this.volume.use({
      uRight: camera.right, uUp: camera.up, uBack: camera.back, uEye: camera.eye, uShift: camera.shift,
      uLens: [camera.tangent * camera.aspect, camera.tangent], uTint: frame.tint, uTime: frame.time % 100,
      uPhase: [this.phases[0], this.phases[1], 0], uPeak: [1 / (this.from.peak || 1), 1 / (this.to.peak || 1)],
      uBlend: eased, uDensity: settings.density / 50, uCut: settings.cut,
    })
    this.volume.volume("uFrom", 0, this.from.texture).volume("uTo", 1, this.to.texture)
    this.device.fill()
    gl.disable(gl.BLEND)
  }
}
