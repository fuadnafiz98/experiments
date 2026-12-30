import type { Orbit } from "../engine/camera"
import type { Device, Program } from "../engine/gl"
import { HEAD, PALETTE } from "../engine/glsl"
import type { Kernel } from "../engine/kernel"
import { LIGHT, type Look } from "../engine/light"
import { multiply, type Vec3 } from "../engine/math"
import { METALS, soak } from "./alloys"
import { TOOL_FRAGMENT, TOOL_SHADOW, TOOL_VERTEX } from "./lab"
import { indexed, plateFoot, plateTop, pusher, wall, type Model } from "./parts"
import { BEAM, concentration, HIGH, HOLE, LONG, Solid, THICK, WIDE } from "./solid"
import type { Frame, Scene } from "./scene"

/** Largest number of nodes across and along. */
const [ACROSS, ALONG] = [41, 97]
/** Time for the solver in one frame, in ms. A part follows the slider more slowly on a slow device. */
const BUDGET = 7
/** Colours from low to high, and from push over nothing to pull. */
const HEAT = [[0.13, 0.16, 0.42], [0.36, 0.2, 0.62], [0.74, 0.22, 0.47], [0.95, 0.46, 0.22], [0.99, 0.86, 0.4]]
const SIGNED = [[0.2, 0.52, 0.95], [0.16, 0.27, 0.52], [0.34, 0.35, 0.38], [0.6, 0.2, 0.18], [0.98, 0.42, 0.3]]
const css = (stops: number[][]) => stops.map((stop) => `rgb(${stop.map((value) => Math.round(value * 255)).join(" ")})`)
const flat = (stops: number[][]) => stops.flatMap((stop) => [...stop, 1])

/** Draws front, back and the four edges of the grid for every mirrored copy. */
const VERTEX = `${HEAD}
uniform sampler2D uPlaces, uStresses;
uniform mat4 uMatrix;
uniform vec2 uGrid;
uniform vec3 uShift;
uniform float uGrow, uFlip, uSide;
out vec3 vNormal, vWorld;
out vec4 vStress;
out vec2 vCell;
vec2 place(ivec2 at) {
  vec4 p = texelFetch(uPlaces, clamp(at, ivec2(0), ivec2(uGrid) - 1), 0);
  return p.xy + p.zw * uGrow;
}
void main() {
  vec2 mirror = vec2(gl_InstanceID % 2 == 0 ? 1.0 : -1.0, gl_InstanceID < 2 ? uFlip : -uFlip);
  ivec2 size = ivec2(uGrid);
  int corner = gl_VertexID % 6;
  int cell = gl_VertexID / 6;
  ivec2 step_ = ivec2(corner == 1 || corner == 2 || corner == 4 ? 1 : 0, corner == 2 || corner == 4 || corner == 5 ? 1 : 0);
  ivec2 at;
  float z;
  vec3 n;
  if (uSide < 1.5) {
    at = ivec2(cell % (size.x - 1), cell / (size.x - 1)) + step_;
    z = uSide < 0.5 ? 1.0 : -1.0;
    n = vec3(0.0, 0.0, z);
  } else {
    int edge = int(uSide) - 2;
    int along = cell + step_.x;
    at = edge == 0 ? ivec2(along, 0) : edge == 1 ? ivec2(along, size.y - 1) : edge == 2 ? ivec2(0, along) : ivec2(size.x - 1, along);
    ivec2 way = edge < 2 ? ivec2(1, 0) : ivec2(0, 1);
    ivec2 inside = edge == 0 ? ivec2(0, 1) : edge == 1 ? ivec2(0, -1) : edge == 2 ? ivec2(1, 0) : ivec2(-1, 0);
    vec2 line = place(at + way) - place(at - way);
    vec2 out_ = vec2(line.y, -line.x);
    if (dot(out_, place(at + inside) - place(at)) > 0.0) out_ = -out_;
    n = vec3(normalize(out_) * mirror, 0.0);
    z = float(step_.y) * 2.0 - 1.0;
  }
  vStress = texelFetch(uStresses, at, 0);
  vCell = uSide < 1.5 ? vec2(at) : vec2(at.x + at.y, 0.5);
  vWorld = vec3(place(at) * mirror, z * ${(THICK / 2).toFixed(1)}) + uShift;
  vNormal = n;
  gl_Position = uMatrix * vec4(vWorld, 1.0);
}`

const FRAGMENT = `${HEAD}${PALETTE}${LIGHT}
in vec3 vNormal, vWorld;
in vec4 vStress;
in vec2 vCell;
out vec4 color;
uniform vec4 uStops[5];
uniform vec3 uEye;
uniform float uShow, uMost, uMesh, uAxis;
void main() {
  vec3 n = normalize(vNormal);
  vec3 v = normalize(uEye - vWorld);
  float mises = sqrt(max(vStress.x * vStress.x - vStress.x * vStress.y + vStress.y * vStress.y + 3.0 * vStress.z * vStress.z, 0.0));
  float pull = uAxis > 0.5 ? vStress.x : vStress.y;
  float level = uShow < 0.5 ? mises / uMost : uShow < 1.5 ? 0.5 + 0.5 * pull / uMost : vStress.w / uMost;
  level = clamp(level, 0.0, 1.0);
  float q = level * 4.0;
  int i = min(int(q), 3);
  vec3 paint = mix(uStops[i].rgb, uStops[i + 1].rgb, q - float(i));
  paint *= paint;
  float band = level * 10.0;
  float thin = fwidth(band);
  float line = smoothstep(thin * 1.5, thin * 0.5, abs(fract(band + 0.5) - 0.5)) * smoothstep(0.6, 0.2, thin) * step(0.4, band) * step(band, 9.6);
  paint *= 1.0 - 0.35 * line;
  vec2 wide = fwidth(vCell) + 0.0001;
  vec2 near = smoothstep(wide * 1.3, wide * 0.3, abs(fract(vCell + 0.5) - 0.5)) * smoothstep(0.45, 0.15, wide);
  paint = mix(paint, vec3(0.006), 0.42 * max(near.x, near.y) * uMesh);
  vec3 c = surface(paint * 0.8, 0.42, vWorld, n, v) + paint * 0.34;
  if (uShow > 1.5) c = mix(steel(vec3(0.68, 0.7, 0.73) * (1.0 - 0.6 * max(near.x, near.y) * uMesh), 0.24, vWorld, n, v, vec3(0.05, 0.0, 0.0)), c, smoothstep(0.0005, 0.003, vStress.w));
  color = vec4(c, 1.0);
}`

const ways = (x: number, y: number, t: number) => {
  const middle = (x + y) / 2
  const radius = Math.hypot((x - y) / 2, t)
  return { middle, radius, high: middle + radius, low: middle - radius, mises: Math.sqrt(x * x - x * y + y * y + 3 * t * t) }
}

/** A part under load, solved with finite elements while it is loaded. */
export class Solver implements Scene {
  orbit: Orbit = { yaw: 0.42, pitch: 0.14, distance: 205, nearest: 60, farthest: 380, low: -0.5, high: 1.3, drift: 0.02, fov: 0.55, spread: 0.72 }
  surfaces = true
  bloom = 0.1
  settle = 90
  programs: Program[]
  private skin: Program
  private tool: Program
  private shadows: Program[]
  private solid?: Solid
  private places: WebGLTexture
  private stresses: WebGLTexture
  private models = new Map<string, { stream: ReturnType<Device["stream"]>; count: number }>()
  private fresh = true
  private goal = 0
  private oven = 20
  private path: number[] = []
  private slope = 0
  private most = 1
  private probe = { node: 0, right: 1, up: 1 }
  private told = ""
  private broken = false

  constructor(private device: Device, private kernel: Kernel) {
    const { gl } = device
    this.skin = device.program(VERTEX, FRAGMENT)
    this.tool = device.program(TOOL_VERTEX, TOOL_FRAGMENT)
    this.shadows = [device.program(VERTEX, TOOL_SHADOW), device.program(TOOL_VERTEX, TOOL_SHADOW)]
    this.programs = [this.skin, this.tool, ...this.shadows]
    this.places = device.texture(ACROSS, ALONG, gl.RGBA32F, gl.NEAREST)
    this.stresses = device.texture(ACROSS, ALONG, gl.RGBA32F, gl.NEAREST)
  }

  enter() {
    this.told = ""
  }

  private begin(frame: Frame) {
    const { part, metal, size } = frame.settings
    const first = !this.solid || this.solid.part !== part
    this.solid ??= new Solid(this.kernel)
    this.solid.begin(part, metal, (size + 1) / 10)
    for (let i = 0; i < 20 && !this.solid.travel; i++) this.solid.advance(this.solid.furthest * 0.01, 1)
    this.slope = Math.abs(this.solid.force) / 1000 / this.moved
    this.solid.begin(part, metal, (size + 1) / 10)
    this.oven = 20
    this.goal = 0
    this.path = [0, 0]
    this.broken = false
    this.fresh = true
    if (first) {
      const { section, nu } = this.solid
      this.probe = { node: part === BEAM ? section[nu - 1] : section[0], right: 1, up: 1 }
      Object.assign(this.orbit, part === BEAM ? { distance: 150, spread: 1.75, target: [0, -5, 0] } : { distance: 205, spread: 0.72, target: [0, 0, 0] })
    }
  }

  act(_key: string, frame: Frame) {
    frame.fadeThen(() => this.begin(frame))
  }

  private grow(frame: Frame) {
    return this.solid!.part === BEAM ? Math.max(1, frame.settings.grow / 4) : frame.settings.grow
  }

  /** The beam bends downwards on screen, although it is solved the other way up. */
  private get shape() {
    const beam = this.solid!.part === BEAM
    return { beam, flip: beam ? -1 : 1, shift: (beam ? [-LONG / 2, 0, 0] : [0, 0, 0]) as Vec3 }
  }

  /** Where a node is on screen, at the front of the part. */
  private spot(frame: Frame, { node, right, up }: { node: number; right: number; up: number }): Vec3 {
    const { places, moves } = this.solid!
    const { flip, shift } = this.shape
    const grow = this.grow(frame)
    return [(places[node * 2] + moves[node * 2] * grow) * right + shift[0], (places[node * 2 + 1] + moves[node * 2 + 1] * grow) * up * flip, THICK / 2]
  }

  click(frame: Frame) {
    const { camera, pointer } = frame
    const solid = this.solid!
    const ray = camera.ray(pointer.x, pointer.y)
    const side = Math.sign(camera.eye[2]) * (THICK / 2)
    const t = (side - camera.eye[2]) / ray[2]
    const [x, y] = [camera.eye[0] + ray[0] * t, camera.eye[1] + ray[1] * t]
    let [best, near] = [this.probe, Infinity]
    for (const right of this.shape.beam ? [1] : [1, -1])
      for (const up of this.shape.beam ? [1] : [1, -1])
        for (let node = 0; node < solid.count; node++) {
          const [a, b] = this.spot(frame, { node, right, up })
          const away = Math.hypot(a - x, b - y)
          if (away < near) [best, near] = [{ node, right, up }, away]
        }
    if (t < 0 || near > 4) return
    this.probe = best
    this.told = ""
    frame.sounds.crack(5200, 0.02, 0.12, "tick")
    if (frame.settings.graph !== 2) frame.report("graph", 2)
  }

  update(frame: Frame) {
    const { settings, dt } = frame
    if (!this.solid || this.solid.part !== settings.part || this.solid.metal !== settings.metal || Math.abs(this.solid.size * 10 - settings.size - 1) > 0.1) this.begin(frame)
    const solid = this.solid!
    const wanted = (settings.load / 100) * solid.furthest
    const pace = solid.furthest * 0.3 * Math.min(dt, 0.05)
    if (!this.broken || wanted < this.goal) this.goal += Math.max(-pace * 2, Math.min(pace, wanted - this.goal))
    if (dt > 0 && !this.broken) this.oven = soak(this.oven, settings.temperature, dt)
    let changed = false
    const start = performance.now()
    for (let i = 0; dt > 0 && i < 4 && performance.now() - start < BUDGET; i++) changed = solid.advance(this.goal, 1, this.oven) || changed
    if (changed) {
      this.fresh = true
      const force = this.force
      const moved = this.moved
      const last = this.path.length - 2
      if (Math.hypot((moved - this.path[last]) / this.reach, (force - this.path[last + 1]) / (this.slope * this.reach)) > 1 / 160) this.path.push(moved, force)
      if (this.path.length > 1200) this.path.splice(2, 2)
      this.crack(frame)
    }
    if (this.fresh) this.send()
    const { stresses } = solid
    let most = 0
    for (let i = 0; i < stresses.length; i += 4) {
      const value = settings.view === 0 ? ways(stresses[i], stresses[i + 1], stresses[i + 2]).mises : settings.view === 1 ? Math.abs(stresses[i + (this.shape.beam ? 0 : 1)]) : stresses[i + 3]
      if (value > most) most = value
    }
    this.most = Math.max(most, settings.view === 2 ? 0.02 : solid.limit)
    const key = [solid.travel, solid.celsius, settings.graph, settings.view, this.probe.node, solid.size, solid.part, solid.metal].join()
    if (this.fresh || key !== this.told) {
      this.told = key
      this.fresh = false
      this.tell(frame)
    }
  }

  /** Glass does not yield, so it breaks where the pull first reaches its strength. */
  private crack(frame: Frame) {
    const solid = this.solid!
    const metal = METALS[solid.metal]
    if (metal.snap || this.broken) return
    const { stresses } = solid
    for (let node = 0; node < solid.count; node++) {
      if (ways(stresses[node * 4], stresses[node * 4 + 1], stresses[node * 4 + 2]).high < metal.peak) continue
      this.broken = true
      this.goal = solid.travel
      this.probe = { node, right: 1, up: 1 }
      frame.sounds.crack(6500, 0.7, 0.8, "break")
      if (solid.travel) frame.report("load", Math.max(1, Math.round((solid.travel / solid.furthest) * 100)))
      return
    }
  }

  /** The force in kN. A plate that is squeezed has a negative one. */
  private get force() {
    const { force, part } = this.solid!
    return (part === BEAM ? Math.abs(force) : force) / 1000
  }

  /** How far the clamps move apart, or how far the end of the beam goes down, in mm. */
  private get moved() {
    return this.solid!.travel * (this.solid!.part === BEAM ? 1 : 2)
  }

  private get reach() {
    return this.solid!.furthest * (this.solid!.part === BEAM ? 1 : 2)
  }

  private get inner() {
    const { part, places, nu, nv } = this.solid!
    if (part === BEAM) return []
    const at = (i: number, j: number) => [places[(j * nu + i) * 2], places[(j * nu + i) * 2 + 1]]
    const [u, v] = [nu - 1, nv - 1]
    const lines = [[at(1, 0), at(u, 0)], [at(1, v), at(u, v)], [at(0, 1), at(0, v)], [at(u, 1), at(u, v)]]
    return lines.flatMap(([a, b], i) => [0, 1].some((k) => Math.abs(a[k]) < 1e-3 && Math.abs(b[k]) < 1e-3) ? [i + 2] : [])
  }

  private send() {
    const { gl } = this.device
    const solid = this.solid!
    const { places, moves, count, nu, nv } = solid
    const rows = new Float32Array(count * 4)
    for (let i = 0; i < count; i++) rows.set([places[i * 2], places[i * 2 + 1], moves[i * 2], moves[i * 2 + 1]], i * 4)
    this.device.upload(this.places, nu, nv, gl.RGBA, gl.FLOAT, rows)
    this.device.upload(this.stresses, nu, nv, gl.RGBA, gl.FLOAT, solid.stresses.slice())
  }

  private tell(frame: Frame) {
    const solid = this.solid!
    const { settings } = frame
    const { stresses, places, nominal, part } = solid
    const metal = METALS[solid.metal]
    const beam = part === BEAM
    const cold = solid.celsius < 21
    const value = `${this.force.toFixed(Math.abs(this.force) < 10 ? 2 : 1).replace("-", "−")} kN`
    const readings = { load: value, temperature: `${solid.celsius.toFixed(0)} °C` }
    const limit = cold ? "" : `\nYield strength at ${solid.celsius.toFixed(0)} °C: ${solid.limit.toFixed(0)} MPa`
    const yields = solid.strain > 0.0005
    const state = this.broken ? `Glass breaks here at ${metal.peak} MPa` : yields ? `Yielding, up to ${(solid.strain * 100).toFixed(1)}%` : (!beam && solid.force < -500 ? "Squeezed: the clamps hold it" : "Still elastic: it springs back")
    const signed = settings.view === 1
    const top = settings.view === 2 ? `${(this.most * 100).toFixed(0)}%` : `${this.most.toFixed(0)} MPa`
    const colors = { stops: css(signed ? SIGNED : HEAT), low: signed ? `−${top}` : "0", high: top }
    if (settings.graph === 1) {
      const end = this.path[this.path.length - 2]
      const slope = this.slope * solid.spring
      const line = Math.min(this.reach, Math.max(...this.path.filter((_, i) => i % 2 === 0)), (Math.max(...this.path.filter((_, i) => i % 2)) * 1.15) / Math.max(slope, 1e-9))
      frame.curve({
        points: this.path.slice(), axes: ["Force, kN", "Movement, mm"], value, mark: end, colors, readings,
        note: `${state}\nStiffness ${slope.toFixed(slope < 10 ? 2 : 0)} kN/mm${limit}`, also: [{ name: "If it never yielded", points: [0, 0, line, line * slope] }],
      })
      return
    }
    if (settings.graph === 2) {
      const [x, y, t] = stresses.subarray(this.probe.node * 4, this.probe.node * 4 + 3)
      const { middle, radius, high, low, mises } = ways(x, y, t)
      const points: number[] = []
      for (let i = 0; i <= 72; i++) points.push(middle + radius * Math.cos((i / 36) * Math.PI), radius * Math.sin((i / 36) * Math.PI))
      frame.curve({
        points, axes: ["Shear stress, MPa", "Pull, MPa"], value: `${radius.toFixed(0)} MPa`, equal: true, colors, readings,
        dots: [{ name: "x", x, y: t, chosen: true }, { name: "y", x: y, y: -t, chosen: true }],
        note: `Main stresses ${high.toFixed(0)} and ${low.toFixed(0)} MPa\nLargest shear ${(Math.max(high, 0) / 2 - Math.min(low, 0) / 2).toFixed(0)} MPa\nVon Mises ${mises.toFixed(0)}, ${metal.snap ? `yields at ${solid.limit.toFixed(0)}` : `breaks at ${metal.peak} MPa of pull`}`,
      })
      return
    }
    const { section, cut } = solid
    const points = section.flatMap((node) => beam ? [-places[node * 2 + 1], stresses[node * 4]] : [Math.abs(places[node * 2] - places[section[0] * 2]), stresses[node * 4 + 1]])
    if (beam) {
      const share = ((LONG - places[section[0] * 2]) / LONG) * nominal
      frame.curve({
        points, axes: ["Pull or push, MPa", "Height, mm"], value, colors, readings, also: [{ name: "Elastic beam theory", points: [-cut, -share, cut, share] }],
        note: `${state}\nCut ${places[section[0] * 2].toFixed(0)} mm from the wall${limit}`,
      })
      return
    }
    const gross = nominal * (1 - solid.size)
    const kirsch = Array.from({ length: 60 }, (_, i) => {
      const away = ((WIDE - cut) * i) / 59
      const near = (cut / (cut + away)) ** 2
      return [away, gross * (1 + near / 2 + 1.5 * near * near)]
    }).flat()
    const factor = Math.abs(points[1] / (nominal || 1))
    frame.curve({
      points, axes: ["Pull, MPa", part === HOLE ? "From the hole, mm" : part === 1 ? "From the slot, mm" : "From the notch, mm"], value, colors, readings,
      also: [part === HOLE ? { name: "Kirsch, very wide plate", points: kirsch } : { name: "Mean", points: [0, nominal, WIDE - cut, nominal] }],
      note: Math.abs(this.force) < 0.01 ? "Raise Load to begin" : `${factor.toFixed(2)}× the mean at the edge${yields || !cold ? "" : `\nHandbook ${concentration(part, solid.size).toFixed(2)}×`}\n${state}${limit}`,
    })
  }

  private model(name: string, make: () => Model) {
    let model = this.models.get(name)
    if (!model) {
      const { corners, order } = indexed(make())
      model = { stream: this.device.stream([3, 3, 3]), count: order.length }
      model.stream.write(corners, true)
      model.stream.index(order)
      this.models.set(name, model)
    }
    return model
  }

  draw(frame: Frame) {
    const { gl } = this.device
    const { settings, light, tint } = frame
    const solid = this.solid!
    const { beam, flip, shift } = this.shape
    const { nu, nv } = solid
    const grow = this.grow(frame)
    const state = {
      uTint: tint, uGrid: [nu, nv], uShift: shift, uGrow: grow, uFlip: flip, uShow: settings.view, uMost: this.most, uMesh: settings.mesh, uAxis: beam ? 1 : 0,
      uStops: new Float32Array(flat(settings.view === 1 ? SIGNED : HEAT)), uCelsius: solid.celsius,
    }
    /** Sides of the grid that lie on a mirror line are inside the metal. */
    const inner = this.inner
    const part = (program: Program) => {
      this.device.bare()
      program.texture("uPlaces", 0, this.places).texture("uStresses", 1, this.stresses)
      const copies = beam ? 1 : 4
      const cells = [(nu - 1) * (nv - 1), (nu - 1) * (nv - 1), nu - 1, nu - 1, nv - 1, nv - 1]
      cells.forEach((cells, side) => {
        if (inner.includes(side)) return
        program.use({ uSide: side })
        gl.drawArraysInstanced(gl.TRIANGLES, 0, cells * 6, copies)
      })
    }
    const put = (program: Program, name: string, make: () => Model, place: Vec3) => {
      const { stream, count } = this.model(name, make)
      program.use({ uPlace: place, uTurn: 0, uShow: 0 })
      stream.bind()
      gl.drawElements(gl.TRIANGLES, count, gl.UNSIGNED_INT, 0)
    }
    const tools = (program: Program) => {
      if (beam) {
        const tip = nu * (nv - 1)
        put(program, "wall", wall, shift)
        put(program, "pusher", pusher, [LONG / 2 - 3, this.spot(frame, { node: tip, right: 1, up: 1 })[1] + 0.05, 0])
      } else {
        const apart = HIGH + solid.travel * grow
        put(program, "plate top", plateTop, [0, apart, 0])
        put(program, "plate foot", plateFoot, [0, -apart, 0])
      }
    }
    frame.backdrop(0.55, true)
    const level = beam ? -30 : -HIGH - 14 - solid.travel * grow
    light.shine(beam ? 62 : 66, level, 0.14, (view, projection) => {
      const uMatrix = multiply(projection, view)
      part(this.shadows[0].use({ ...state, uMatrix }))
      tools(this.shadows[1].use({ ...state, uMatrix }))
    })
    const show = (look: Look) => {
      const values = { ...state, ...look.world, uMatrix: look.matrix, uEye: look.eye }
      tools(light.bind(this.tool.use(values)))
      part(light.bind(this.skin.use(values)))
      this.device.bare()
    }
    light.floor(show, beam ? [56, 24] : [36, 26])
    this.device.bare()
    show(light.look())
    if (settings.graph === 2 || this.broken) {
      const at = this.spot(frame, this.probe)
      if (frame.camera.eye[2] < 0) at[2] = -at[2]
      const [x, y, t] = solid.stresses.subarray(this.probe.node * 4, this.probe.node * 4 + 3)
      frame.label(this.broken ? "Glass breaks here" : `${ways(x, y, t).mises.toFixed(0)} MPa`, at)
    }
  }
}
