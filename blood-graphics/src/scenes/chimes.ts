import type { Device, Program } from "../engine/gl"
import { HEAD, PALETTE } from "../engine/glsl"
import { LIGHT, type Look } from "../engine/light"
import { multiply } from "../engine/math"
import type { Kernel } from "../engine/kernel"
import { ELEMENTS, pitch, speed } from "./elements"
import { bending, MODES } from "./modes"
import type { Frame, Scene } from "./scene"

const COUNT = ELEMENTS.length
const GAP = 0.62
const HALF = 0.24
const PARTS = 32
/** How much slower than real the picture is. The fading is not slowed, so that it matches the sound. */
const SLOW = 400
const VERTEX = `${HEAD}
uniform mat4 uMatrix;
uniform vec4 uWaves[${COUNT}];
uniform float uLong, uThick;
out vec3 vNormal, vWorld;
out float vAlong;
out float vBar;
float shape(float x, float b, float s) {
  return 0.25 * ((1.0 - s) * exp(b * x) + (1.0 + s) * exp(-b * x)) + 0.5 * (cos(b * x) - s * sin(b * x));
}
float lift(float x, vec4 wave) {
  return shape(x, 4.730041, 0.98250222) * wave.x + shape(x, 7.853205, 1.00077731) * wave.y + shape(x, 10.995608, 0.99996645) * wave.z;
}
void main() {
  int bar = gl_InstanceID / 4;
  int face = gl_InstanceID % 4;
  float along = float(gl_VertexID >> 1) / ${PARTS}.0;
  float side = float(gl_VertexID & 1) * 2.0 - 1.0;
  vec4 wave = uWaves[bar];
  vec2 q = face == 0 ? vec2(side, 1.0) : face == 1 ? vec2(1.0, -side) : face == 2 ? vec2(-side, -1.0) : vec2(-1.0, side);
  vec3 n = face == 0 ? vec3(0, 1, 0) : face == 1 ? vec3(1, 0, 0) : face == 2 ? vec3(0, -1, 0) : vec3(-1, 0, 0);
  float slope = (lift(min(along + 0.01, 1.0), wave) - lift(max(along - 0.01, 0.0), wave)) * 50.0 / uLong;
  vec3 p = vec3((float(bar) - ${((COUNT - 1) / 2).toFixed(1)}) * ${GAP}, 0.0, (along - 0.5) * uLong);
  p.x += q.x * ${HALF};
  p.y += q.y * uThick + lift(along, wave);
  vNormal = normalize(n + (face % 2 == 0 ? vec3(0.0, 0.0, -slope * n.y) : vec3(0.0)));
  vWorld = p;
  vAlong = along;
  vBar = float(bar);
  gl_Position = uMatrix * vec4(p, 1.0);
}`

const SHADOW = `${HEAD}
void main() {}`

const FRAGMENT = `${HEAD}${PALETTE}${LIGHT}
in vec3 vNormal, vWorld;
in float vAlong;
in float vBar;
out vec4 color;
uniform vec4 uBars[${COUNT}];
uniform vec4 uColors[${COUNT}];
uniform sampler2D uNoise;
uniform vec3 uEye;
uniform float uTime;
void main() {
  vec3 n = normalize(vNormal);
  float grain = texture(uNoise, vec2(vWorld.x * 6.0, vWorld.z * 0.25 + vBar * 0.31)).r - 0.5;
  n = normalize(n + vec3(grain * 0.12, 0.0, 0.0));
  vec3 v = normalize(uEye - vWorld);
  vec3 metal = uColors[int(vBar + 0.5)].rgb;
  vec3 c = surface(metal, 0.3 + grain * 0.16, vWorld, n, v) * 0.45 + steel(metal, 0.16 + grain * 0.08, vWorld, n, v, vec3(0.0, 0.0, 0.05)) * 0.8;
  float energy = uBars[int(vBar + 0.5)].y;
  float nodes = abs(vAlong - 0.5) - 0.276;
  c += tint(0.1 + vBar * 0.09) * energy * (0.35 + 0.9 * smoothstep(0.0, 0.25, abs(nodes)));
  float away = vAlong - uBars[int(vBar + 0.5)].z;
  c += vec3(1.5) * exp(-away * away * 300.0) * uBars[int(vBar + 0.5)].w;
  c *= 1.0 - 0.75 * smoothstep(0.012, 0.004, abs(nodes)) * step(0.5, n.y);
  color = vec4(c, 1.0);
}`

/** Bars that ring in their three lowest bending modes, 400 times slower than real and enlarged. */
export class Chimes implements Scene {
  orbit = { yaw: 0.06, pitch: 0.78, distance: 8.6, nearest: 4, farthest: 15, low: 0.15, high: 1.5, drift: 0, fov: 0.62, spread: 1.6 }
  surfaces = true
  bloom = 0.35
  programs: Program[]
  private bars: Program
  private shadow: Program
  private struck = ELEMENTS.map(() => ({ age: 99, place: 0.5, life: 1, tone: 0 }))
  private latest = 8
  private wait = 0
  private step = 0
  private told = ""
  private colors = new Float32Array(ELEMENTS.flatMap((element) => [...element.color, 1]))

  constructor(private device: Device, _kernel: Kernel) {
    this.bars = device.program(VERTEX, FRAGMENT)
    this.shadow = device.program(VERTEX, SHADOW)
    this.programs = [this.bars, this.shadow]
  }

  enter() {
    this.told = ""
  }

  private long(frame: Frame) {
    return (frame.settings.length / 180) * 3.4
  }

  private strike(bar: number, place: number, frame: Frame, touch: boolean) {
    const element = ELEMENTS[bar]
    const { length, thick } = frame.settings
    const tone = pitch(element.stiffness, element.density, length, thick)
    this.latest = bar
    this.struck[bar] = { age: 0, place, tone, life: Math.min(3, Math.max(0.08, 1 / (Math.PI * tone * (element.loss + 0.0006)))) }
    frame.sounds.ring(tone, element.loss, 0.9, place, touch)
  }

  click(frame: Frame) {
    const { camera, pointer } = frame
    const ray = camera.ray(pointer.x, pointer.y)
    const t = (frame.settings.thick * 0.0095 - camera.eye[1]) / ray[1]
    const x = camera.eye[0] + ray[0] * t
    const z = camera.eye[2] + ray[2] * t
    const bar = Math.round(x / GAP + (COUNT - 1) / 2)
    const place = z / this.long(frame) + 0.5
    if (t > 0 && bar >= 0 && bar < COUNT && place > -0.03 && place < 1.03) this.strike(bar, Math.min(1, Math.max(0, place)), frame, true)
  }

  update(frame: Frame) {
    const { dt, settings } = frame
    for (const bar of this.struck) bar.age += dt
    this.wait -= dt
    if (settings.tune && this.wait <= 0 && dt > 0) {
      this.wait = 0.32
      this.strike([1, 4, 8, 5, 3, 8, 6, 4, 2, 5, 9, 7][this.step++ % 12], 0.02, frame, false)
    }
    const element = ELEMENTS[this.latest]
    const key = [this.latest, settings.length, settings.thick].join()
    if (key === this.told) return
    this.told = key
    const tone = pitch(element.stiffness, element.density, settings.length, settings.thick)
    const points: number[] = []
    const life = 1 / (Math.PI * tone * (element.loss + 0.0006))
    for (let i = 0; i <= 80; i++) points.push(i / 40, 100 * Math.exp(-i / 40 / life))
    frame.curve({
      points, axes: ["Loudness, %", "Time, s"], value: `${element.name}, ${Math.round(tone)} Hz`, mark: 0,
      note: `Sound travels at ${Math.round(speed(element.stiffness, element.density)).toLocaleString("en")} m/s\n${element.stiffness} GPa, ${element.density} g/cm³`,
    })
  }

  draw(frame: Frame) {
    const { device } = this
    const { gl } = device
    const { settings, light, tint } = frame
    gl.enable(gl.DEPTH_TEST)
    device.bare()
    const bars = new Float32Array(COUNT * 4)
    const waves = new Float32Array(COUNT * 4)
    this.struck.forEach(({ age, place, life, tone }, i) => {
      const loud = Math.exp(-age / Math.max(0.35, life))
      bars.set([0, loud, place, Math.exp(-age * 7)], i * 4)
      MODES.forEach(([b], mode) => {
        const times = (b / MODES[0][0]) ** 2
        const hertz = (tone * times) / SLOW
        const clear = Math.max(0, Math.min(1, (26 - hertz) / 10))
        waves[i * 4 + mode] = ((0.26 * bending(place, mode)) / times) * Math.sin(-2 * Math.PI * hertz * age) * loud ** times * clear
      })
    })
    const long = this.long(frame)
    const thick = settings.thick * 0.0095
    const state = { uTint: tint, uLong: long, uThick: thick, uBars: bars, uWaves: waves, uColors: this.colors }
    const draw = () => gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, (PARTS + 1) * 2, COUNT * 4)
    light.shine(4.4, -0.62, 0.07, (view, projection) => {
      this.shadow.use({ ...state, uMatrix: multiply(projection, view) })
      draw()
    })
    frame.backdrop(0.55, true)
    gl.enable(gl.DEPTH_TEST)
    const show = (look: Look) => {
      light.bind(this.bars.use({ ...state, ...look.world, uMatrix: look.matrix, uEye: look.eye })).texture("uNoise", 0, frame.noise)
      draw()
    }
    light.floor(show)
    device.bare()
    show(light.look())
    ELEMENTS.forEach((element, i) => frame.label(element.symbol, [(i - (COUNT - 1) / 2) * GAP, thick, long / 2 + 0.3]))
  }
}
