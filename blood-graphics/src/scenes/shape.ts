import type { Orbit } from "../engine/camera"
import type { Device, Program } from "../engine/gl"
import { HEAD, PALETTE } from "../engine/glsl"
import type { Kernel } from "../engine/kernel"
import { LIGHT, type Look } from "../engine/light"
import { multiply, type Vec3 } from "../engine/math"
import { METALS } from "./alloys"
import { Carving, NX, NY, PLANS, THICK } from "./carving"
import { arrow, css, free, PAINT, pin, RAINBOW, STOPS } from "./cover"
import { TOOL_SHADOW } from "./lab"
import { BRIGHT, DARK } from "./parts"
import type { Frame, Scene } from "./scene"
import { Shop } from "./shop"

/** One unit of the picture is 2 mm. */
const UNIT = 0.5
const FLOOR = -12
const BUDGET = 8

/** The plate lies flat: its height on the plan runs away from the viewer. */
const world = (x: number, y: number, z = 0): Vec3 => [(x - NX / 2) * UNIT, z * UNIT, (NY / 2 - y) * UNIT]

const VERTEX = `${HEAD}
layout(location = 0) in vec3 aPlace;
layout(location = 1) in vec3 aNormal;
uniform mat4 uMatrix;
uniform float uTop, uUnder;
out vec3 vWorld, vNormal;
out vec2 vPlan;
void main() {
  vPlan = aPlace.xy;
  vNormal = uTop > 0.5 ? vec3(0.0, 1.0 - 2.0 * uUnder, 0.0) : vec3(aNormal.x, 0.0, -aNormal.y);
  vWorld = vec3((aPlace.x - ${NX / 2}.0) * ${UNIT}, aPlace.z * (1.0 - 2.0 * uUnder) * ${UNIT}, (${NY / 2}.0 - aPlace.y) * ${UNIT});
  gl_Position = uMatrix * vec4(vWorld, 1.0);
}`

const FRAGMENT = `${HEAD}${PALETTE}${LIGHT}${PAINT}
in vec3 vWorld, vNormal;
in vec2 vPlan;
out vec4 color;
uniform sampler2D uPicture;
uniform vec4 uHoles[5];
uniform vec3 uEye;
uniform float uTop, uMost, uShow;
vec4 look(vec2 p) { return texture(uPicture, (p + 0.5) / vec2(${NX + 1}.0, ${NY + 1}.0)); }
void main() {
  vec3 v = normalize(uEye - vWorld);
  vec3 n = normalize(vNormal);
  vec4 here = look(vPlan - (uTop > 0.5 ? vec2(0.0) : vec2(vNormal.x, -vNormal.z) * 2.2));
  float ring = 0.0;
  vec3 streak = vec3(1.0, 0.0, 0.0);
  if (uTop > 0.5) {
    vec2 slope = vec2(look(vPlan + vec2(1.0, 0.0)).r - look(vPlan - vec2(1.0, 0.0)).r, look(vPlan + vec2(0.0, 1.0)).r - look(vPlan - vec2(0.0, 1.0)).r) * 0.5;
    float steep = length(slope) + 0.0001;
    float edge = (here.r - 0.5) / steep;
    float round_ = (1.0 - smoothstep(0.0, 0.9, edge)) * step(0.05, steep);
    n = normalize(n + vec3(-slope.x, 0.0, slope.y) / steep * round_ * 1.1);
    for (int i = 0; i < 5; i++) {
      vec2 q = vPlan - uHoles[i].xy;
      float far = length(q);
      if (uHoles[i].z > 0.0 && far < uHoles[i].z + 5.0) {
        ring = 1.0;
        streak = vec3(-q.y, 0.0, -q.x) / far;
        float cut_ = smoothstep(0.35, 0.1, abs(far - uHoles[i].z - 4.6));
        n = normalize(n + vec3(q.x, 0.0, -q.y) / far * cut_ * 0.5);
      }
    }
  } else streak = vec3(0.0, 1.0, 0.0);
  float seed = ring > 0.5 ? 0.0 : fract(sin(floor(vPlan.y * 14.0) * 12.9898) * 43758.5453) - 0.5;
  float clear = smoothstep(0.12, 0.03, fwidth(vPlan.y));
  vec3 metal = steel(vec3(0.7, 0.72, 0.75) * (1.0 + 0.07 * seed * clear * uTop), 0.2, vWorld, normalize(n + vec3(0.0, 0.0, 0.03 * seed * clear * uTop)), v, streak * 0.12);
  if (uShow < 0.5) { color = vec4(metal, 1.0); return; }
  vec3 p = paint((uShow < 1.5 ? here.g : here.b) / uMost);
  color = vec4(surface(p * 0.85, 0.32, vWorld, n, v) + p * 0.3, 1.0);
}`

/** Finds the lightest shape that carries a load, by taking away the metal that does little. */
export class Shape implements Scene {
  orbit: Orbit = { yaw: 0.12, pitch: 0.98, distance: 130, nearest: 40, farthest: 260, low: 0.25, high: 1.5, drift: 0.008, fov: 0.55, spread: 1.45, target: [0, 0, 0] }
  surfaces = true
  bloom = 0.1
  settle = 90
  programs: Program[]
  private device: Device
  private kernel: Kernel
  private look: Program
  private shadow: Program
  private free: Program[]
  private shop: Shop
  private carving: Carving | null = null
  private top: ReturnType<Device["stream"]>
  private walls: ReturnType<Device["stream"]>
  private picture: WebGLTexture
  private counts = [0, 0]
  private work: Generator<void> | null = null
  private plan = -1
  private share = 0
  private pulls: [number, number][] = []
  private seen = -1
  private told = ""
  /** The highest values of the picture, which follow slowly so that the colours stay calm. */
  private most = [0, 0]
  private first = 1

  constructor(device: Device, kernel: Kernel) {
    this.device = device
    this.kernel = kernel
    this.look = device.program(VERTEX, FRAGMENT)
    this.shadow = device.program(VERTEX, TOOL_SHADOW)
    this.free = free(device)
    this.programs = [this.look, this.shadow, ...this.free]
    this.shop = new Shop(device)
    this.top = device.stream([3])
    this.walls = device.stream([3, 3])
    this.picture = device.texture(NX + 1, NY + 1, device.gl.RGBA16F, device.gl.LINEAR)
  }

  enter() {
    this.told = ""
  }

  private begin(plan: number) {
    this.carving ??= new Carving(this.kernel)
    this.plan = plan
    this.pulls = PLANS[plan].holes.flatMap((hole) => (hole.pull ? [[...hole.pull] as [number, number]] : []))
    this.carving.begin(PLANS[plan], this.pulls)
    this.work = null
    this.seen = -1
    this.most = [0, 0]
  }

  act(_key: string, frame: Frame) {
    this.begin(frame.settings.plan)
  }

  click(frame: Frame) {
    const { camera, pointer } = frame
    const ray = camera.ray(pointer.x, pointer.y)
    const t = ((THICK / 2) * UNIT - camera.eye[1]) / ray[1]
    if (t < 0 || !this.carving) return
    const x = (camera.eye[0] + ray[0] * t) / UNIT + NX / 2
    const y = NY / 2 - (camera.eye[2] + ray[2] * t) / UNIT
    let [best, near] = [-1, Infinity]
    const pulled = PLANS[this.plan].holes.filter((hole) => hole.pull)
    pulled.forEach((hole, i) => {
      const away = Math.hypot(hole.x - x, hole.y - y)
      if (away < near) [best, near] = [i, away]
    })
    if (near < 3 || near > 80) return
    this.pulls[best] = [(x - pulled[best].x) / near, (y - pulled[best].y) / near]
    this.carving.load(this.pulls)
    this.work = null
    this.told = ""
    frame.sounds.crack(3200, 0.03, 0.25, "tick")
  }

  update(frame: Frame) {
    const { settings, dt } = frame
    if (this.plan !== settings.plan) this.begin(settings.plan)
    const carving = this.carving!
    const wanted = settings.left / 100
    if (Math.abs(this.share - wanted) > 1e-6) {
      this.share = wanted
      if (carving.settled) carving.load(this.pulls)
    }
    const start = performance.now()
    while ((dt > 0 || !carving.round) && !carving.settled && performance.now() - start < BUDGET) {
      this.work ??= carving.advance(wanted)
      if (this.work.next().done) {
        this.work = null
        if (carving.round === 1) this.first = carving.work
        break
      }
    }
    if (carving.round !== this.seen && !this.work && carving.round) {
      this.seen = carving.round
      const { gl } = this.device
      const { kernel } = this
      this.top.write(kernel.floats(carving.top, carving.corners * 3))
      this.walls.write(kernel.floats(carving.walls, carving.sides * 6))
      this.counts = [carving.corners, carving.sides]
      this.device.upload(this.picture, NX + 1, NY + 1, gl.RGBA, gl.FLOAT, kernel.floats(carving.picture))
      const ease = this.most[0] ? 0.12 : 1
      this.most = [carving.highest, carving.furthest].map((value, i) => this.most[i] + (value - this.most[i]) * ease)
    }
    const key = [carving.round, carving.settled, settings.load, settings.metal, settings.view, settings.graph].join()
    if (key === this.told || !carving.round) return
    this.told = key
    this.tell(frame, carving)
  }

  private tell(frame: Frame, carving: Carving) {
    const { settings } = frame
    const metal = METALS[settings.metal]
    const force = (settings.load / 100) * PLANS[this.plan].force * (metal.yield / 276)
    const newton = force * 1e3
    const stiff = metal.stiffness * 1e3
    const stress = (carving.highest * newton) / THICK
    const far = (carving.furthest * newton) / (stiff * THICK)
    const grams = (carving.grams * metal.density) / 1e3
    const whole = grams / carving.share
    const share = Math.round(carving.share * 100)
    const over = stress > metal.yield
    const softer = carving.work / this.first
    const status = carving.settled ? `Finished with ${share}% of the metal` : `Taking metal away, ${share}% left`
    const [, reach] = this.most
    const colors = settings.view === 0 ? undefined : settings.view === 1
      ? { stops: css(RAINBOW), low: "0", high: `${((this.most[0] * 0.8 * newton) / THICK).toFixed(0)} MPa` }
      : { stops: css(RAINBOW), low: "Still", high: `${((reach * newton) / (stiff * THICK)).toFixed(2)} mm` }
    frame.curve({
      points: carving.history.flatMap((work, i) => [i + 1, this.first / work * 100]), axes: ["Stiffness, %", "Rounds"], value: status, status, colors,
      readings: { load: `${force.toFixed(1)} kN`, left: `${share}%` },
      about: carving.settled ? `It is ${(100 - share)}% lighter than the full plate and ${softer.toFixed(1)} times softer. Every bar runs where the force flows.` : "Metal that carries little is taken away, and metal that works hard stays. The solver balances all the forces again after every round.",
      tip: over ? "The metal would yield. Lower Load or leave more metal." : carving.settled ? "Tap beside a yellow arrow to turn its pull. The part grows into a new shape." : undefined,
      note: `${grams.toFixed(0)} g of ${whole.toFixed(0)} g, ${metal.name}\nHighest stress ${stress.toFixed(0)} of ${metal.yield} MPa\nMoves ${far.toFixed(far < 0.1 ? 3 : 2)} mm`,
    })
  }

  draw(frame: Frame) {
    const { gl } = this.device
    const { settings, light, tint } = frame
    const holes = PLANS[this.plan].holes
    const rings = new Float32Array(20)
    holes.forEach((hole, i) => rings.set([hole.x, hole.y, hole.r, 0], i * 4))
    const state = { uTint: tint, uShow: settings.view, uMost: settings.view === 1 ? this.most[0] * 0.8 : this.most[1], uStops: STOPS.rainbow, uHoles: rings, uCelsius: 20, uTurn: 0 }
    const plate = (program: Program) => {
      program.texture("uPicture", 0, this.picture)
      program.use({ uTop: 1, uUnder: 0 })
      this.top.bind()
      gl.drawArrays(gl.TRIANGLES, 0, this.counts[0])
      program.use({ uUnder: 1 })
      gl.drawArrays(gl.TRIANGLES, 0, this.counts[0])
      program.use({ uTop: 0, uUnder: 0 })
      this.walls.bind()
      gl.drawArrays(gl.TRIANGLES, 0, this.counts[1])
      this.device.bare()
    }
    const extras = (program: Program) => {
      let i = 0
      for (const hole of holes) {
        if (hole.hold) {
          program.use({ uAlong: [0, 1, 0], uSize: hole.r * UNIT * (hole.hold === "y" ? 0.82 : 1) })
          this.shop.put(program, hole.hold === "y" ? "roller" : "pin", pin(hole.hold === "y" ? BRIGHT : DARK), world(hole.x, hole.y, 1))
          continue
        }
        const [x, y] = this.pulls[i++]
        program.use({ uAlong: [x, 0, -y], uSize: 0.62 })
        const tip = world(hole.x + x * (hole.r + 11), hole.y + y * (hole.r + 11), THICK / 2 + 3.4)
        this.shop.put(program, "arrow", arrow, tip)
      }
    }
    gl.enable(gl.DEPTH_TEST)
    light.shine(62, FLOOR, 0.08, (view, projection) => {
      const uMatrix = multiply(projection, view)
      plate(this.shadow.use({ ...state, uMatrix }))
      extras(this.free[1].use({ ...state, uMatrix }))
    })
    frame.backdrop(0.55, true)
    gl.enable(gl.DEPTH_TEST)
    const show = (look: Look) => {
      const values = { ...state, ...look.world, uMatrix: look.matrix, uEye: look.eye }
      plate(light.bind(this.look.use(values)))
      extras(light.bind(this.free[0].use(values)))
      this.device.bare()
    }
    light.floor(show, [62, 40])
    this.device.bare()
    show(light.look())
  }
}
