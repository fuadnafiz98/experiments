import type { Orbit } from "../engine/camera"
import type { Device, Program } from "../engine/gl"
import { HEAD, PALETTE, RANDOM } from "../engine/glsl"
import type { Kernel } from "../engine/kernel"
import { LIGHT, type Look } from "../engine/light"
import { multiply, type Vec3 } from "../engine/math"
import { css, PAINT, RAINBOW, STOPS, VIRIDIS } from "./cover"
import { DEEPEST, Forming, limitAt, SHEETS, WIDTHS } from "./forming"
import { TOOL_FRAGMENT, TOOL_SHADOW, TOOL_VERTEX } from "./lab"
import { BOTTOM, frame as stand, punch, sleeve, UNIT } from "./pressparts"
import type { Frame, Scene } from "./scene"
import { Shop } from "./shop"

/** Speed of the punch as shown, in mm per second, and the time in ms that the solver may take in one frame. */
const SPEED = 10
const BUDGET = 7
/** Seconds for which a torn sheet still moves. */
const SNAP = 1.6
/** Results of the same test on a full disc of mild steel in Abaqus 2023, from the examples of the Abaqus AI Skills. */
const ABAQUS = { height: 53.7, force: 62.4 }

/** The sheet has two sides that lie its remaining thickness apart. They meet at the edges and at a tear. */
const VERTEX = `${HEAD}
layout(location = 0) in vec3 aPlace;
layout(location = 1) in vec3 aNormal;
layout(location = 2) in vec4 aState;
layout(location = 3) in vec3 aRest;
uniform mat4 uMatrix;
uniform float uSide;
out vec3 vNormal, vWorld;
out vec4 vState;
out vec2 vRest;
void main() {
  vec3 n = vec3(aNormal.x, aNormal.z, -aNormal.y);
  float thick = aState.y * aRest.z * (1.0 - smoothstep(0.1, 0.6, aState.z));
  vWorld = vec3(aPlace.x, aPlace.z, -aPlace.y) * ${UNIT.toFixed(2)} + n * uSide * thick * ${(UNIT / 2).toFixed(3)};
  vNormal = n * uSide;
  vState = aState;
  vRest = aRest.xy;
  gl_Position = uMatrix * vec4(vWorld, 1.0);
}`

/** Cuts the ragged edge of a tear out of the triangles beside it. */
const TEAR = `
float rag(vec2 p) {
  vec2 i = floor(p), f = fract(p);
  f = f * f * (3.0 - 2.0 * f);
  return mix(mix(hash(vec3(i, 3.0)), hash(vec3(i + vec2(1.0, 0.0), 3.0)), f.x), mix(hash(vec3(i + vec2(0.0, 1.0), 3.0)), hash(vec3(i + 1.0, 3.0)), f.x), f.y);
}
bool open(vec2 rest, float tear) { return tear > 0.02 && tear > 0.2 + 0.2 * rag(rest * 0.9) + 0.08 * rag(rest * 3.1); }`

const SHADOW = `${HEAD}${RANDOM}${TEAR}
in vec4 vState;
in vec2 vRest;
void main() { if (open(vRest, vState.z)) discard; }`

const FRAGMENT = `${HEAD}${PALETTE}${RANDOM}${LIGHT}${PAINT}${TEAR}
in vec3 vNormal, vWorld;
in vec4 vState;
in vec2 vRest;
out vec4 color;
uniform vec3 uEye, uBase;
uniform float uShow, uCircles;
uniform sampler2D uNoise;
void main() {
  if (open(vRest, vState.z)) discard;
  vec3 v = normalize(uEye - vWorld);
  vec3 n = normalize(vNormal);
  n *= sign(dot(n, v) + 0.0001);
  float strain = clamp(vState.w, 0.0, 1.0);
  vec2 cell = vRest / 6.0;
  float off = abs(length(fract(cell) - 0.5) - 0.4);
  vec2 wide = fwidth(cell);
  float thin = max(max(wide.x, wide.y), 0.0001);
  float ink = smoothstep(0.034 + thin, 0.034 - thin * 0.3, off) * smoothstep(0.32, 0.12, thin) * uCircles;
  vec3 c;
  if (uShow < 0.5) {
    float grain = texture(uNoise, vec2(vRest.x * 0.004, vRest.y * 0.16)).r - 0.5;
    vec2 peel = texture(uNoise, vRest * 0.045).rg - 0.5;
    n = normalize(n + vec3(peel.x, 0.0, peel.y) * 0.22 * strain + vec3(0.0, 0.0, grain * 0.025));
    vec3 base = mix(uBase, uBase * 0.06, ink * 0.9);
    c = steel(base, mix(0.2, 0.36, smoothstep(0.02, 0.4, strain)) + grain * 0.04 + ink * 0.2, vWorld, n, v, vec3(0.03, 0.0, 0.0));
    c = mix(c, surface(base, 0.45, vWorld, n, v), 0.3);
    c = mix(c, vec3(0.5) * (0.2 + abs(n.y)), smoothstep(0.12, 0.3, vState.z) * 0.35);
  } else {
    vec3 p = paint(uShow < 1.5 ? (1.0 - vState.y) / 0.5 : vState.x);
    p = mix(p, vec3(0.004), ink * 0.5);
    c = surface(p * 0.8, 0.4, vWorld, n, v) + p * 0.3;
  }
  color = vec4(c, 1.0);
}`

const percent = (strain: number) => (Math.exp(strain) - 1) * 100
const LIMITS = SHEETS.map(({ limit }) => Array.from({ length: 25 }, (_, i) => -0.36 + (i / 24) * 0.8).flatMap((minor) => [percent(minor), percent(limitAt(limit, minor))]))

/** A sheet metal test: a ball-shaped punch presses a clamped sheet into a dome until it tears. */
export class Press implements Scene {
  orbit: Orbit = { yaw: 0.62, pitch: 0.5, distance: 176, nearest: 55, farthest: 330, low: 0.02, high: 1.45, drift: 0, fov: 0.6, spread: 1.05, target: [0, -8, 0] }
  surfaces = true
  bloom = 0.15
  settle = 700
  programs: Program[]
  private sheet: Program
  private sheetShadow: Program
  private tool: Program
  private toolShadow: Program
  private shop: Shop
  private stream: ReturnType<Device["stream"]>
  private order: WebGLBuffer
  private drawn = 0
  private values = new Float32Array(0)
  private rest = new Float32Array(0)
  private forming: Forming
  private made = ""
  private listed = -1
  private stale = true
  /** Height at which the sheet broke, and the time since then. */
  private broke = 0
  private after = 0
  private picked = -1
  private wait = 0
  private told = ""
  /** How far the punch may rise in a frame on this device, in mm. */
  private stride = 0.1

  constructor(private device: Device, kernel: Kernel) {
    this.sheet = device.program(VERTEX, FRAGMENT)
    this.sheetShadow = device.program(VERTEX, SHADOW)
    this.tool = device.program(TOOL_VERTEX, TOOL_FRAGMENT)
    this.toolShadow = device.program(TOOL_VERTEX, TOOL_SHADOW)
    this.programs = [this.sheet, this.sheetShadow, this.tool, this.toolShadow]
    this.shop = new Shop(device)
    this.stream = device.stream([3, 3, 4, 3])
    this.order = device.gl.createBuffer()!
    this.forming = new Forming(kernel)
  }

  ahead() {
    const models: [string, () => number[]][] = [["frame", stand], ["punch", punch], ["sleeve", sleeve]]
    return models.some(([name, make]) => this.shop.store(name, make))
  }

  enter() {
    this.made = ""
    this.told = ""
  }

  private begin(settings: Record<string, number>) {
    const { forming } = this
    forming.begin(SHEETS[settings.metal], WIDTHS[settings.width], this.grip(settings))
    const { places, columns, rows } = forming
    const full = settings.width === 0
    this.rest = Float32Array.from({ length: (places.length / 2) * 3 }, (_, k) => {
      const i = Math.floor(k / 3)
      const row = Math.floor(i / (columns + 1))
      return k % 3 < 2 ? places[i * 2 + (k % 3)] : !full && (row === 0 || row === rows) ? 0 : 1
    })
    this.values = new Float32Array((places.length / 2) * 13)
    this.listed = -1
    this.stale = true
    this.broke = 0
    this.after = 0
    this.picked = -1
  }

  /** Friction between the punch and the sheet. */
  private grip = (settings: Record<string, number>) => Math.max(0.01, 0.3 - (0.25 * settings.grease) / 80)

  act(_: string, frame: Frame) {
    frame.fadeThen(() => this.begin(frame.settings))
  }

  click(frame: Frame) {
    const { camera, pointer } = frame
    const ray = camera.ray(pointer.x, pointer.y)
    const picture = this.forming.skin()
    let [best, near] = [-1, 16]
    for (let i = 0; i < picture.length / 10; i++) {
      const place = [picture[i * 10] * UNIT, picture[i * 10 + 2] * UNIT, -picture[i * 10 + 1] * UNIT]
      const to = place.map((value, k) => value - camera.eye[k])
      const along = to[0] * ray[0] + to[1] * ray[1] + to[2] * ray[2]
      const away = Math.hypot(...to.map((value, k) => value - ray[k] * along))
      const score = away * away + along * 0.02
      if (away < 3 && score < near) [best, near] = [i, score]
    }
    this.picked = best
    this.told = ""
  }

  update(frame: Frame) {
    const { settings, dt } = frame
    const made = [settings.metal, settings.width].join()
    if (made !== this.made) {
      this.made = made
      this.begin(settings)
    }
    const { forming } = this
    forming.grease(this.grip(settings))
    const start = performance.now()
    const goal = this.broke && settings.push > this.broke ? this.broke : settings.push
    const calm = !this.broke && forming.near > 0.94 ? 0.45 : 1
    const far = Math.min(SPEED * calm * dt, this.stride)
    const moved = forming.press(goal, far)
    if (moved) {
      const spent = performance.now() - start
      this.stride = Math.min(0.6, Math.max(0.03, this.stride * Math.min(1.1, Math.max(0.6, BUDGET / Math.max(spent, 0.1)))))
      this.stale = true
    }
    if (forming.onset && !this.broke && forming.torn > 5 && forming.force < forming.peak * 0.88) {
      this.broke = forming.height
      this.after = 0
      forming.calm()
      frame.sounds.crack(900, 0.5, Math.min(1, 0.45 + forming.peak / 120000), "break")
    }
    if (this.broke && this.after < SNAP) {
      this.after += dt
      if (!moved) forming.rest(24)
      this.stale = true
    }
    this.wait -= dt
    const key = [settings.graph, settings.view, made, this.picked, moved, this.broke].join()
    if (this.wait > 0 && key === this.told) return
    this.wait = 0.08
    this.told = key
    this.tell(frame, moved)
  }

  private tell(frame: Frame, moved: boolean) {
    const { settings } = frame
    const { forming, broke } = this
    const sheet = SHEETS[settings.metal]
    const { onset } = forming
    const height = Math.max(0, forming.height)
    const force = Math.max(0, forming.force) / 1000
    const near = Math.min(1, forming.near)
    const [major, minor] = onset ? [onset.major, onset.minor] : forming.strains(forming.worst)
    const readings = { push: `${height.toFixed(0)} mm`, grease: `${settings.grease}%` }
    const status = broke ? `Torn at ${broke.toFixed(0)} mm` : onset ? "A thin line forms" : near > 0.85 ? `Almost torn, ${Math.round(near * 100)}%` : `Safe, ${Math.round(near * 100)}% of its limit`
    const tip = broke ? "Tap New sheet, then try another width or less grease." : height >= DEEPEST - 1 && !moved ? "It holds to the end. Try a narrow sheet." : moved ? "Watch the printed circles turn into ovals." : "Raise Push until the sheet tears."
    const colors = settings.view === 1 ? { stops: css(VIRIDIS), low: "Full thickness", high: "Half gone" } : settings.view === 2 ? { stops: css(RAINBOW), low: "Safe", high: "Tears" } : undefined
    const known = onset && settings.metal === 0 && settings.width === 0 && settings.grease === 80
    const compare = known ? `\nStarts to tear at ${onset.height.toFixed(1)} mm, ${(onset.force / 1000).toFixed(0)} kN\nAbaqus: ${ABAQUS.height} mm, ${ABAQUS.force.toFixed(0)} kN` : onset ? `\nStarts to tear at ${onset.height.toFixed(1)} mm, ${(onset.force / 1000).toFixed(0)} kN` : ""
    const common = { value: status, status, tip, readings, colors }
    if (settings.graph === 1) {
      frame.curve({
        ...common, points: [...forming.curve, forming.height, forming.force].map((value, i) => (i % 2 ? value / 1000 : value)), axes: ["Force, kN", "Height, mm"],
        about: broke ? "The force drops at once when the sheet tears." : "The force grows as more of the sheet wraps around the ball.",
        note: `Now ${force.toFixed(1)} kN, highest ${(forming.peak / 1000).toFixed(1)} kN${compare}`,
      })
      return
    }
    const way = settings.width === 0 ? "A full disc is stretched both ways, until the dot meets the line." : settings.width === 1 ? "This width only gets longer, until the dot meets the line." : "A narrow sheet gets longer and narrower, until the dot meets the line."
    frame.curve({
      ...common, points: forming.way(onset?.at ?? forming.worst).map(percent), axes: ["Stretch, %", "Stretch across it, %"],
      also: [{ name: "Tears above this line", points: LIMITS[settings.metal] }],
      dots: [{ name: "Weakest spot", x: percent(minor), y: percent(major), chosen: true }],
      about: way,
      note: `${sheet.name}: ${percent(major).toFixed(0)}% longer one way, ${percent(minor).toFixed(0)}% the other${compare}`,
    })
  }

  /** Sends the sheet to the graphics card, without the triangles that have torn. */
  private send() {
    const { forming, values, rest, device } = this
    const { gl } = device
    const picture = forming.skin()
    for (let i = 0; i < values.length / 13; i++) {
      for (let k = 0; k < 10; k++) values[i * 13 + k] = picture[i * 10 + k]
      for (let k = 0; k < 3; k++) values[i * 13 + 10 + k] = rest[i * 3 + k]
    }
    this.stream.write(values)
    if (this.listed !== forming.torn) {
      this.listed = forming.torn
      const order = forming.whole()
      this.stream.bind()
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, this.order)
      gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, order, gl.DYNAMIC_DRAW)
      device.bare()
      this.drawn = order.length
    }
    this.stale = false
  }

  draw(frame: Frame) {
    const { gl } = this.device
    const { settings, light, tint, camera } = frame
    const { forming } = this
    if (this.stale) this.send()
    const state = {
      uTint: tint, uCelsius: 20, uShow: settings.view, uCircles: settings.circles, uBase: SHEETS[settings.metal].color,
      uStops: settings.view === 1 ? STOPS.viridis : STOPS.rainbow,
    }
    const tip = forming.height * UNIT - UNIT / 2
    const tools = (program: Program) => {
      this.shop.put(program, "frame", stand, [0, 0, 0])
      this.shop.put(program, "punch", punch, [0, tip, 0])
      this.shop.put(program, "sleeve", sleeve, [0, tip / 2, 0])
    }
    const metal = (program: Program, sides: number[]) => {
      this.stream.bind()
      for (const uSide of sides) {
        program.use({ uSide })
        gl.drawElements(gl.TRIANGLES, this.drawn, gl.UNSIGNED_INT, 0)
      }
    }
    gl.enable(gl.DEPTH_TEST)
    light.shine(90, BOTTOM, 0.1, (view, projection) => {
      const uMatrix = multiply(projection, view)
      metal(this.sheetShadow.use({ ...state, uMatrix }), [1])
      tools(this.toolShadow.use({ ...state, uMatrix }))
    }, { at: [0, -16, 0], half: 82 })
    frame.backdrop(0.55, true)
    gl.enable(gl.DEPTH_TEST)
    const show = (look: Look) => {
      const values = { ...state, ...look.world, uMatrix: look.matrix, uEye: look.eye }
      tools(light.bind(this.tool.use(values)))
      metal(light.bind(this.sheet.use(values)).texture("uNoise", 0, frame.noise), [1, -1])
      this.device.bare()
    }
    light.floor(show, [74, 74, 0, 0])
    this.device.bare()
    show(light.look())
    if (camera.eye[1] < 4) return
    const picture = this.values
    const lift = 2.2
    const at = (i: number): Vec3 => [picture[i * 13] * UNIT, picture[i * 13 + 2] * UNIT + lift, -picture[i * 13 + 1] * UNIT]
    if (this.picked >= 0) frame.label(`${Math.max(0, percent(picture[this.picked * 13 + 9])).toFixed(0)}% longer, ${((1 - picture[this.picked * 13 + 7]) * 100).toFixed(0)}% thinner`, at(this.picked))
    else if (forming.near > 0.3 && !this.broke) frame.label("Weakest spot", at(forming.corner(forming.worst)))
  }
}
