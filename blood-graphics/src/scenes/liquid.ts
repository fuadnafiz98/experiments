import type { Device, Program } from "../engine/gl"
import { HEAD, PALETTE } from "../engine/glsl"
import type { Block, Kernel } from "../engine/kernel"
import type { Frame, Scene } from "./scene"

const MOST = 24
const VERTICES = 40000
const INDICES = 240000
const GRID = 72

const FIELD = `
uniform vec4 uDrops[${MOST}];
uniform float uCount;
vec4 field(vec3 p) {
  vec4 sum = vec4(0.0);
  int count = int(uCount);
  for (int i = 0; i < count; i++) {
    vec3 d = p - uDrops[i].xyz;
    float reach = uDrops[i].w * 1.643;
    float inverse = 1.0 / (reach * reach);
    float t = 1.0 - dot(d, d) * inverse;
    if (t > 0.0) sum += vec4(-6.0 * t * t * inverse * d, t * t * t);
  }
  return sum;
}`

const VERTEX = `${HEAD}${FIELD}
layout(location = 0) in vec3 aPlace;
uniform mat4 uMatrix;
out vec3 vPlace;
void main() {
  vec3 p = aPlace;
  for (int i = 0; i < 2; i++) {
    vec4 f = field(p);
    float g = dot(f.xyz, f.xyz);
    if (g > 0.01) p -= clamp((f.w - 0.25) / g, -0.03, 0.03) * f.xyz;
  }
  vPlace = p;
  gl_Position = uMatrix * vec4(p, 1.0);
  gl_PointSize = 2.0;
}`

const FRAGMENT = `${HEAD}${PALETTE}${FIELD}
in vec3 vPlace;
out vec4 color;
uniform sampler2D uNoise;
uniform vec3 uEye;
uniform float uTime, uFilm;
vec3 room(vec3 d) {
  float a = atan(d.z, d.x);
  float haze = textureLod(uNoise, vec2(a / 6.2831853, d.y * 0.4 + uTime * 0.01), 0.0).r;
  vec3 c = tint(0.05 + d.y * 0.4 + haze * 0.5) * (0.12 + 0.5 * haze * haze);
  float strip = smoothstep(0.88, 0.97, sin(a * 3.0 + d.y * 1.5 + uTime * 0.15)) * smoothstep(0.95, 0.35, abs(d.y));
  c += tint(0.3 + a * 0.16) * strip * 3.2;
  c += vec3(4.0, 3.8, 3.6) * smoothstep(0.8, 0.93, d.y);
  c += tint(0.85) * 2.0 * smoothstep(-0.55, -0.95, d.y);
  return c;
}
void main() {
  vec4 f = field(vPlace);
  vec3 n = -normalize(f.xyz);
  vec3 v = normalize(uEye - vPlace);
  if (dot(n, v) < 0.0) n = normalize(n - v * dot(n, v) * 1.01);
  float facing = clamp(dot(n, v), 0.0, 1.0);
  vec3 r = reflect(-v, n);
  float swirl = textureLod(uNoise, n.xy * 0.25 + vPlace.zx * 0.2 + uTime * 0.012, 0.0).g;
  vec3 film = tint(facing * 1.35 + swirl * 0.9 + vPlace.y * 0.25);
  vec3 body = mix(vec3(0.95, 0.96, 1.0), film * 1.5, uFilm);
  float rim = pow(1.0 - facing, 4.0);
  float shade = 0.45 + 0.55 * smoothstep(0.0, 1.0, 1.6 - f.w);
  vec3 c = room(r) * mix(body, vec3(1.2), rim) * shade;
  c += film * (0.05 + 0.35 * rim) * uFilm;
  color = vec4(min(c, vec3(6.0)), 1.0);
}`

const POINT_FRAGMENT = `${HEAD}${PALETTE}
in vec3 vPlace;
out vec4 color;
void main() { color = vec4(tint(vPlace.y * 0.5 + 0.6) * 1.8, 1.0); }`

export class Liquid implements Scene {
  orbit = { yaw: 0.3, pitch: 0.2, distance: 4.9, nearest: 2.4, farthest: 8, low: -1.3, high: 1.3, drift: 0.08, fov: 0.72 }
  bloom = 0.22
  programs: Program[]
  private surface: Program
  private points: Program
  private drops!: Block
  private field!: Block
  private cells!: Block
  private vertices!: Block
  private indices!: Block
  private counts!: Block
  private vertexBuffer!: WebGLBuffer
  private indexBuffer!: WebGLBuffer
  private array!: WebGLVertexArrayObject
  private uniform = new Float32Array(MOST * 4)
  private frame?: { width: number; height: number; buffer: WebGLFramebuffer; stores: WebGLRenderbuffer[] }
  private pull = 0

  constructor(private device: Device, private kernel: Kernel) {
    this.surface = device.program(VERTEX, FRAGMENT)
    this.points = device.program(VERTEX, POINT_FRAGMENT)
    this.programs = [this.surface, this.points]
  }

  enter() {
    if (this.drops) return
    const { kernel, device } = this
    const { gl } = device
    this.drops = kernel.reserve(MOST * 8)
    this.field = kernel.reserve(GRID ** 3)
    this.cells = kernel.reserve(GRID ** 3)
    this.vertices = kernel.reserve(VERTICES * 3)
    this.indices = kernel.reserve(INDICES)
    this.counts = kernel.reserve(2)
    const drops = kernel.floats(this.drops)
    for (let i = 0; i < MOST; i++) {
      const y = 1 - (2 * (i + 0.5)) / MOST
      const ring = Math.sqrt(1 - y * y)
      const size = 0.17 + 0.17 * ((i * 0.618) % 1)
      drops.set([Math.cos(i * 2.4) * ring * 0.9, y * 0.9, Math.sin(i * 2.4) * ring * 0.9, size, 0, 0, 0, (i * 0.37) % 1], i * 8)
    }
    this.array = gl.createVertexArray()
    gl.bindVertexArray(this.array)
    this.vertexBuffer = gl.createBuffer()
    gl.bindBuffer(gl.ARRAY_BUFFER, this.vertexBuffer)
    gl.bufferData(gl.ARRAY_BUFFER, VERTICES * 12, gl.DYNAMIC_DRAW)
    gl.enableVertexAttribArray(0)
    gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 0, 0)
    this.indexBuffer = gl.createBuffer()
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, this.indexBuffer)
    gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, INDICES * 4, gl.DYNAMIC_DRAW)
    gl.bindVertexArray(null)
  }

  click(frame: Frame) {
    const { camera, pointer } = frame
    const ray = camera.ray(pointer.x, pointer.y)
    const drops = this.kernel.floats(this.drops)
    for (let i = 0; i < MOST; i++) {
      const at = i * 8
      const from = [0, 1, 2].map((k) => drops[at + k] - camera.eye[k])
      const along = from[0] * ray[0] + from[1] * ray[1] + from[2] * ray[2]
      const away = from.map((value, k) => value - along * ray[k])
      const near = Math.hypot(...away)
      const force = 5 * Math.exp(-near * near * 1.4)
      for (let k = 0; k < 3; k++) drops[at + 4 + k] += (away[k] / (near + 0.1) + ray[k] * 0.5) * force
    }
  }

  update(frame: Frame) {
    const { kernel, device } = this
    const { gl } = device
    const { camera, pointer, settings, dt } = frame
    const drops = { at: this.drops.at, count: settings.drops * 8 }
    const ray = camera.ray(pointer.x, pointer.y)
    const reach = -(camera.eye[0] * camera.back[0] + camera.eye[1] * camera.back[1] + camera.eye[2] * camera.back[2])
      / (ray[0] * camera.back[0] + ray[1] * camera.back[1] + ray[2] * camera.back[2])
    this.pull += ((pointer.active ? 3.4 : 0) - this.pull) * Math.min(1, dt * 3)
    if (dt > 0)
      kernel.call(
        "liquid_step", drops, dt, frame.time,
        camera.eye[0] + ray[0] * reach, camera.eye[1] + ray[1] * reach, camera.eye[2] + ray[2] * reach, this.pull,
      )
    kernel.call("liquid_mesh", drops, this.field, this.cells, this.vertices, this.indices, this.counts)
    const [vertices, indices] = kernel.words(this.counts)
    gl.bindVertexArray(this.array)
    gl.bindBuffer(gl.ARRAY_BUFFER, this.vertexBuffer)
    gl.bufferSubData(gl.ARRAY_BUFFER, 0, kernel.floats(this.vertices, vertices * 3))
    gl.bufferSubData(gl.ELEMENT_ARRAY_BUFFER, 0, kernel.words(this.indices, indices))
    gl.bindVertexArray(null)
    const state = kernel.floats(this.drops)
    for (let i = 0; i < MOST; i++) this.uniform.set(state.subarray(i * 8, i * 8 + 4), i * 4)
  }

  private smooth(width: number, height: number) {
    if (this.frame?.width === width && this.frame.height === height) return this.frame
    const { gl } = this.device
    if (this.frame) {
      gl.deleteFramebuffer(this.frame.buffer)
      this.frame.stores.forEach((store) => gl.deleteRenderbuffer(store))
    }
    const samples = Math.min(4, gl.getParameter(gl.MAX_SAMPLES) as number)
    const buffer = gl.createFramebuffer()
    gl.bindFramebuffer(gl.FRAMEBUFFER, buffer)
    const stores = [
      [gl.COLOR_ATTACHMENT0, this.device.hdr ? gl.RGBA16F : gl.RGBA8],
      [gl.DEPTH_ATTACHMENT, gl.DEPTH_COMPONENT24],
    ].map(([attachment, format]) => {
      const store = gl.createRenderbuffer()
      gl.bindRenderbuffer(gl.RENDERBUFFER, store)
      gl.renderbufferStorageMultisample(gl.RENDERBUFFER, samples, format, width, height)
      gl.framebufferRenderbuffer(gl.FRAMEBUFFER, attachment, gl.RENDERBUFFER, store)
      return store
    })
    return (this.frame = { width, height, buffer, stores })
  }

  draw(frame: Frame) {
    const { gl } = this.device
    const { camera, settings, output } = frame
    const target = this.smooth(output.width, output.height)
    gl.bindFramebuffer(gl.FRAMEBUFFER, target.buffer)
    gl.clear(gl.DEPTH_BUFFER_BIT)
    frame.backdrop(1.3)
    gl.enable(gl.DEPTH_TEST)
    gl.enable(gl.CULL_FACE)
    const shared = {
      uMatrix: camera.matrix, uEye: camera.eye, uTint: frame.tint, uTime: frame.time,
      uDrops: this.uniform, uCount: settings.drops, uFilm: settings.film / 100,
    }
    this.surface.use(shared).texture("uNoise", 0, frame.noise)
    const [vertices, indices] = this.kernel.words(this.counts)
    gl.bindVertexArray(this.array)
    gl.drawElements(gl.TRIANGLES, indices, gl.UNSIGNED_INT, 0)
    if (settings.points) {
      gl.depthFunc(gl.LEQUAL)
      this.points.use(shared)
      gl.drawArrays(gl.POINTS, 0, vertices)
      gl.depthFunc(gl.LESS)
    }
    gl.disable(gl.CULL_FACE)
    gl.bindFramebuffer(gl.READ_FRAMEBUFFER, target.buffer)
    gl.bindFramebuffer(gl.DRAW_FRAMEBUFFER, output.frame)
    gl.blitFramebuffer(0, 0, output.width, output.height, 0, 0, output.width, output.height, gl.COLOR_BUFFER_BIT, gl.NEAREST)
    gl.invalidateFramebuffer(gl.READ_FRAMEBUFFER, [gl.COLOR_ATTACHMENT0, gl.DEPTH_ATTACHMENT])
  }
}
