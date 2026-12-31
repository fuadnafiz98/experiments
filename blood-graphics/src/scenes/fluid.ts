import type { Device, Program, Target } from "../engine/gl"
import type { Block, Kernel } from "../engine/kernel"
import type { Frame } from "./scene"

/** Cells of the flow along each side. */
export const CELLS = 192

/** Shader functions that read the flow and carry a picture along with it. */
export const CARRY = `
uniform sampler2D uImage, uFlow;
uniform float uStep;
vec2 flow(vec2 at) {
  vec2 p = at * ${CELLS}.0 - 0.5;
  vec2 i = floor(p), f = p - i, g = 1.0 - f;
  vec2 a = g * g * g / 6.0, d = f * f * f / 6.0;
  vec2 b = (4.0 - 6.0 * f * f + 3.0 * f * f * f) / 6.0, c = 1.0 - a - b - d;
  vec2 low = (i - 0.5 + b / (a + b)) / ${CELLS}.0, high = (i + 1.5 + d / (c + d)) / ${CELLS}.0;
  vec2 s = a + b;
  return mix(
    mix(texture(uFlow, high).rg, texture(uFlow, vec2(low.x, high.y)).rg, s.x),
    mix(texture(uFlow, vec2(high.x, low.y)).rg, texture(uFlow, low).rg, s.x), s.y) / ${CELLS}.0;
}
/** Where the paint of a place was one step ago. The flow half a step back is read plainly, the flow at that place smoothly. */
vec2 origin(vec2 p) { return p - uStep * flow(p - 0.5 * uStep * textureLod(uFlow, p, 0.0).rg / ${CELLS}.0); }`

/**
 * Readings of a picture between its pixels that keep it sharp. `sharp` is for carrying paint: it never leaves the range
 * of the four pixels around the place, and where those are equal it needs no more than them. `crisp` is for showing.
 */
export const SHARP = `
vec4 sharp(sampler2D image, vec2 at) {
  vec2 size = vec2(textureSize(image, 0));
  vec2 p = at * size, m = floor(p - 0.5) + 0.5, f = p - m;
  ivec2 i = ivec2(m), most = ivec2(size) - 1;
  vec4 q = texelFetch(image, clamp(i, ivec2(0), most), 0), r = texelFetch(image, clamp(i + ivec2(1, 0), ivec2(0), most), 0);
  vec4 s = texelFetch(image, clamp(i + ivec2(0, 1), ivec2(0), most), 0), t = texelFetch(image, clamp(i + 1, ivec2(0), most), 0);
  vec4 low = min(min(q, r), min(s, t)), high = max(max(q, r), max(s, t));
  if (low == high) return q;
  vec2 a = f * (-0.5 + f * (1.0 - 0.5 * f)), b = 1.0 + f * f * (-2.5 + 1.5 * f);
  vec2 c = f * (0.5 + f * (2.0 - 1.5 * f)), d = f * f * (-0.5 + 0.5 * f), e = b + c;
  vec2 one = (m - 1.0) / size, two = (m + c / e) / size, three = (m + 2.0) / size;
  vec4 sum = (q * b.x + r * c.x) * b.y + (s * b.x + t * c.x) * c.y;
  sum += textureLod(image, vec2(two.x, one.y), 0.0) * e.x * a.y + textureLod(image, vec2(two.x, three.y), 0.0) * e.x * d.y;
  sum += textureLod(image, vec2(one.x, two.y), 0.0) * a.x * e.y + textureLod(image, vec2(three.x, two.y), 0.0) * d.x * e.y;
  sum /= e.x * e.y + e.x * (a.y + d.y) + e.y * (a.x + d.x);
  return clamp(sum, low, high);
}
vec4 crisp(sampler2D image, vec2 at) {
  vec2 size = vec2(textureSize(image, 0));
  vec2 p = at * size, m = floor(p - 0.5) + 0.5, f = p - m;
  vec2 a = f * (-0.5 + f * (1.0 - 0.5 * f)), b = 1.0 + f * f * (-2.5 + 1.5 * f);
  vec2 c = f * (0.5 + f * (2.0 - 1.5 * f)), d = f * f * (-0.5 + 0.5 * f), e = b + c;
  vec2 one = (m - 1.0) / size, two = (m + c / e) / size, three = (m + 2.0) / size;
  vec4 middle = texture(image, two);
  vec4 sum = middle * e.x * e.y;
  sum += texture(image, vec2(two.x, one.y)) * e.x * a.y + texture(image, vec2(two.x, three.y)) * e.x * d.y;
  sum += texture(image, vec2(one.x, two.y)) * a.x * e.y + texture(image, vec2(three.x, two.y)) * d.x * e.y;
  return clamp(sum / (e.x * e.y + e.x * (a.y + d.y) + e.y * (a.x + d.x)), min(middle * 0.5, middle * 1.5), max(middle * 0.5, middle * 1.5) + 0.02);
}`

/** The distance to a stroke of the pointer. */
export const STROKE = `
float stroke(vec2 p, vec4 line) {
  vec2 along = line.zw - line.xy;
  float t = clamp(dot(p - line.xy, along) / max(dot(along, along), 0.000001), 0.0, 1.0);
  return distance(p, line.xy + along * t);
}`

export const FLAT = { yaw: 0, pitch: 0, distance: 4, nearest: 2, farthest: 6, low: -0.1, high: 0.1, drift: 0, fov: 0.7 }

/** Width of the strip beside the screen that is still carried, as a share of the square. */
const MARGIN = 0.07

export type Motion = { swirl: number; fade: number; warm?: { fade: number; grade: number; lift: number }; burst?: [number, number, number] }

/** A flow on a square, with a finer picture that it carries. All fluid scenes share one, because only one is open at a time. */
export class Fluid {
  private static shared: Fluid | null = null
  private planes: Block[]
  private packed: Block
  private flow: WebGLTexture
  private pictures: Target[] = []
  private last: number[] | null = null
  private seen: number[] | null = null
  private whole = 0
  private level: Block | null = null
  heat: Block

  static open(device: Device, kernel: Kernel, fine: boolean) {
    const fluid = (Fluid.shared ??= new Fluid(device, kernel))
    fluid.size(fine ? 1280 : 768)
    fluid.clear()
    return fluid
  }

  private constructor(private device: Device, private kernel: Kernel) {
    const { gl } = device
    this.planes = Array.from({ length: 5 }, () => kernel.reserve(CELLS * CELLS))
    this.heat = kernel.reserve(CELLS * CELLS)
    this.packed = kernel.reserve(CELLS * CELLS)
    this.flow = device.texture(CELLS, CELLS, gl.RG16F, gl.LINEAR)
  }

  private size(size: number) {
    if (this.pictures[0]?.width === size) return
    this.pictures.forEach((picture) => picture.dispose())
    this.pictures = [0, 1].map(() => this.device.target(size, size, true))
  }

  /** Stops the flow and wipes the picture. */
  clear() {
    const { gl } = this.device
    for (const plane of [...this.planes, this.heat]) this.kernel.floats(plane).fill(0)
    gl.clearColor(0, 0, 0, 0)
    for (const picture of this.pictures) {
      gl.bindFramebuffer(gl.FRAMEBUFFER, picture.frame)
      gl.clear(gl.COLOR_BUFFER_BIT)
    }
    this.last = this.seen = null
    this.whole = 0
  }

  /** The part of the square on screen: width, height and centre. */
  window({ camera: { aspect, shift } }: Frame) {
    const wide = aspect > 1 ? 0.94 : 0.94 * aspect
    const high = aspect > 1 ? 0.94 / aspect : 0.94
    return [wide, high, 0.5 + shift[0] * wide * 0.5, 0.5 + shift[1] * high * 0.5]
  }

  /** The place in the square under a place of the screen, given from -1 to 1. */
  at(frame: Frame, x = frame.pointer.x, y = frame.pointer.y) {
    const [wide, high, u, v] = this.window(frame)
    return [x * 0.5 * wide + u, y * 0.5 * high + v]
  }

  /** The picture that the flow carries. */
  get image() {
    return this.pictures[0].texture
  }

  push(x: number, y: number, along: number, up: number, radius: number) {
    this.kernel.call("ink_stir", this.planes[0], this.planes[1], x * CELLS, y * CELLS, along, up, radius)
  }

  spin(x: number, y: number, radius: number, speed: number) {
    this.kernel.call("ink_spin", this.planes[0], this.planes[1], x * CELLS, y * CELLS, radius, speed)
  }

  blow(rows: Block, share: number, left = 1, right = CELLS - 1) {
    this.kernel.call("ink_blow", this.planes[0], rows, share, left, right)
  }

  block(solid: Block) {
    for (const plane of this.planes.slice(0, 2)) this.kernel.call("ink_block", plane, solid)
  }

  /** Slows only the motion up and down by a share. */
  flatten(share: number) {
    this.level ??= this.kernel.reserve(CELLS * CELLS)
    this.kernel.floats(this.level).fill(share)
    this.kernel.call("ink_block", this.planes[1], this.level)
  }

  pour(x: number, y: number, radius: number, amount: number) {
    this.kernel.call("ink_pour", this.heat, x * CELLS, y * CELLS, radius, amount)
  }

  /** Stirs with the pointer. Returns its stroke and how fast it is, up to 1. */
  drag(frame: Frame, most = 420, to = this.at(frame)) {
    if (!frame.pointer.active) {
      this.last = null
      return { line: [9, 9, 9, 9], strong: 0 }
    }
    const from = this.last ?? to
    this.last = to
    const speed = [0, 1].map((k) => Math.max(-most, Math.min(most, ((to[k] - from[k]) * CELLS) / frame.dt)))
    const size = Math.hypot(...speed)
    if (size > 2) this.push(to[0], to[1], speed[0], speed[1], 8)
    return { line: [...from, ...to], strong: Math.min(1, size / 60) }
  }

  step(dt: number, { swirl, fade, warm, burst }: Motion) {
    const { kernel, planes: [u, v, a, b, p] } = this
    const { gl } = this.device
    if (warm) kernel.call("ink_warm", this.heat, a, u, v, dt, Math.exp(-dt * warm.fade), warm.grade, warm.lift)
    kernel.call("ink_step", u, v, a, b, p, dt, swirl * 0.42, Math.exp(-dt * fade), (burst?.[0] ?? 0) * CELLS, (burst?.[1] ?? 0) * CELLS, burst?.[2] ?? 0)
    kernel.call("ink_image", u, v, this.packed)
    this.device.upload(this.flow, CELLS, CELLS, gl.RG, gl.HALF_FLOAT, kernel.halves(this.packed))
  }

  /**
   * Carries only what is on screen and a margin around it from now on. After a start or a change of the window, a few
   * pictures are drawn whole, so that both of them know the places that the window can show. Returns whether the window
   * now shows much that stood still, as when a phone is turned. Only for pictures that soon forget what was there.
   */
  focus(frame: Frame) {
    const view = this.window(frame)
    const seen = this.seen ?? view
    const shown = [0, 1].some((k) => Math.abs(view[k + 2] - seen[k + 2]) + (view[k] - seen[k]) / 2 > MARGIN + 0.05)
    if (!this.seen || view.some((value, i) => Math.abs(value - this.seen![i]) > 0.01)) this.whole = 4
    this.seen = view
    return shown
  }

  /** Draws the next picture from the present one. */
  paint(program: Program, values: Parameters<Program["use"]>[0], textures: Record<string, WebGLTexture> = {}) {
    const { gl } = this.device
    const [old, next] = this.pictures
    gl.disable(gl.BLEND)
    gl.disable(gl.DEPTH_TEST)
    gl.bindFramebuffer(gl.FRAMEBUFFER, next.frame)
    gl.viewport(0, 0, next.width, next.height)
    const part = this.seen && this.whole === 0
    if (part) {
      const [wide, high, x, y] = this.seen!
      const side = (middle: number, size: number, way: number) => Math.min(next.width, Math.max(0, Math.round((middle + way * (size / 2 + MARGIN)) * next.width)))
      const [left, low] = [side(x, wide, -1), side(y, high, -1)]
      gl.enable(gl.SCISSOR_TEST)
      gl.scissor(left, low, side(x, wide, 1) - left, side(y, high, 1) - low)
    } else {
      this.whole = Math.max(0, this.whole - 1)
      gl.invalidateFramebuffer(gl.FRAMEBUFFER, [gl.COLOR_ATTACHMENT0])
    }
    program.use(values).texture("uImage", 0, old.texture).texture("uFlow", 1, this.flow)
    Object.entries(textures).forEach(([name, texture], i) => program.texture(name, 2 + i, texture))
    this.device.fill()
    if (part) gl.disable(gl.SCISSOR_TEST)
    this.pictures = [next, old]
  }

  show(frame: Frame, program: Program, values: Parameters<Program["use"]>[0], textures: Record<string, WebGLTexture> = {}) {
    const { gl } = this.device
    gl.bindFramebuffer(gl.FRAMEBUFFER, frame.output.frame)
    gl.viewport(0, 0, frame.width, frame.height)
    gl.disable(gl.DEPTH_TEST)
    program.use({ uTint: frame.tint, uFrame: this.window(frame), ...values }).texture("uImage", 0, this.pictures[0].texture).texture("uFlow", 1, this.flow)
    Object.entries(textures).forEach(([name, texture], i) => program.texture(name, 2 + i, texture))
    this.device.fill()
  }
}
