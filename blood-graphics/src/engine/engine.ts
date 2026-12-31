import { Atoms } from "../scenes/atoms"
import { SCENES } from "../scenes/catalog"
import { Milling } from "../scenes/milling"
import { Rotor } from "../scenes/rotor"
import { Shape } from "../scenes/shape"
import { Press } from "../scenes/press"
import { Stop } from "../scenes/stop"
import { Tester } from "../scenes/tester"
import { Wing } from "../scenes/wing"
import { Bay } from "../scenes/bay"
import { Chimes } from "../scenes/chimes"
import { Convection } from "../scenes/convection"
import { Flames } from "../scenes/flames"
import { Patterns } from "../scenes/patterns"
import { Ribbed } from "../scenes/ribbed"
import { Rings } from "../scenes/rings"
import { Smoke } from "../scenes/smoke"
import { Soap } from "../scenes/soap"
import { Solver } from "../scenes/solver"
import { Dendrites } from "../scenes/dendrites"
import { Galaxy } from "../scenes/galaxy"
import { Flow } from "../scenes/flow"
import { Gyroid } from "../scenes/gyroid"
import { Giant } from "../scenes/giant"
import { Gold } from "../scenes/gold"
import { Hole } from "../scenes/hole"
import { Ink } from "../scenes/ink"
import { Lab } from "../scenes/lab"
import { Liquid } from "../scenes/liquid"
import { Interference } from "../scenes/interference"
import { Maker } from "../scenes/maker"
import { Lathe } from "../scenes/lathe"
import { Marbling } from "../scenes/marbling"
import { Orbitals } from "../scenes/orbitals"
import type { Frame, Scene, SceneClass } from "../scenes/scene"
import { Slip } from "../scenes/slip"
import { Tunnel } from "../scenes/tunnel"
import { Camera } from "./camera"
import { Device, type Program, type Smooth, type Target } from "./gl"
import { BACKDROP, SCREEN } from "./glsl"
import type { Kernel } from "./kernel"
import type { Command, Mark, Report } from "./messages"
import { Clock } from "./clock"
import { Pace } from "./pace"
import { Sounds } from "./sounds"
import { tintOf } from "./tints"
import { Light } from "./light"
import { Post } from "./post"

const CLASSES: Record<string, SceneClass> = {
  atoms: Atoms, dendrites: Dendrites, gyroid: Gyroid, orbitals: Orbitals, flow: Flow, liquid: Liquid, hole: Hole,
  chimes: Chimes, lab: Lab, slip: Slip, ink: Ink, galaxy: Galaxy, solver: Solver,
  soap: Soap, flames: Flames, convection: Convection, patterns: Patterns,
  smoke: Smoke, gold: Gold, marbling: Marbling, giant: Giant, tunnel: Tunnel,
  ribbed: Ribbed, rings: Rings, interference: Interference, lathe: Lathe, bay: Bay, milling: Milling, rotor: Rotor, wing: Wing, tester: Tester, shape: Shape, stop: Stop, press: Press, maker: Maker,
}

const MOST_PIXELS = 3840 * 2160
const MOST_TOUCH_PIXELS = 3000 * 2000
/** The most that the page chooses by itself. */
const USUAL_PIXELS = 6_000_000
const MOST_SMOOTH_PIXELS = 3_600_000
const SMOOTH_FROM = 0.85

/**
 * A slow device first gives up shadows, rays and reflections, then the pixels beyond those that the eye can see:
 * `floor` keeps one for each pixel of a plain screen, and two for each point of a dense one. Only a very slow device goes below it.
 */
const sharpness = (effort: number, floor: number) =>
  effort >= 0.6 ? floor + (1 - floor) * Math.min(1, (effort - 0.6) / 0.25) : floor * (effort / 0.6) ** 0.7
const richness = (effort: number) => Math.max(0, Math.min(1, (effort - 0.6) / 0.3))

export class Engine {
  private device: Device
  private post: Post
  private backdrop: Program
  private noise: WebGLTexture
  private camera = new Camera()
  private scenes = new Map<string, Scene>()
  private values: Record<string, Record<string, number>> = {}
  private current = ""
  private wanted = ""
  private pending: (() => void) | null = null
  private fade = 0
  private output!: Target
  private depth!: WebGLTexture
  private smooth: Smooth | null = null
  private smoothable = true
  private best = false
  private tint = tintOf("lab", 0).slice()
  private palette = 0
  private pointer = { x: 0, y: 0, active: false, held: false }
  private size = { width: 1, height: 1, ratio: 1, native: 1, touch: false }
  private playing = true
  private sounds: Sounds
  private inset = { top: 0, bottom: 0 }
  private light: Light
  private visible = true
  private time = 0
  private last = 0
  private stale = true
  private reported = 0
  private started = false
  private queue: string[] = []
  private prepared = 0
  private resting = false
  private touched = 0
  private turns = 0
  private pace = new Pace({ scale: 0.65, detail: 1 })
  private clock: Clock
  private labels: Mark[] = []
  private labelled = false
  private settled = new Set<Scene>()

  constructor(private canvas: OffscreenCanvas | HTMLCanvasElement, private kernel: Kernel, private send: (report: Report) => void) {
    const gl = canvas.getContext("webgl2", {
      alpha: false, antialias: false, depth: false, stencil: false, powerPreference: "high-performance", desynchronized: false,
    }) as WebGL2RenderingContext | null
    if (!gl) throw new Error("WebGL 2 is unavailable")
    this.device = new Device(gl)
    this.clock = new Clock(gl, (cost) => this.pace.measure(cost))
    this.sounds = new Sounds(kernel, send)
    this.post = new Post(this.device)
    this.light = new Light(this.device)
    this.backdrop = this.device.program(SCREEN, BACKDROP)
    for (const scene of SCENES) {
      this.values[scene.id] = {}
      for (const setting of scene.settings) if (setting.kind !== "action") this.values[scene.id][setting.key] = setting.value
    }
    const block = kernel.reserve(256 * 256 * 4, 1)
    kernel.call("noise", block, 256)
    this.noise = this.device.texture(256, 256, gl.RGBA8, gl.LINEAR, gl.REPEAT)
    this.device.upload(this.noise, 256, 256, gl.RGBA, gl.UNSIGNED_BYTE, kernel.bytes(block))
    canvas.addEventListener("webglcontextlost", (event) => {
      event.preventDefault()
      this.send({ type: "failed", message: "The graphics device was reset. Reload the page to continue." })
    })
  }

  handle(command: Command) {
    this.touched = performance.now()
    switch (command.type) {
      case "resize":
        if (command.touch !== this.size.touch) this.pace.begin(command.touch ? { scale: 0.7, detail: 0.6 } : { scale: 0.65, detail: 1 })
        this.size = command
        this.stale = true
        break
      case "scene":
        this.wanted = command.scene
        this.make(command.scene)
        break
      case "set":
        this.values[command.scene][command.key] = command.value
        break
      case "palette":
        this.palette = command.value
        break
      case "picture":
        this.best = command.best
        this.stale = true
        this.pace.skip()
        break
      case "act":
        this.scenes.get(this.current)?.act?.(command.key, this.frame(0))
        break
      case "drag":
        if (!this.scenes.get(this.current)?.grab) this.camera.drag(command.x, command.y)
        break
      case "hold":
        this.camera.hold(command.held)
        this.pointer.held = command.held
        if (command.held) this.scenes.get(this.current)?.press?.(this.frame(0))
        break
      case "zoom":
        this.camera.scale(command.amount)
        break
      case "point":
        this.pointer = { ...this.pointer, x: command.x, y: command.y, active: command.active }
        break
      case "click":
        this.scenes.get(this.current)?.click?.(this.frame(0))
        break
      case "inset":
        this.inset = command
        break
      case "rest":
        this.resting = command.resting
        this.pace.skip()
        break
      case "play":
        this.playing = command.playing
        break
      case "visible":
        this.visible = command.visible
        this.last = 0
        this.pace.skip()
        if (this.visible && this.started) this.request()
        break
    }
  }

  start(scene: string) {
    this.wanted = scene
    this.make(scene).programs.forEach((program) => program.prepare())
    this.started = true
    this.request()
  }

  private make(id: string) {
    let scene = this.scenes.get(id)
    if (!scene) {
      scene = new CLASSES[id](this.device, this.kernel)
      this.scenes.set(id, scene)
    }
    return scene
  }

  /** Whether the picture hardly matters: behind the gallery, or paused and untouched. */
  private get calm() {
    return this.fade === 1 && this.wanted === this.current && (this.resting || (!this.playing && performance.now() - this.touched > 1500))
  }

  private scheduled = false
  private request() {
    if (this.scheduled) return
    this.scheduled = true
    requestAnimationFrame((now) => {
      this.scheduled = false
      if (!this.visible) return
      if (!this.pace.turn(now, this.clock.full) || (this.calm && ++this.turns % 6)) return this.request()
      try {
        this.tick(now)
        this.request()
      } catch (error) {
        this.send({ type: "failed", message: String(error) })
      }
    })
  }

  /** The canvas always has every pixel of the screen. The picture inside it can have fewer, or more on the best setting. */
  private fit() {
    const { width, height, ratio, native, touch } = this.size
    const most = touch ? MOST_TOUCH_PIXELS : MOST_PIXELS
    const full = Math.min(this.best ? Math.max(ratio, touch ? 3.5 : 3) : ratio, Math.sqrt((this.best ? most : Math.min(most, USUAL_PIXELS)) / (width * height)))
    const screen = Math.min(native, 3, Math.sqrt(most / (width * height)))
    const round = (size: number, scale: number) => Math.max(2, Math.round(size * scale))
    const [across, down] = [round(width, screen), round(height, screen)]
    const scale = full * (this.best ? 1 : sharpness(this.pace.level.scale, Math.min(1, Math.min(native, touch ? 2 : 1.5) / full)))
    const [w, h] = [round(width, scale), round(height, scale)]
    this.stale = false
    if (this.canvas.width !== across || this.canvas.height !== down) {
      this.canvas.width = across
      this.canvas.height = down
    }
    if (this.output?.width === w && this.output.height === h) return
    const { gl } = this.device
    this.output?.dispose()
    this.smooth?.dispose()
    this.smooth = null
    this.smoothable = width * height * full * full <= MOST_SMOOTH_PIXELS
    gl.deleteTexture(this.depth ?? null)
    this.depth = this.device.texture(w, h, gl.DEPTH_COMPONENT24, gl.NEAREST)
    this.output = this.device.target(w, h, true, this.depth)
    this.post.resize(w, h)
    this.light.resize(w, h, w / width)
  }

  /** Where the scene draws: with several samples per pixel if its surfaces and the device allow it. */
  private surface(scene: Scene) {
    const dense = this.output.width / this.size.width > 1.75
    if (!scene.surfaces) {
      this.smooth?.dispose()
      this.smooth = null
      return this.output
    }
    if (!this.smoothable || (!this.best && (dense || this.pace.level.scale < SMOOTH_FROM))) return this.output
    if (!this.smooth) {
      this.smooth = this.device.smooth(this.output, dense ? 2 : 4)
      this.smoothable = !!this.smooth
    }
    return this.smooth ?? this.output
  }

  private frame(dt: number): Frame {
    const { camera, device } = this
    return {
      time: this.time, dt, width: this.output.width, height: this.output.height,
      ratio: this.output.width / this.size.width, detail: this.pace.level.detail,
      rich: this.best ? 1 : richness(this.pace.level.scale),
      camera, pointer: this.pointer, tint: this.tint, natural: this.palette === 0, noise: this.noise, output: this.output, light: this.light,
      settings: this.values[this.current],
      backdrop: (glow, clean = false) => {
        device.gl.disable(device.gl.DEPTH_TEST)
        this.backdrop.use({
          uRight: camera.right, uUp: camera.up, uBack: camera.back,
          uLens: [camera.tangent * camera.aspect, camera.tangent], uTint: this.tint, uTime: this.time, uGlow: glow, uRoom: this.light.room, uClean: clean, uShift: camera.shift,
        }).texture("uNoise", 0, this.noise)
        device.fill()
      },
      fadeThen: (action) => (this.pending = action),
      label: (text, at) => {
        const m = camera.matrix
        const w = m[3] * at[0] + m[7] * at[1] + m[11] * at[2] + m[15]
        if (w <= 0) return
        this.labels.push({
          text,
          x: 0.5 + (0.5 * (m[0] * at[0] + m[4] * at[1] + m[8] * at[2] + m[12])) / w,
          y: 0.5 - (0.5 * (m[1] * at[0] + m[5] * at[1] + m[9] * at[2] + m[13])) / w,
        })
      },
      note: (text, x, y) => this.labels.push({ text, x: 0.5 + x / 2, y: 0.5 - y / 2 }),
      sounds: this.sounds,
      curve: (curve) => this.send({ type: "curve", curve }),
      report: (key, value) => {
        this.values[this.current][key] = value
        this.send({ type: "changed", scene: this.current, key, value })
      },
    }
  }

  /** Whether the next scene can open. Until then the current one stays on screen. */
  private get awaited() {
    const programs = [...this.make(this.wanted).programs, ...this.post.programs, ...this.light.programs, this.backdrop]
    return programs.filter((program) => !program.ready).length === 0
  }

  /** Compiles the scenes before and after this one, a program at a time, so that no frame has to wait for long. */
  private foresee(now: number) {
    if (!this.queue.length || this.fade < 1 || this.pointer.held || now - this.prepared < 150) return
    this.prepared = now
    const next = this.make(this.queue[0]).programs.find((program) => !program.begun || !program.ready)
    if (!next) this.queue.shift()
    else {
      next.prepare()
      this.pace.pause()
    }
  }

  private swap() {
    const next = this.make(this.wanted)
    if (this.current) this.make(this.current).release?.()
    this.current = this.wanted
    const at = SCENES.findIndex((item) => item.id === this.current)
    this.queue = [1, -1].map((by) => SCENES[(at + by + SCENES.length) % SCENES.length].id)
    this.tint.set(tintOf(this.current, this.palette))
    this.send({ type: "curve", curve: null })
    next.enter(this.frame(0))
    this.camera.reset(next.orbit)
    if (!this.playing && (next.forgets || !this.settled.has(next))) {
      this.camera.update(1, this.output.width / this.output.height, false)
      const frame = this.frame(1 / 60)
      for (let i = 0; i < Math.min(90, next.settle ?? 0); i++) {
        frame.time = this.time += 1 / 60
        next.update(frame)
      }
    }
    this.settled.add(next)
    this.pace.enter(this.current)
    this.stale = true
  }

  private tick(now: number) {
    const began = performance.now()
    const gap = this.last ? (now - this.last) / 1000 : 1 / 60
    this.last = now
    const step = Math.min(this.pace.step(gap * 1000), 1000 / 30) / 1000
    if (!this.calm && this.pace.add(gap * 1000)) this.stale = true
    if (this.stale) this.fit()
    const preparing = this.wanted !== this.current && this.current !== "" && !!this.make(this.wanted).ahead?.()
    if (preparing) this.pace.pause()
    if ((this.wanted !== this.current && !preparing && this.awaited) || this.pending) {
      this.fade = this.current ? Math.max(0, this.fade - step * 5) : 0
      if (this.fade === 0) {
        if (this.wanted !== this.current && !preparing && this.awaited) {
          this.pending = null
          this.swap()
        } else {
          this.pending?.()
          this.pending = null
        }
      }
    } else this.fade = Math.min(1, this.fade + step * 2.2)
    if (!this.current) return
    const goal = tintOf(this.current, this.palette)
    for (let i = 0; i < 16; i++) this.tint[i] += (goal[i] - this.tint[i]) * Math.min(1, step * 5)
    const dt = this.playing ? step : 0
    this.time += dt
    this.camera.inset = [this.inset.top / this.size.height, this.inset.bottom / this.size.height]
    this.camera.update(step, this.output.width / this.output.height, this.playing)
    const scene = this.scenes.get(this.current)!
    const frame = this.frame(dt)
    const { gl } = this.device
    this.kernel.spent = 0
    this.clock.begin()
    scene.update(frame)
    const spent = this.kernel.spent
    const surface = this.surface(scene)
    frame.output = surface
    gl.bindFramebuffer(gl.FRAMEBUFFER, surface.frame)
    gl.viewport(0, 0, surface.width, surface.height)
    gl.depthMask(true)
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT)
    this.labels = []
    this.light.start(this.camera, this.tint, surface, this.best ? 1 : richness(this.pace.level.scale), this.values[this.current].room ?? 0)
    scene.draw(frame)
    if (surface === this.smooth) this.smooth.settle()
    this.light.finish(this.depth)
    gl.bindFramebuffer(gl.FRAMEBUFFER, this.output.frame)
    gl.invalidateFramebuffer(gl.FRAMEBUFFER, [gl.DEPTH_ATTACHMENT])
    if (this.labels.length || this.labelled) this.send({ type: "labels", labels: this.fade > 0.6 ? this.labels : [] })
    this.labelled = this.labels.length > 0
    this.post.run(this.output, this.canvas.width, this.canvas.height, this.fade * this.fade, this.time, scene.bloom)
    this.clock.end()
    this.pace.simulate(spent, performance.now() - began)
    this.foresee(now)
    if (!this.reported) this.send({ type: "ready" })
    if (now - this.reported > 500) {
      this.reported = now
      this.send({ type: "stats", rate: this.pace.rate, simulation: this.pace.simulation, graphics: this.pace.graphics, width: this.output.width, height: this.output.height, detail: this.pace.level.detail })
    }
  }
}
