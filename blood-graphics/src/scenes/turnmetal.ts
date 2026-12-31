import { HEAD, PALETTE, RANDOM } from "../engine/glsl"
import { LIGHT } from "../engine/light"
import { PITCH } from "./turnplan.ts"

/** Rings and columns of the drawn bar, and the most cuts of turning tools that it can have. */
export const RINGS = 384
export const AROUND = 96
export const CUTS = 24

/** The shape of the work: a turned outline, a thread and the paths of drills and milling tools.
 * Places are (s, u, v) in mm: along the axis from the front face, and across it. */
const SOLID = `
uniform highp sampler2D uBar;
uniform vec4 uCuts[${CUTS * 3}];
uniform float uCount;
/** Where the thread is being cut, its depth on the side that is done, and on the other side. */
uniform vec3 uThread;
const float PITCH = ${PITCH.toFixed(1)};
vec2 across(float s) {
  float q = clamp((s + 5.0) / 0.05, 0.0, 4094.0);
  int i = int(q);
  return vec2(texelFetch(uBar, ivec2(i, 0), 0).r, texelFetch(uBar, ivec2(i + 1, 0), 0).r);
}
float outline(float s) {
  vec2 r = across(s);
  return mix(r.x, r.y, fract(clamp((s + 5.0) / 0.05, 0.0, 4094.0)));
}
float winding(float s, float angle) { return fract((s + PITCH * angle / 6.2831853) / PITCH) - 0.5; }
float threaded(float s, float angle) {
  float deep = s > uThread.x ? uThread.y : uThread.z;
  if (deep <= 0.0 || s < -0.5 || s > 20.4) return 99.0;
  return 12.0 - deep + 1.7320508 * abs(winding(s, angle)) * PITCH;
}
/** Depth inside a cut, in mm. \`side\` gets the way to its axis. */
float inside(int i, vec3 p, out vec3 side) {
  vec4 o = uCuts[i * 3], a = uCuts[i * 3 + 1];
  vec3 t = uCuts[i * 3 + 2].xyz;
  vec3 q = p - o.xyz;
  float h = dot(q, a.xyz);
  vec3 l = q - h * a.xyz;
  l -= t * clamp(dot(l, t) / max(dot(t, t), 0.0001), 0.0, 1.0);
  float far = length(l);
  side = -l / max(far, 0.0001);
  float wall = o.w - far;
  return min(wall, h + a.w * wall);
}`

export const BAR_VERTEX = `${HEAD}${SOLID}
uniform sampler2D uRings;
uniform mat4 uMatrix, uPart;
/** Everything on the near side of \`uSplit\` is left out when \`uSide\` is 1, and everything beyond it when it is -1. */
uniform float uSplit, uSide;
out vec3 vWorld, vLocal;
void main() {
  int k = gl_VertexID % ${AROUND + 1};
  vec2 ring = texelFetch(uRings, ivec2(gl_VertexID / ${AROUND + 1}, 0), 0).rg;
  if ((ring.x - uSplit) * uSide < 0.0) ring = vec2(uSplit, 0.0);
  float angle = float(k) * ${((Math.PI * 2) / AROUND).toFixed(8)};
  float r = min(ring.y, threaded(ring.x, angle));
  vLocal = vec3(ring.x, cos(angle) * r, sin(angle) * r);
  vWorld = (uPart * vec4(vLocal, 1.0)).xyz;
  gl_Position = uMatrix * vec4(vWorld, 1.0);
}`

/** A round pocket with a floor, drawn once for each cut. */
export const WALL_VERTEX = `${HEAD}${SOLID}
uniform mat4 uMatrix, uPart;
out vec3 vWorld, vLocal, vNormal;
out float vCut;
void main() {
  int i = gl_VertexID % 50, row = gl_VertexID / 50;
  vec4 o = uCuts[gl_InstanceID * 3], a = uCuts[gl_InstanceID * 3 + 1];
  vec3 t = uCuts[gl_InstanceID * 3 + 2].xyz;
  bool ahead = i < 25;
  float angle = radians(-90.0) + float(ahead ? i : i - 1) * radians(7.5);
  vec3 x = dot(t, t) > 0.0001 ? normalize(t) : normalize(cross(a.xyz, abs(a.x) < 0.8 ? vec3(1.0, 0.0, 0.0) : vec3(0.0, 1.0, 0.0)));
  vec3 way = x * cos(angle) + cross(a.xyz, x) * sin(angle);
  vec3 p = o.xyz + (ahead ? t : vec3(0.0));
  if (row == 0) p += way * o.w + a.xyz * 80.0;
  else if (row < 3) p += way * o.w;
  else p -= a.xyz * a.w * o.w;
  vNormal = row < 2 ? -way : normalize(a.xyz - way * a.w);
  vLocal = p;
  vCut = float(gl_InstanceID);
  vWorld = (uPart * vec4(p, 1.0)).xyz;
  gl_Position = uMatrix * vec4(vWorld, 1.0);
}`

const TRIM_BAR = `
  float near = -9.0;
  vec3 side = vec3(0.0);
  for (int i = 0; i < ${CUTS}; i++) {
    if (float(i) >= uCount) break;
    vec3 way;
    float deep = inside(i, vLocal, way);
    if (deep > near) { near = deep; side = way; }
  }
  if (near > 0.0) discard;`

const TRIM_WALL = `
  float wide = length(vLocal.yz);
  if ((vLocal.x - uSplit) * uSide < 0.0 || wide > min(outline(vLocal.x), threaded(vLocal.x, atan(vLocal.z, vLocal.y)))) discard;
  for (int i = 0; i < ${CUTS}; i++) {
    if (float(i) >= uCount) break;
    vec3 way;
    if (i != int(vCut + 0.5) && inside(i, vLocal, way) > 0.01) discard;
  }`

export const BAR_SHADOW = `${HEAD}${SOLID}
in vec3 vWorld, vLocal;
void main() {${TRIM_BAR}
}`

export const WALL_SHADOW = `${HEAD}${SOLID}
in vec3 vWorld, vLocal, vNormal;
in float vCut;
uniform float uSplit, uSide;
void main() {${TRIM_WALL}
}`

/** What the shiny part shows of the tool and the head above it, which are two round bars here. */
const MIRROR = `
uniform vec3 uEye, uBase, uTip, uShank, uHead;
float blocked(vec3 p, vec3 r, vec3 a, vec3 b, float wide) {
  vec3 u = b - a, w = a - p;
  float uu = dot(u, u), ur = dot(u, r), uw = dot(u, w), rw = dot(r, w);
  float k = clamp((ur * rw - uw) / max(uu - ur * ur, 0.0001), 0.0, 1.0);
  vec3 q = w + u * k;
  float t = dot(q, r);
  if (t <= 0.0) return 0.0;
  return smoothstep(wide * 1.06, wide * 0.94, length(q - r * t));
}
vec3 metal(vec3 base, float rough, vec3 n, vec3 v, vec3 streak) {
  vec3 c = steel(base, rough, vWorld, n, v, streak);
  vec3 r = reflect(-v, n);
  float tool = blocked(vWorld, r, uTip, uShank, 2.4), top = blocked(vWorld, r, uShank, uHead, 10.5);
  c = mix(c, base * HAZARD * 0.1, top * 0.8);
  return mix(c, base * 0.05, tool * 0.75);
}`

export const BAR_FRAGMENT = `${HEAD}${PALETTE}${RANDOM}${LIGHT}${SOLID}
in vec3 vWorld, vLocal;
out vec4 color;
uniform mat4 uPart;
uniform sampler2D uNoise;${MIRROR}
void main() {${TRIM_BAR}
  vec3 v = normalize(uEye - vWorld);
  float s = vLocal.x, r = max(length(vLocal.yz), 0.0001), angle = atan(vLocal.z, vLocal.y);
  vec3 away = vec3(0.0, vLocal.yz / r);
  vec2 cell = across(s);
  float slope = clamp((cell.y - cell.x) / 0.05, -400.0, 400.0);
  vec2 n2 = normalize(vec2(-slope, 1.0));
  int at = int(clamp((s + 5.0) / 0.05, 0.0, 4094.0));
  float finish = texelFetch(uBar, ivec2(cell.y > cell.x ? at + 1 : at, 1), 0).r;
  vec3 n = vec3(n2.x, away.yz * n2.y);
  vec3 run = vec3(n2.y, -away.yz * n2.x);
  bool end = abs(n2.x) > 0.7;
  float place = end ? r : s;
  vec3 base = uBase;
  float rough = 0.14, wide = 0.05;
  float deep = threaded(s, angle);
  if (deep < mix(cell.x, cell.y, 0.5) - 0.004) {
    float way = sign(winding(s, angle)) * 1.7320508;
    n = normalize(vec3(-way, away.yz) - vec3(0.0, -away.z, away.y) * way * PITCH / (6.2831853 * r));
    run = normalize(cross(n, cross(vec3(1.0, 0.0, 0.0), away)));
    rough = 0.13;
  } else if (finish > 0.0) {
    float q = place / finish;
    float seen = smoothstep(0.55, 0.2, fwidth(q));
    float ra = 1250.0 * finish * finish / 32.0;
    n = normalize(n + run * (fract(q) - 0.5) * 2.0 * finish / 1.6 * seen);
    float ring = texture(uNoise, vec2(place * 0.31, 0.37)).r - 0.5;
    n = normalize(n + run * ring * 0.03);
    rough = 0.11 + 0.035 * ra;
    wide = 0.05 + finish * 0.35;
  } else if (finish < -0.5) {
    vec2 grit = texture(uNoise, vec2(s * 0.08, angle * 0.6)).rg - 0.5;
    vec2 fine = texture(uNoise, vec2(s * 0.45, angle * 2.6)).rg - 0.5;
    n = normalize(n + run * (grit.x + fine.x) * (finish < -1.5 ? 1.8 : 1.2) + vec3(0.0, -away.z, away.y) * (grit.y + fine.y) * (finish < -1.5 ? 0.1 : 1.0));
    rough = 0.42;
    base *= finish < -1.5 ? 0.45 : 0.6;
  } else {
    float grain = texture(uNoise, vec2(angle * 2.4, s * 0.004)).r - 0.5;
    float saw = texture(uNoise, vec2(vLocal.y * 0.35, vLocal.z * 0.02)).g - 0.5;
    n = normalize(n + (end ? vec3(0.0, saw * 0.14, 0.0) : vec3(0.0, -away.z, away.y) * grain * 0.16));
    rough = 0.36 + grain * 0.12;
    base *= 0.52;
    wide = 0.0;
  }
  if (near > -0.22) n = normalize(n + side * 0.9);
  mat3 turn = mat3(normalize(uPart[0].xyz), normalize(uPart[1].xyz), normalize(uPart[2].xyz));
  color = vec4(metal(base, rough, normalize(turn * n), v, turn * run * wide), 1.0);
}`

export const WALL_FRAGMENT = `${HEAD}${PALETTE}${LIGHT}${SOLID}
in vec3 vWorld, vLocal, vNormal;
in float vCut;
out vec4 color;
uniform mat4 uPart;
uniform sampler2D uNoise;
uniform float uSplit, uSide;${MIRROR}
void main() {${TRIM_WALL}
  vec3 v = normalize(uEye - vWorld);
  int cut = int(vCut + 0.5);
  vec4 o = uCuts[cut * 3], a = uCuts[cut * 3 + 1];
  vec3 t = uCuts[cut * 3 + 2].xyz;
  vec3 n = normalize(vNormal);
  float floor_ = smoothstep(0.6, 0.9, dot(n, a.xyz));
  vec3 q = vLocal - o.xyz;
  float along = dot(t, t) > 0.0001 ? dot(q, normalize(t)) : 0.0;
  vec3 off = q - a.xyz * dot(q, a.xyz) - (dot(t, t) > 0.0001 ? normalize(t) * along : vec3(0.0));
  float arc = dot(t, t) > 0.0001 ? along - sqrt(max(o.w * o.w - dot(off, off), 0.0)) : length(off);
  float lines = mix(dot(q, a.xyz) * 2.4, arc * 2.2, floor_);
  float seen = smoothstep(0.5, 0.18, fwidth(lines));
  vec3 way = normalize(mix(a.xyz, dot(t, t) > 0.0001 ? normalize(t) : normalize(off + 0.0001), floor_));
  n = normalize(n + way * ((fract(lines) - 0.5) * 0.09 * seen + (texture(uNoise, vec2(lines * 0.13, 0.7)).r - 0.5) * 0.06));
  mat3 turn = mat3(normalize(uPart[0].xyz), normalize(uPart[1].xyz), normalize(uPart[2].xyz));
  color = vec4(metal(uBase, 0.15, normalize(turn * n), v, turn * way * 0.07), 1.0);
}`

/** A curled ribbon of metal. \`aPlace\` is its start and width, \`aTurn\` how it lies and the radius of its curl, \`aShape\` its length, how far it winds sideways for each turn, its thickness and its heat. */
export const CURL_VERTEX = `${HEAD}
layout(location = 0) in vec4 aPlace;
layout(location = 1) in vec4 aTurn;
layout(location = 2) in vec4 aShape;
uniform mat4 uMatrix;
out vec3 vWorld, vNormal;
out vec2 vAcross;
out float vHeat;
void main() {
  float t = float(gl_VertexID / 2) / 119.0, side = float(gl_VertexID % 2) - 0.5;
  float r = aTurn.w * (1.0 + 0.25 * t);
  float a = t * aShape.x / max(aTurn.w, 0.01);
  float wide = aPlace.w * smoothstep(1.0, 0.93, t);
  vec3 p = vec3(sin(a) * r, aShape.y * a / 6.2831853 + side * wide, aTurn.w - cos(a) * r);
  vec3 n = vec3(sin(a), 0.0, -cos(a));
  vec3 k = normalize(aTurn.xyz + 0.0001);
  float g = length(aTurn.xyz), c = cos(g), s = sin(g);
  p = p * c + cross(k, p) * s + k * dot(k, p) * (1.0 - c);
  vNormal = n * c + cross(k, n) * s + k * dot(k, n) * (1.0 - c);
  vWorld = aPlace.xyz + p;
  vAcross = vec2(side, t * aShape.x);
  vHeat = aShape.w;
  gl_Position = uMatrix * vec4(vWorld, 1.0);
}`

export const CURL_FRAGMENT = `${HEAD}${PALETTE}${LIGHT}
in vec3 vWorld, vNormal;
in vec2 vAcross;
in float vHeat;
out vec4 color;
uniform vec3 uEye, uBase;
uniform float uSpark;
void main() {
  if (uSpark > 0.5) { color = vec4(vec3(5.0, 2.4, 0.7) * vHeat, 1.0); return; }
  vec3 v = normalize(uEye - vWorld);
  vec3 n = normalize(vNormal);
  bool front = dot(n, v) > 0.0;
  if (!front) n = -n;
  float ridge = sin(vAcross.y * 24.0) * smoothstep(1.2, 0.3, fwidth(vAcross.y * 24.0));
  vec3 straw = mix(vec3(1.0), vec3(1.0, 0.72, 0.34), smoothstep(0.1, 0.45, vHeat));
  straw = mix(straw, vec3(0.38, 0.44, 0.8), smoothstep(0.5, 0.9, vHeat));
  color = vec4(steel(uBase * straw * (front ? 1.0 : 0.7), front ? 0.12 : 0.32, vWorld, normalize(n + v * 0.05 + cross(n, v) * ridge * (front ? 0.04 : 0.16)), v, vec3(0.0)), 1.0);
}`
