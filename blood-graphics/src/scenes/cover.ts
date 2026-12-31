import type { Device, Program } from "../engine/gl"
import { HEAD, PALETTE } from "../engine/glsl"
import { LIGHT } from "../engine/light"
import type { Vec3 } from "../engine/math"
import { TOOL_FRAGMENT, TOOL_SHADOW } from "./lab"
import { turned, YELLOW, BRIGHT, type Model } from "./parts"
import type { Tetra } from "./tetra"

/** Colours from low to high: the ones of most stress programs, and viridis for movements. */
export const RAINBOW = [[0.13, 0.2, 0.5], [0.12, 0.42, 0.9], [0.12, 0.72, 0.86], [0.42, 0.85, 0.5], [0.95, 0.86, 0.28], [0.98, 0.5, 0.14], [0.85, 0.12, 0.13]]
export const VIRIDIS = [[0.267, 0.005, 0.329], [0.27, 0.22, 0.49], [0.19, 0.41, 0.56], [0.13, 0.57, 0.55], [0.21, 0.72, 0.47], [0.56, 0.84, 0.27], [0.99, 0.91, 0.15]]
export const css = (stops: number[][]) => stops.map((stop) => `rgb(${stop.map((value) => Math.round(value * 255)).join(" ")})`)
const flat = (stops: number[][]) => new Float32Array(stops.flatMap((stop) => [...stop, 1]))
export const STOPS = { rainbow: flat(RAINBOW), viridis: flat(VIRIDIS) }

/** Paints a level from 0 to 1 with thin lines where it passes a step. */
export const PAINT = `
uniform vec4 uStops[7];
vec3 paint(float level) {
  level = clamp(level, 0.0, 1.0);
  float q = level * 6.0;
  int i = min(int(q), 5);
  vec3 c = mix(uStops[i].rgb, uStops[i + 1].rgb, q - float(i));
  c *= c;
  float band = level * 12.0;
  float thin = max(fwidth(band), 0.0001);
  float line = smoothstep(thin * 1.4, thin * 0.4, abs(fract(band + 0.5) - 0.5)) * smoothstep(0.6, 0.2, thin) * step(0.4, band) * step(band, 11.6);
  return c * (1.0 - 0.4 * line);
}`

const WIDE = 128
const VERTEX = `${HEAD}
layout(location = 0) in vec3 aCorner;
uniform sampler2D uRest, uMoves, uFacing;
uniform mat4 uMatrix;
uniform vec3 uShift;
uniform float uGrow, uUnit;
out vec3 vNormal, vWorld, vEdge;
out vec2 vValue;
ivec2 at(float i) { int n = int(i + 0.5); return ivec2(n % ${WIDE}, n / ${WIDE}); }
void main() {
  ivec2 node = at(aCorner.x);
  vec4 m = texelFetch(uMoves, node, 0);
  int k = int(aCorner.z + 0.5);
  vEdge = k < 3 ? vec3(k == 0, k == 1, k == 2) : 0.5 * vec3(k != 4, k != 5, k != 3);
  vWorld = (texelFetch(uRest, node, 0).xyz + m.xyz * uGrow) * uUnit + uShift;
  vNormal = texelFetch(uFacing, at(aCorner.y), 0).xyz;
  vValue = vec2(m.w, length(m.xyz));
  gl_Position = uMatrix * vec4(vWorld, 1.0);
}`

const FRAGMENT = `${HEAD}${PALETTE}${LIGHT}${PAINT}
in vec3 vNormal, vWorld, vEdge;
in vec2 vValue;
out vec4 color;
uniform vec3 uEye;
uniform float uShow, uMost, uMesh, uGhost;
void main() {
  vec3 n = normalize(vNormal);
  vec3 v = normalize(uEye - vWorld);
  float near = min(vEdge.x, min(vEdge.y, vEdge.z));
  vec3 wide = fwidth(vEdge);
  vec3 gap = smoothstep(wide * 1.25, wide * 0.25, vEdge);
  float line = max(gap.x, max(gap.y, gap.z)) * smoothstep(0.5, 0.2, max(wide.x, max(wide.y, wide.z)));
  if (uGhost > 0.5) {
    float rim = pow(1.0 - abs(dot(n, v)), 2.0);
    vec3 c = vec3(0.05, 0.2, 0.75) * (0.05 + 0.3 * rim) + vec3(0.12, 0.42, 1.0) * line * 0.5;
    color = vec4(c, 0.05 + 0.1 * rim + 0.22 * line);
    return;
  }
  vec3 p = paint((uShow < 0.5 ? vValue.x : vValue.y) / uMost);
  p = mix(p, vec3(0.004), 0.55 * line * uMesh);
  vec3 c = surface(p * 0.8, 0.4, vWorld, n, v) + p * 0.32;
  color = vec4(c, 1.0);
}`

/** The outside of a solved part on the graphics device. */
export class Cover {
  programs: Program[]
  private look: Program
  private shadow: Program
  private stream: ReturnType<Device["stream"]>
  private count = 0
  private textures: Record<string, { texture: WebGLTexture; high: number; room: Float32Array }> = {}
  private device: Device

  constructor(device: Device) {
    this.device = device
    this.look = device.program(VERTEX, FRAGMENT)
    this.shadow = device.program(VERTEX, TOOL_SHADOW)
    this.programs = [this.look, this.shadow]
    this.stream = device.stream([3])
  }

  private send(name: string, values: Float32Array) {
    const { gl } = this.device
    const high = Math.ceil(values.length / 4 / WIDE)
    let place = this.textures[name]
    if (!place || place.high < high) {
      if (place) gl.deleteTexture(place.texture)
      this.textures[name] = place = { texture: this.device.texture(WIDE, high, gl.RGBA32F, gl.NEAREST), high, room: new Float32Array(WIDE * high * 4) }
    }
    place.room.set(values)
    this.device.upload(place.texture, WIDE, place.high, gl.RGBA, gl.FLOAT, place.room)
  }

  /** Sends a part that was just solved. */
  begin(tetra: Tetra) {
    const { nodes, corners } = tetra.skin
    this.stream.write(corners, true)
    this.count = corners.length / 3
    const rest = new Float32Array(nodes.length * 4)
    nodes.forEach((node, i) => rest.set(tetra.mesh.places.subarray(node * 3, node * 3 + 3), i * 4))
    this.send("rest", rest)
  }

  /** Sends the shape of the moment. */
  update(tetra: Tetra, grow: number) {
    tetra.face(grow)
    this.send("moves", tetra.moved)
    this.send("facing", tetra.normals)
  }

  draw(values: Parameters<Program["use"]>[0], light?: (program: Program) => Program) {
    const { gl } = this.device
    const program = (light ? this.look : this.shadow).use(values)
    light?.(program)
    program.texture("uRest", 0, this.textures.rest.texture).texture("uMoves", 1, this.textures.moves.texture).texture("uFacing", 2, this.textures.facing.texture)
    this.stream.bind()
    gl.drawArrays(gl.TRIANGLES, 0, this.count)
    this.device.bare()
  }
}

/** Draws straight lines of an even width that face the camera. One that is too thin for the pixels gets fainter instead of falling apart into dots. */
const WIRE_VERTEX = `${HEAD}
layout(location = 0) in vec3 aFrom;
layout(location = 1) in vec3 aTo;
uniform mat4 uMatrix;
uniform vec2 uSize;
uniform vec3 uShift;
uniform float uWidth, uUnit;
out float vSide;
flat out float vFaint;
void main() {
  float wide = max(uWidth, 1.5);
  vFaint = uWidth / wide;
  vec4 a = uMatrix * vec4(aFrom * uUnit + uShift, 1.0), b = uMatrix * vec4(aTo * uUnit + uShift, 1.0);
  vec2 way = normalize((b.xy / b.w - a.xy / a.w) * uSize + 0.00001);
  int k = gl_VertexID;
  vec4 p = k == 0 || k == 1 || k == 3 ? a : b;
  vSide = k == 0 || k == 2 || k == 4 ? 1.0 : -1.0;
  p.xy += vec2(-way.y, way.x) * vSide * wide / uSize * p.w;
  p.z -= 0.0004 * p.w;
  gl_Position = p;
}`
const WIRE_FRAGMENT = `${HEAD}
in float vSide;
flat in float vFaint;
out vec4 color;
uniform vec4 uPaint;
void main() { color = vec4(uPaint.rgb, 1.0) * uPaint.a * vFaint * smoothstep(1.0, 0.5, abs(vSide)); }`

export class Wire {
  program: Program
  private stream: ReturnType<Device["stream"]>
  private count = 0
  private device: Device

  constructor(device: Device) {
    this.device = device
    this.program = device.program(WIRE_VERTEX, WIRE_FRAGMENT)
    this.stream = device.stream([3, 3], 1)
  }

  set(ends: Float32Array) {
    this.stream.write(ends, true)
    this.count = ends.length / 6
  }

  draw(values: { uMatrix: Float32Array; uSize: number[]; uShift: number[]; uUnit: number; uWidth: number; uPaint: number[] }) {
    const { gl } = this.device
    gl.enable(gl.BLEND)
    gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA)
    gl.depthMask(false)
    this.program.use(values)
    this.stream.bind()
    gl.drawArraysInstanced(gl.TRIANGLES, 0, 6, this.count)
    this.device.bare()
    gl.depthMask(true)
    gl.disable(gl.BLEND)
  }
}

/** Places a model with its y axis along any direction. */
export const FREE_VERTEX = `${HEAD}
layout(location = 0) in vec3 aPlace;
layout(location = 1) in vec3 aNormal;
layout(location = 2) in vec3 aLook;
uniform mat4 uMatrix;
uniform vec3 uPlace, uAlong;
uniform float uSize;
out vec3 vNormal, vWorld, vModel;
flat out vec3 vAxis;
out vec2 vSpot;
flat out float vFinish;
void main() {
  vec3 y = uAlong, x = normalize(cross(y, abs(y.z) < 0.8 ? vec3(0.0, 0.0, 1.0) : vec3(1.0, 0.0, 0.0))), z = cross(x, y);
  mat3 turn = mat3(x, y, z);
  vNormal = turn * aNormal;
  vModel = aNormal;
  vAxis = y;
  vWorld = turn * aPlace * uSize + uPlace;
  vSpot = aLook.yz;
  vFinish = aLook.x;
  gl_Position = uMatrix * vec4(vWorld, 1.0);
}`

/** Its tip is at the origin and it points along +y. */
export const arrow = (): Model => [
  ...turned([[0, 0], [1.9, -4.4, 0.15], [0.75, -4.4]], YELLOW, 40),
  ...turned([[0.75, -4.2], [0.75, -15, 0.1], [0, -15]], YELLOW, 40),
]

/** A pin along y through a hole with a radius of 1, half as long as it is wide. */
export const pin = (finish = BRIGHT) => (): Model => turned([[0, 1.25], [0.93, 1.25, 0.1], [0.93, -1.25, 0.1], [0, -1.25]], finish, 56)

export const free = (device: Device) => [device.program(FREE_VERTEX, TOOL_FRAGMENT), device.program(FREE_VERTEX, TOOL_SHADOW)]

export const towards = (x: number, y: number, z: number): Vec3 => {
  const size = Math.hypot(x, y, z) || 1
  return [x / size, y / size, z / size]
}
