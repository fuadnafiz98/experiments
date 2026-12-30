import type { Device, Program } from "../engine/gl"
import { HEAD } from "../engine/glsl"
import { STATIONS, type Body } from "./body"

/** Parts of the surface. */
const [SIDE, CRACK, END] = [0, 1, 2]

const NOISE = `
float roll(vec2 p) {
  vec3 q = fract(vec3(p.xyx) * 0.1031);
  q += dot(q, q.yzx + 33.33);
  return fract((q.x + q.y) * q.z);
}
float wave(vec2 p) {
  vec2 i = floor(p), f = fract(p);
  f = f * f * (3.0 - 2.0 * f);
  return mix(mix(roll(i), roll(i + vec2(1, 0)), f.x), mix(roll(i + vec2(0, 1)), roll(i + vec2(1, 1)), f.x), f.y) * 2.0 - 1.0;
}
uniform float uStyle, uOpen, uBar;
uniform vec4 uForm;
/** Radius of a round specimen along its axis, with the shoulders of a test piece. */
float radius(float s) {
  if (uForm.w < 0.5) return uForm.x;
  float high = abs(s);
  float blend = clamp((high - 12.0) / 4.0, 0.0, 1.0);
  return 3.25 + 0.012 * high + 1.9 * blend * blend * (3.0 - 2.0 * blend);
}
/** Lower face of a bar, which has a notch in the impact test. */
float lower(float s) {
  float a = abs(s);
  if (uForm.w < 0.5 || a > 1.48) return -uForm.x;
  if (a < 0.4) return -1.2 + 0.12 * (1.0 - a * a / 0.16);
  return -1.2 - (a - 0.4) / 0.45;
}
/** How late the crack reaches a place, from 0 to 1. */
float order(vec2 q) {
  float round = min(1.0, length(q) / 3.3);
  if (uBar > 0.5) return clamp((q.x + uForm.x) / (2.0 * uForm.x), 0.0, 1.0);
  if (uStyle > 1.5 && uStyle < 2.5) return 1.0 - round;
  if (uStyle > 2.5 && uStyle < 3.5) return clamp(q.x / 6.6 + 0.5, 0.0, 1.0);
  return round;
}
/** Height of the crack along the axis. */
float ridge(vec2 q) {
  float r = length(q) / 3.3;
  float rough = wave(q * 1.3) * 0.5 + wave(q * 2.9 + 7.0) * 0.28 + wave(q * 6.1 + 3.0) * 0.15;
  if (uStyle > 4.5) {
    float from = uBar > 0.5 ? (q.x + uForm.x) / (2.0 * uForm.x) : q.x / 6.6 + 0.5;
    float ribs = sin(from * from * 26.0 + wave(q * 0.8) * 1.5) * 0.05 * smoothstep(0.35, 0.8, from);
    return (wave(q * 0.35 + 2.0) * 0.9 + 0.8 * from * from) * smoothstep(0.1, 0.9, from) + ribs;
  }
  if (uBar > 0.5) {
    float up = smoothstep(-1.4, 0.6, q.x);
    float side = q.y / uForm.y;
    float lip = smoothstep(0.62, 1.0, abs(side) + wave(vec2(q.x * 1.1, sign(side) * 5.0)) * 0.08);
    return up * (wave(vec2(q.x * 0.5, 4.0)) * 0.55 + rough * 0.42) + sign(side) * lip * 1.05 * up;
  }
  if (uStyle < 0.5) {
    float around = atan(q.y, q.x);
    vec2 ring = vec2(cos(around), sin(around));
    float lip = smoothstep(0.52, 1.0, r + wave(ring * 2.2) * 0.07);
    return rough * 0.24 * (1.0 - lip * 0.5) + lip * 0.95 * (0.7 + 0.3 * wave(ring * 1.4 + 9.0)) - 0.3;
  }
  if (uStyle < 1.5) return q.x * 0.7 + rough * 0.24 + wave(vec2(q.y * 0.7, 1.0)) * 0.2;
  if (uStyle < 2.5) return rough * 0.09 + 0.12 * (1.0 - r) * wave(q * 0.9 + 5.0);
  float late = smoothstep(0.1, 0.45, q.x / 3.3 + wave(q * 0.9) * 0.12);
  return rough * mix(0.03, 0.3, late) + late * 0.5 * (r * r);
}`

const SHAPE = `
uniform highp sampler2D uStations;
uniform mat4 uFirst, uSecond;
uniform float uCut, uCracked, uDrum;
uniform vec4 uTools[4], uDents[5];
uniform vec4 uPress;
struct Section { vec4 c, u, v, w, dc, du, dv; };
/** Blends three stations, so that the surface has no kinks. */
Section section(float s) {
  float x = clamp((s / uForm.z + 1.0) * 0.5, 0.0, 1.0) * ${STATIONS - 1}.0;
  float i = floor(x + 0.5), f = x - i;
  vec3 w = vec3(0.5 * (0.5 - f) * (0.5 - f), 0.75 - f * f, 0.5 * (0.5 + f) * (0.5 + f));
  vec3 d = vec3(f - 0.5, -2.0 * f, f + 0.5) * ${STATIONS - 1}.0 / (2.0 * uForm.z);
  Section o = Section(vec4(0), vec4(0), vec4(0), vec4(0), vec4(0), vec4(0), vec4(0));
  for (int n = 0; n < 3; n++) {
    int k = clamp(int(i) + n - 1, 0, ${STATIONS - 1});
    vec4 c = texelFetch(uStations, ivec2(k, 0), 0), u = texelFetch(uStations, ivec2(k, 1), 0), v = texelFetch(uStations, ivec2(k, 2), 0);
    o.c += c * w[n]; o.u += u * w[n]; o.v += v * w[n]; o.w += texelFetch(uStations, ivec2(k, 3), 0) * w[n];
    o.dc += c * d[n]; o.du += u * d[n]; o.dv += v * d[n];
  }
  return o;
}
/** Presses the metal out of a round tool that runs along z. */
vec3 pressed(vec3 p, vec4 tool) {
  vec2 away = p.xy - tool.xy;
  float far = length(away);
  if (tool.z <= 0.0 || far >= tool.z) return p;
  p.xy = tool.xy + away / max(far, 0.01) * tool.z;
  return p;
}
/** Lets a round nose sink into a bar from above. The metal below it is squeezed together and swells to the sides. */
vec3 stamped(vec3 p, vec3 q, vec3 up, vec4 tool, float cling) {
  float place = clamp((q.x + uForm.x) / (2.0 * uForm.x), 0.0, 1.0);
  vec3 top = p + up * (uForm.x - q.x);
  float aside = min(abs(top.x - tool.x) / tool.z, 1.0);
  float deep = top.y - tool.y + tool.z * sqrt(1.0 - aside * aside);
  float sunk = max(0.0, deep);
  if (cling > 0.0) p.y -= min(0.0, deep) * cling * place * smoothstep(-2.4, -1.2, deep) * exp(-aside * aside * 5.0);
  sunk = min(sunk, uForm.x) * (1.0 - smoothstep(0.85, 1.0, aside));
  p.y -= sunk * place * place;
  p.z *= 1.0 + 0.08 * sunk * place * place * (1.5 - place);
  return p;
}
/** Where a place of the untouched specimen is now. The place holds both sides and the height on the axis. */
vec3 moved(vec3 q, vec3 at, Section o, float half_, float free) {
  if (uDrum > 1.5) {
    float ball = uPress.x, wide = uPress.y;
    float r = length(q.xy), y = q.z;
    float deep = max(0.0, 4.3 - (ball - wide));
    float pile = deep * 0.13;
    float edge = sqrt(max(0.0, wide * wide - pow(ball - 4.3 - pile, 2.0)));
    float top = deep <= 0.0 ? 4.3 : r < edge ? ball - sqrt(max(wide * wide - r * r, 0.0)) : 4.3 + pile * exp((edge - r) / (0.45 * edge + 0.2));
    float share = clamp((y + 4.3) / 8.6, 0.0, 1.0);
    vec2 side = q.xy * (1.0 + 0.012 * deep * sin(share * 3.14159));
    return vec3(side.x, y + (top - 4.3) * share * share * share, side.y);
  }
  if (uDrum > 0.5) {
    float squeezed = uPress.x / 16.0;
    float z = q.z / 8.0;
    float wide = sqrt(max(0.2, 1.0 / squeezed + 0.6 * (1.0 / squeezed - 1.0) * (0.3333 - z * z)));
    return vec3(q.x * wide, -8.0 + (z + 1.0) * 0.5 * uPress.x, q.y * wide);
  }
  float ds = q.z - at.z;
  vec3 axis = normalize(o.dc.xyz);
  float lean = dot(o.du.xyz, axis) * q.x * uBar;
  lean /= sqrt(1.0 + lean * lean * 4.0);
  vec3 p = o.c.xyz + o.dc.xyz * ds + (o.u.xyz + o.du.xyz * ds) * q.x * (1.0 - 0.2 * lean) + (o.v.xyz + o.dv.xyz * ds) * q.y * (1.0 - (uForm.w > 0.5 ? 0.12 : 0.28) * lean);
  if (uCracked > 0.5) {
    if (uTools[3].w > 0.5) p = stamped(p, q, o.u.xyz, uTools[3], 0.0);
    if (uBar > 0.5 && uStyle < 4.5) p += axis * (half_ * 2.0 - 1.0) * max(0.0, uOpen - order(q.xy)) * uForm.x * 0.32 * exp(-abs(q.z - uCut) * 0.35);
    float hinge = uBar > 0.5 ? (uForm.w > 0.5 ? 1.6 : 3.0) : 1.3;
    float tip = uBar > 0.5 ? 0.42 : 0.14;
    float joined = smoothstep(uCut - hinge, uCut + hinge, q.z);
    float apart = smoothstep(order(q.xy) - 0.03, order(q.xy) + tip, uOpen * (1.03 + tip));
    float share = mix(joined, half_, apart);
    p = mix((uFirst * vec4(p, 1.0)).xyz, (uSecond * vec4(p, 1.0)).xyz, share);
    if (free < 0.5 && uTools[0].z > 0.0) p = stamped(p, q, mat3(uFirst) * o.u.xyz * (1.0 - share) + mat3(uSecond) * o.u.xyz * share, uTools[0], 1.0 - apart);
  } else if (uTools[0].z > 0.0) p = stamped(p, q, o.u.xyz, uTools[0], 0.0);
  if (free < 0.5) for (int i = 1; i < 3; i++) p = pressed(p, uTools[i]);
  return p;
}`

/** Bends a finely divided surface into the present shape of the specimen. */
export const SPECIMEN_VERTEX = `${HEAD}${NOISE}${SHAPE}
layout(location = 0) in vec4 aEdge;
layout(location = 1) in vec4 aRow;
uniform mat4 uMatrix;
uniform float uFree, uPlain;
out vec3 vWorld, vNormal, vRest, vAcross, vU, vV;
out vec2 vState;
flat out float vPart, vHalf;
void main() {
  float half_ = aRow.w;
  float way = half_ * 2.0 - 1.0;
  float part = aRow.x;
  float base = part > 1.5 ? uForm.z * way : part > 0.5 || aRow.y > 0.9999 ? uCut : mix(uForm.z * way, uCut, aRow.y);
  float inset = part > 0.5 ? 0.0 : 0.2 * (1.0 - sin(aRow.z));
  if (part < 0.5 && aRow.z < 1.57) base = way * (uForm.z - 0.2 * (1.0 - cos(aRow.z)));
  vec2 q = aEdge.xy;
  vec2 out_ = aEdge.zw;
  float slope = 0.0;
  if (uBar > 0.5) {
    float low = lower(base);
    float place = (q.x + uForm.x) / (2.0 * uForm.x);
    slope = (lower(base + 0.02) - lower(base - 0.02)) / 0.04 * (1.0 - place);
    q.x = mix(low, uForm.x, place);
  } else {
    slope = (radius(base + 0.05) - radius(base - 0.05)) / 0.1;
    q *= radius(base);
  }
  if (part > 0.5) {
    vec2 middle = uBar > 0.5 ? vec2((lower(base) + uForm.x) * 0.5, 0.0) : vec2(0.0);
    q = mix(middle, q, aRow.y);
    if (part > 1.5) q -= out_ * 0.2 * smoothstep(0.7, 1.0, aRow.y);
  }
  q -= out_ * inset;
  vec3 rest = vec3(q, base);
  vec3 one = vec3(1.0, 0.0, 0.0), two = vec3(0.0, 1.0, 0.0);
  if (part > 0.5 && part < 1.5) {
    rest.z += ridge(q);
    one.z = (ridge(q + vec2(0.04, 0.0)) - ridge(q - vec2(0.04, 0.0))) / 0.08;
    two.z = (ridge(q + vec2(0.0, 0.04)) - ridge(q - vec2(0.0, 0.04))) / 0.08;
  } else if (part < 0.5) {
    if (uDrum < 0.5 && uCracked > 0.5 && abs(base - uCut) < 3.2) rest.z += ridge(q) * smoothstep(3.2, 0.0, abs(base - uCut));
    one = vec3(-out_.y, out_.x, 0.0);
    two = aRow.z < 1.57 ? vec3(out_ * cos(aRow.z), -way * sin(aRow.z)) : vec3(uBar > 0.5 ? vec2(slope, 0.0) : out_ * slope, 1.0);
  }
  Section o = section(rest.z);
  vec3 p = moved(rest, rest, o, half_, uFree);
  if (uPlain > 0.5) {
    gl_Position = uMatrix * vec4(p, 1.0);
    return;
  }
  const float E = 0.03;
  vec3 a = (moved(rest + one * E, rest, o, half_, uFree) - p) / E;
  vec3 b = (moved(rest + two * E, rest, o, half_, uFree) - p) / E;
  vec3 middle = moved(vec3(uBar > 0.5 ? 0.6 : 0.0, 0.0, part > 0.5 ? rest.z - way * (part > 1.5 ? 0.6 : -0.6) : aRow.z < 1.57 ? rest.z - way * 0.8 : rest.z), rest, o, half_, 1.0);
  vec3 n = cross(a, b);
  float size = length(n);
  vec3 outward = p - middle;
  n = size > 1e-6 ? n / size : normalize(outward);
  if (dot(n, outward) < 0.0) n = -n;
  float hollow = 0.0;
  for (int i = 0; i < 5; i++) {
    if (uDents[i].w <= 0.0 || part > 0.5 && part < 1.5) continue;
    float far = distance(rest, uDents[i].xyz);
    float g = exp(-far * far / 0.9);
    p -= n * uDents[i].w * (g - 0.22 * exp(-pow((far - 1.5) / 0.45, 2.0)));
    vec3 d = rest - uDents[i].xyz;
    vec3 along = part < 0.5 ? a * dot(d, one) + b * dot(d, two) / max(dot(two, two), 0.1) : a * d.x + b * d.y;
    n = normalize(n - along * uDents[i].w * 2.0 * g);
    hollow += g;
  }
  float place = uBar > 0.5 ? rest.x / uForm.x : 2.0 * length(rest.xy) / max(radius(rest.z), 0.1) - 1.0;
  vec3 share = vec3(max(-place, 0.0), 1.0 - abs(place), max(place, 0.0));
  vState = vec2(dot(share, vec3(o.v.w, o.c.w, o.u.w)), dot(share, vec3(o.w.z, o.w.x, o.w.y)) + hollow * 0.3);
  if (uDrum > 1.5) {
    float deep = max(0.0, 4.3 - (uPress.x - uPress.y));
    float far = length(rest - vec3(0.0, 0.0, 4.3 - deep * 0.6)) / (1.5 + sqrt(deep * 10.0));
    vState = vec2(uPress.w * 1.3, 0.55) * exp(-far * far) * smoothstep(0.0, 0.5, deep);
  } else if (uDrum > 0.5) vState = vec2(uPress.w, (1.0 - uPress.x / 16.0) * 1.5) * (0.75 + 0.25 * cos(rest.z * 0.35));
  vWorld = p;
  vNormal = n;
  vRest = rest;
  vAcross = part < 0.5 && uBar < 0.5 ? b : part < 0.5 ? a : uBar > 0.5 ? a : a * rest.x + b * rest.y;
  vU = a;
  vV = b;
  vPart = part;
  vHalf = half_;
  gl_Position = uMatrix * vec4(p, 1.0);
}`

/** Fine relief of broken metal, needed by the surface shader. */
export const BREAK = `${NOISE}
/** Small pits, as torn metal has where tiny holes grew together. */
float pits(vec2 p) {
  vec2 i = floor(p), f = fract(p);
  float near = 1.0;
  for (int y = -1; y <= 1; y++) for (int x = -1; x <= 1; x++) {
    vec2 g = vec2(x, y);
    vec2 d = g + vec2(roll(i + g), roll(i + g + 31.0)) - f;
    near = min(near, dot(d, d));
  }
  return near;
}
float relief(vec2 q, float fine) {
  if (uStyle > 4.5) {
    float from = uBar > 0.5 ? (q.x + uForm.x) / (2.0 * uForm.x) : q.x / 6.6 + 0.5;
    vec2 ray = q - vec2(uBar > 0.5 ? -uForm.x : -3.3, 0.0);
    return wave(vec2(atan(ray.y, ray.x + 0.4) * 34.0, length(ray) * 0.7)) * 0.05 * smoothstep(0.45, 0.95, from);
  }
  float rough = 1.0;
  float extra = 0.0;
  if (uStyle > 2.5 && uStyle < 3.5) {
    float late = smoothstep(0.1, 0.45, q.x / 3.3 + wave(q * 0.9) * 0.12);
    float far = length(q + vec2(3.6, 0.0));
    extra = (1.0 - late) * 0.03 * pow(0.5 + 0.5 * sin(far * far * 1.25 + wave(q * 0.7) * 0.6), 6.0);
    rough = mix(0.12, 1.0, late);
  }
  if (uStyle > 1.5 && uStyle < 2.5) {
    float r = length(q);
    extra = 0.02 * wave(vec2(r * 9.0, 2.0)) + 0.014 * wave(vec2(r * 21.0, 8.0));
    rough = 0.3;
  }
  float grit = wave(q * 4.3) * 0.07 + sqrt(pits(q * 3.4)) * 0.13;
  if (fine > 0.01) grit += fine * (sqrt(pits(q * 8.5 + 5.0)) * 0.055 + wave(q * 19.0) * 0.016);
  return extra + grit * rough;
}`

type Mesh = { array: WebGLVertexArrayObject; side: number; count: number; rounds: number }

/** Outline of a cross-section: place and outward direction of every corner. */
function outline(body: Body, fine: boolean) {
  const { bar, size } = body.shape
  const points: number[][] = []
  if (!bar) {
    const count = fine ? 144 : 72
    for (let i = 0; i < count; i++) {
      const angle = (i / count) * Math.PI * 2
      points.push([Math.cos(angle), Math.sin(angle), Math.cos(angle), Math.sin(angle)])
    }
    return points
  }
  const round = 0.22
  const [high, deep] = size
  const corners = [[1, 1], [-1, 1], [-1, -1], [1, -1]]
  const bend = fine ? 6 : 3
  corners.forEach(([a, b], n) => {
    const start = (n * Math.PI) / 2
    for (let i = 0; i <= bend; i++) {
      const angle = start + (i / bend) * (Math.PI / 2)
      const [x, y] = [Math.cos(angle), Math.sin(angle)]
      points.push([a * (high - round) + x * round, b * (deep - round) + y * round, x, y])
    }
    const next = corners[(n + 1) % 4]
    const from = points[points.length - 1]
    const angle = start + Math.PI / 2
    const to = [next[0] * (high - round) + Math.cos(angle) * round, next[1] * (deep - round) + Math.sin(angle) * round]
    const parts = (n % 2 === 0 ? 20 : 14) / (fine ? 1 : 2)
    for (let i = 1; i < parts; i++) points.push([from[0] + ((to[0] - from[0]) * i) / parts, from[1] + ((to[1] - from[1]) * i) / parts, from[2], from[3]])
  })
  return points
}

/** Draws the specimen from its smooth cross-sections. */
export class Specimen {
  private stations: WebGLTexture
  private meshes = new Map<string, Mesh>()

  constructor(private device: Device) {
    const { gl } = device
    this.stations = device.texture(STATIONS, 4, gl.RGBA32F, gl.NEAREST)
  }

  private mesh(body: Body, fine: boolean, caps: number): Mesh {
    const { bar, size, long } = body.shape
    const name = [bar, size, long, fine].join()
    const known = this.meshes.get(name)
    if (known) return known
    const { gl } = this.device
    const edge = outline(body, fine)
    const across = edge.length
    const values: number[] = []
    const sides: number[] = []
    const faces: number[] = []
    const add = (rows: number[][], part: number, half: number, into: number[]) => {
      const first = values.length / 8
      for (const [t, turn] of rows) for (const corner of edge) values.push(...corner, part, t, turn, half)
      const way = (part === CRACK ? 1 : 0) + half + (part === SIDE ? 0 : 1) + (bar ? 1 : 0)
      for (let r = 1; r < rows.length; r++)
        for (let i = 0; i < across; i++) {
          const [a, b] = [first + (r - 1) * across + i, first + (r - 1) * across + ((i + 1) % across)]
          const [c, d] = [a + across, b + across]
          if (way % 2) into.push(a, b, d, a, d, c)
          else into.push(a, d, b, a, c, d)
        }
    }
    const count = fine ? 110 : 56
    const dense = 3.3
    for (const half of [0, 1]) {
      const rows = [0, 0.2, 0.4, 0.6, 0.8, 1].map((share) => [0, share * 1.5])
      for (let i = 0; i <= count; i++) rows.push([1 - (Math.exp(dense * (1 - Math.max(i / count, 0.012))) - 1) / (Math.exp(dense) - 1) * (i === count ? 0 : 1), 2])
      add(rows, SIDE, half, sides)
      const rings = (many: number) => Array.from({ length: many + 1 }, (_, i) => [1 - i / many, 2])
      add(rings(caps), END, half, sides)
      add(rings(fine ? 44 : 14), CRACK, half, faces)
    }
    const array = gl.createVertexArray()
    gl.bindVertexArray(array)
    gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer())
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(values), gl.STATIC_DRAW)
    for (const i of [0, 1]) {
      gl.enableVertexAttribArray(i)
      gl.vertexAttribPointer(i, 4, gl.FLOAT, false, 32, i * 16)
    }
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, gl.createBuffer())
    gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, new Uint32Array([...sides, ...faces]), gl.STATIC_DRAW)
    this.device.bare()
    const mesh = { array, side: sides.length, count: sides.length + faces.length, rounds: across }
    this.meshes.set(name, mesh)
    return mesh
  }

  /** Sends the present shape to the graphics card. */
  update(body: Body) {
    const { gl } = this.device
    this.device.upload(this.stations, STATIONS, 4, gl.RGBA, gl.FLOAT, body.stations)
  }

  values(body: Body, drum: number, neck: boolean) {
    const { size, long, bar } = body.shape
    return {
      uForm: [size[0], size[1], long, neck ? 1 : 0], uBar: bar, uDrum: drum, uStyle: body.style, uOpen: body.open, uCut: body.cut, uCracked: body.cracked,
      uFirst: body.halves[0], uSecond: body.halves[1],
    }
  }

  draw(program: Program, body: Body, fine: boolean, drum: number) {
    const { gl } = this.device
    const mesh = this.mesh(body, fine, drum === 2 ? 60 : 8)
    program.texture("uStations", 6, this.stations)
    gl.bindVertexArray(mesh.array)
    gl.drawElements(gl.TRIANGLES, body.cracked ? mesh.count : mesh.side, gl.UNSIGNED_INT, 0)
    this.device.bare()
  }
}
