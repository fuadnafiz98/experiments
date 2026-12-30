import type { Device, Program, Target } from "../engine/gl"
import { HEAD, PALETTE, SCREEN } from "../engine/glsl"
import type { Block, Kernel } from "../engine/kernel"
import { cross, multiply, normalize, perspective, viewFrom, type Vec3 } from "../engine/math"
import { CARRY, CELLS, FLAT, Fluid, SHARP } from "./fluid"
import { ROCKS, rocks } from "./rocks"
import type { Frame, Scene } from "./scene"

/** Size of the living water in metres, and how far in front of the viewer it begins. */
const WIDE = 13
const START = 0.5
/** Cells of the waves along each side. */
const SIDE = CELLS * 2
const EYE = 1.6
const LIGHTS = [-0.74, -0.68, -0.23, -0.2, 0.08, 0.56]

const PLACE = `
vec2 patch_(vec2 p) { return vec2(p.x / ${WIDE}.0 + 0.5, (-p.y - ${START}) / ${WIDE}.0); }
float inside(vec2 q) { vec2 e = min(q, 1.0 - q); return smoothstep(0.0, 0.06, min(e.x, e.y)); }`

const LAMP = `
uniform float uSpecies, uNatural;
/** Light of the plankton, from faint to bright. */
vec3 lamp(float e) {
  vec3 a = uSpecies < 0.5 ? vec3(0.0, 0.07, 0.42) : uSpecies < 1.5 ? vec3(0.0, 0.24, 0.12) : vec3(0.16, 0.025, 0.46);
  vec3 b = uSpecies < 0.5 ? vec3(0.004, 0.36, 0.95) : uSpecies < 1.5 ? vec3(0.06, 0.85, 0.4) : vec3(0.55, 0.16, 1.05);
  vec3 h = uSpecies < 0.5 ? vec3(0.2, 0.95, 1.15) : uSpecies < 1.5 ? vec3(0.55, 1.15, 0.7) : vec3(1.0, 0.65, 1.2);
  if (uNatural < 0.5) { a = tint(0.55) * 0.4; b = tint(0.75) * 0.9; h = mix(b, vec3(1.0), 0.4); }
  return mix(mix(a, b, smoothstep(0.0, 0.5, e)), h, smoothstep(0.55, 1.5, e)) * e;
}`

/** Red is the flash of the plankton and green the slow afterglow of dense clumps. The flow carries both. */
const MOVE = `${HEAD}${CARRY}${SHARP}
in vec2 vUv;
out vec4 color;
uniform sampler2D uNoise, uWaves;
uniform vec4 uLine, uSwim;
uniform vec2 uStrong;
uniform float uFade;
float near(vec4 line) {
  vec2 a = vUv - line.xy, b = line.zw - line.xy;
  return length(a - b * clamp(dot(a, b) / max(dot(b, b), 0.0000001), 0.0, 1.0));
}
void main() {
  vec4 c = max(sharp(uImage, origin(vUv)), 0.0);
  float clump = texture(uNoise, vUv * 4.3).r * 0.5 + texture(uNoise, vUv.yx * 13.0 + 0.4).g * 0.32 + texture(uNoise, vUv * 37.0).b * 0.18;
  float many = 0.1 + 1.35 * smoothstep(0.4, 0.66, clump);
  float a = near(uLine) / 0.017, b = near(uSwim) / 0.0105;
  float stir = uStrong.x * exp(-a * a) + uStrong.y * exp(-b * b);
  vec2 v = texture(uFlow, vUv).rg;
  float shear = (length(texture(uFlow, vUv + vec2(0.006, 0.0)).rg - v) + length(texture(uFlow, vUv + vec2(0.0, 0.006)).rg - v)) / ${CELLS}.0;
  stir += min(shear * 4.5, 0.2) + min(max(abs(texture(uWaves, vUv).g) * 26.0 - 0.012, 0.0), 0.28);
  float add = stir * many * uStep;
  c.r = min(c.r * exp(-uStep * 2.3 / uFade) + add * 9.0, 1.15);
  c.g = min(c.g * exp(-uStep * 0.5 / uFade) + stir * smoothstep(0.46, 0.66, clump) * uStep * 2.6, 0.5);
  color = vec4(c.rg, 0.0, 1.0);
}`

/** A tile of round stones: how they lean, their height and their tone. */
const STONES = `${HEAD}
in vec2 vUv;
out vec4 color;
vec3 hash(vec2 p) { vec3 q = fract(vec3(p.xyx) * vec3(0.1031, 0.103, 0.0973)); q += dot(q, q.yxz + 33.33); return fract((q.xxy + q.yzz) * q.zyx); }
vec2 stone(vec2 uv, float many, float seed) {
  vec2 p = uv * many, i = floor(p), f = p - i;
  float best = 0.0, tone = 0.0;
  for (int y = -1; y <= 1; y++) for (int x = -1; x <= 1; x++) {
    vec2 g = vec2(x, y);
    vec3 h = hash(mod(i + g, many) + seed);
    vec2 d = g + 0.2 + h.xy * 0.6 - f;
    float a = h.z * 6.28;
    d = vec2(cos(a) * d.x - sin(a) * d.y, sin(a) * d.x + cos(a) * d.y);
    d.x *= 1.0 + 0.7 * h.x;
    float r = 0.42 + 0.26 * h.y;
    float s = 1.0 - pow(length(d) / r, 2.1);
    if (s > best) { best = s; tone = h.x; }
  }
  return vec2(sqrt(best), tone);
}
vec2 bed(vec2 uv) {
  vec2 a = stone(uv, 26.0, 1.0), b = stone(uv + 0.37, 47.0, 80.0), c = stone(uv, 96.0, 190.0);
  a.x *= step(0.45, a.y);
  vec2 r = vec2(c.x * 0.22, c.y);
  if (b.x * 0.52 > r.x) r = vec2(b.x * 0.52, b.y);
  if (a.x > r.x) r = a;
  return r;
}
void main() {
  float e = 1.0 / 1024.0;
  vec2 h = bed(vUv);
  vec2 lean = vec2(bed(vUv + vec2(e, 0.0)).x - bed(vUv - vec2(e, 0.0)).x, bed(vUv + vec2(0.0, e)).x - bed(vUv - vec2(0.0, e)).x);
  color = vec4(lean * 3.0, h);
}`

const AIR = `
const float LIGHTS[${LIGHTS.length}] = float[${LIGHTS.length}](${LIGHTS.map((at) => at.toFixed(2)).join(", ")});
vec3 heaven(vec3 d) {
  float up = max(d.y, 0.0);
  float turn = atan(d.x, -d.z);
  float warm = 0.3 + 0.7 * exp(-(turn + 0.22) * (turn + 0.22) * 1.3);
  vec3 c = mix(vec3(0.075, 0.15, 0.28), vec3(0.02, 0.062, 0.16), smoothstep(0.0, 0.5, up));
  c = mix(c, vec3(0.2, 0.14, 0.15), warm * exp(-up * 11.0) * 0.5);
  return mix(c, vec3(1.25, 0.58, 0.26), warm * exp(-up * 34.0) * 0.62) * 0.34;
}`

/** Light that spreads through the water: red near a flash and green further away. */
const SPREAD = `${HEAD}
in vec2 vUv;
out vec4 color;
uniform sampler2D uImage;
void main() {
  vec2 sum = vec2(0.0);
  float total = 0.0;
  for (float i = 0.0; i < 18.0; i++) {
    float a = i * 2.39996, r = sqrt((i + 0.5) / 18.0);
    vec2 o = vec2(cos(a), sin(a)) * r;
    float w = exp(-r * r * 2.2);
    vec3 near = texture(uImage, vUv + o * 0.03).rgb, far = texture(uImage, vUv + o * 0.085).rgb;
    sum += vec2(near.r + near.g * 0.6, far.r + far.g * 0.6) * w;
    total += w;
  }
  color = vec4(sum / total, 0.0, 1.0);
}`

/** The skin of the rocks: its slope in red and green, and its height in blue. It is worked out once. */
const CRAG = `${HEAD}
in vec2 vUv;
out vec4 color;
uniform sampler2D uNoise;
float grain(vec2 p) { return texture(uNoise, p).r * 0.5 + texture(uNoise, p * 3.0).g * 0.3 + texture(uNoise, p * 10.0).b * 0.2; }
void main() {
  float e = 0.0066, h = grain(vUv);
  color = vec4((vec2(grain(vUv + vec2(e, 0.0)), grain(vUv + vec2(0.0, e))) - h) * 4.0 + 0.5, h, 1.0);
}`

/** The noise of the page with smaller copies, so that distant water does not flicker. */
const GRAIN = `${HEAD}
in vec2 vUv;
out vec4 color;
uniform sampler2D uNoise;
void main() { color = texture(uNoise, vUv); }`

const SHOW = `${HEAD}${PALETTE}${PLACE}${LAMP}${AIR}
in vec2 vUv;
out vec4 color;
uniform sampler2D uImage, uWaves, uStones, uNoise, uSoft;
uniform vec3 uRight, uUp, uBack;
uniform vec2 uLens;
uniform float uTime, uSwell, uGlow, uRich, uDot;
float cloud(vec2 p) { return texture(uNoise, p).r * 0.5 + texture(uNoise, p * 2.1 + 0.3).g * 0.28 + texture(uNoise, p * 4.7 + 0.7).b * 0.22; }
vec3 hash(vec2 p) { vec3 q = fract(vec3(p.xyx) * vec3(0.1031, 0.103, 0.0973)); q += dot(q, q.yxz + 33.33); return fract((q.xxy + q.yzz) * q.zyx); }
vec3 sky(vec3 d) {
  vec3 c = heaven(d);
  float turn = atan(d.x, -d.z);
  vec2 q = vec2(turn * 0.5, 0.0) + vec2(d.x, 1.0) * 0.16 / (d.y + 0.22) + uTime * 0.0004;
  float veil = smoothstep(0.38, 0.62, cloud(q * vec2(0.55, 1.0)));
  float high = smoothstep(0.02, 0.2, d.y);
  c = mix(c, c * 0.7 + vec3(0.013, 0.018, 0.028), veil * high * 0.8);
  c += vec3(0.06, 0.023, 0.012) * veil * smoothstep(0.02, 0.07, d.y) * exp(-d.y * 13.0) * 0.6;
  vec2 s = vec2(turn, d.y) * 190.0, i = floor(s);
  vec3 h = hash(i + 7.0);
  vec2 g = (fract(s) - 0.3 - h.yz * 0.4) / max(fwidth(s), vec2(0.0001));
  c += vec3(0.8, 0.9, 1.0) * step(0.982, h.x) * exp(-dot(g, g) / (uDot * uDot * 0.7)) * (0.15 + h.y * h.y * h.y * 1.5) * (1.0 - veil * 0.9) * smoothstep(0.05, 0.25, d.y);
  float hill = 0.004 + 0.011 * texture(uNoise, vec2(turn * 0.21 + 0.13, 0.5)).r + 0.011 * smoothstep(0.35, 0.8, texture(uNoise, vec2(turn * 0.42 + 0.6, 0.2)).g) + 0.0022 * textureLod(uNoise, vec2(turn * 5.0, 0.7), 0.0).b;
  float edge = fwidth(d.y);
  c = mix(vec3(0.012, 0.012, 0.018) + vec3(0.003, 0.005, 0.01), c, smoothstep(hill - edge, hill + edge, d.y));
  for (int k = 0; k < ${LIGHTS.length}; k++) {
    vec2 g = vec2(turn - LIGHTS[k], d.y - 0.004);
    float r = dot(g, g);
    c += vec3(1.0, 0.8, 0.52) * (7.0 * exp(-r * 700000.0) + 0.07 * exp(-r * 14000.0));
  }
  return c;
}
/** Slope of the water: two long swells and wind ripples, whose crests lie across the view. */
vec2 swell(vec2 p, float far) {
  float t = uTime;
  vec2 s = vec2(0.35, 0.94) * 0.022 * cos(dot(p, vec2(0.35, 0.94)) * 2.6 + t * 1.5);
  s += vec2(-0.5, 0.87) * 0.018 * cos(dot(p, vec2(-0.5, 0.87)) * 4.7 + t * 2.3 + 1.0);
  s += (texture(uNoise, p * vec2(0.05, 0.16) + t * vec2(0.004, 0.011)).rg - 0.5) * vec2(0.08, 0.2);
  s += (texture(uNoise, p * vec2(0.13, 0.42) + t * vec2(-0.008, 0.017)).gb - 0.5) * vec2(0.06, 0.13);
  s += (texture(uNoise, p * vec2(0.45, 1.1) + t * vec2(0.021, -0.03)).br - 0.5) * vec2(0.035, 0.06);
  return s * uSwell;
}
/** Single plankton: points of light that keep the size of a pixel at any distance. */
float sparks(vec2 p, mat2 toScreen, float each, float level) {
  float space = min(length(toScreen * vec2(1.0, 0.0)), length(toScreen * vec2(0.0, 1.0))) / each;
  float show = smoothstep(2.0, 5.0, space / uDot);
  if (show <= 0.0 || level < 0.02) return 0.0;
  vec2 q = p * each, i = floor(q);
  vec3 h = hash(i + each);
  vec2 at = 0.5 + 0.28 * vec2(sin(uTime * (0.3 + h.x) + h.y * 40.0), cos(uTime * (0.25 + h.y) + h.z * 40.0));
  vec2 d = toScreen * ((q - i - at) / each);
  float lit = smoothstep(h.z * 1.15, h.z * 1.15 + 0.22, level);
  float twinkle = 0.35 + 0.65 * pow(0.5 + 0.5 * sin(uTime * (1.5 + 5.0 * h.x) + h.y * 50.0), 2.0);
  float size = uDot * (0.55 + 0.7 * h.x * h.x);
  return show * lit * twinkle * exp(-dot(d, d) / (size * size)) * (0.5 + 1.6 * h.y * h.y);
}
void main() {
  vec2 s = vUv * 2.0 - 1.0;
  vec3 d = normalize(uRight * (s.x * uLens.x) + uUp * (s.y * uLens.y) - uBack);
  float down = min(d.y, -0.0015);
  float t = -${EYE.toFixed(2)} / down;
  vec2 p = d.xz * t;
  mat2 toScreen = inverse(mat2(dFdx(p), dFdy(p)));
  if (d.y > -0.0015) { color = vec4(sky(vec3(d.x, max(d.y, 0.0), d.z)), 1.0); return; }
  vec2 q = patch_(p);
  float live = inside(q);
  vec2 lean = swell(p, t);
  float ring = 0.0;
  if (live > 0.0) {
    float e = 1.0 / ${2 * CELLS}.0;
    float run = 2.0 * e * ${WIDE}.0;
    vec2 g = vec2(texture(uWaves, q + vec2(e, 0.0)).r - texture(uWaves, q - vec2(e, 0.0)).r, -(texture(uWaves, q + vec2(0.0, e)).r - texture(uWaves, q - vec2(0.0, e)).r)) / run;
    g = clamp(g, -0.7, 0.7) * live;
    ring = min(length(g), 0.6);
    lean += g;
  }
  vec3 n = normalize(vec3(-lean.x, 1.0, -lean.y));
  float facing = max(dot(n, -d), 0.02);
  float mirror = min(0.02 + 0.98 * pow(1.0 - facing, 5.0), 0.68);
  vec3 r = reflect(d, n);
  r.y = abs(r.y);
  vec3 above = heaven(normalize(r + vec3(0.0, 0.02, 0.0)));
  float lamps = 0.0, turn = atan(r.x, -r.z), here = atan(d.x, -d.z);
  for (int k = 0; k < ${LIGHTS.length}; k++) {
    float wide = 0.0022 + 0.012 / (1.0 + t * 0.4);
    float g = (mix(here, turn, 0.55) - LIGHTS[k]) / wide;
    lamps += exp(-g * g);
  }
  lamps *= exp(-r.y * r.y * 95.0) * smoothstep(2.5, 11.0, t);
  vec3 bent = refract(d, n, 0.75);
  float deep = 0.2 + 0.045 * max(-p.y - 1.5, 0.0);
  float path = deep / max(-bent.y, 0.2);
  vec2 bed = p + bent.xz * path;
  vec2 w = patch_(bed);
  float clear = exp(-path * 1.5) * smoothstep(12.0, 4.5, t);
  vec2 soft = texture(uSoft, q).rg * live * uGlow;
  vec3 c = vec3(0.0014, 0.005, 0.011) + lamp(soft.g * 0.9) * vec3(0.1, 0.16, 0.2);
  if (clear > 0.003) {
    vec4 stone = texture(uStones, bed / 2.0);
    float rough = texture(uNoise, bed * 1.7).g * 0.5 + texture(uNoise, bed * 5.3).b * 0.5;
    vec3 m = normalize(vec3(-stone.x, 0.42, stone.y) + vec3(rough - 0.5, 0.0, 0.5 - rough) * 0.25);
    float open = 0.12 + 0.88 * smoothstep(0.02, 0.45, stone.z);
    vec3 paint = mix(vec3(0.07, 0.065, 0.06), vec3(0.34, 0.32, 0.29), stone.w * stone.w * (0.5 + rough)) * open;
    float e = 0.02;
    vec2 light = texture(uSoft, w).rg * inside(w) * uGlow;
    vec2 to = vec2(texture(uSoft, w + vec2(e, 0.0)).g - texture(uSoft, w - vec2(e, 0.0)).g, -(texture(uSoft, w + vec2(0.0, e)).g - texture(uSoft, w - vec2(0.0, e)).g));
    vec3 l = normalize(vec3(to * 2.5, 0.12 + light.r * 0.35));
    float lit = (light.r * 0.8 + light.g * 0.75) * pow(max(dot(m, l.xzy), 0.0), 1.4);
    float focus = clamp(1.0 - (lean.x + lean.y) * 2.2, 0.55, 1.9);
    vec3 shine = lamp(min(lit * 1.2, 1.1));
    c += (shine * paint * 6.5 * focus + pow(max(dot(m, normalize(l.xzy - bent)), 0.0), 40.0) * lamp(light.r) * 0.12 * open + paint * vec3(0.028, 0.046, 0.07)) * clear;
  }
  if (live > 0.0) {
    vec2 inner = mix(q, w, 0.3);
    vec2 place = mix(p, bed, 0.3);
    vec3 glow = texture(uImage, inner).rgb * live * uGlow;
    vec2 warp = (texture(uNoise, place * 0.35 + uTime * 0.006).rg - 0.5) * 0.16;
    float fine = texture(uNoise, place * 0.9 + warp).r * 0.42 + texture(uNoise, place.yx * 2.3 - warp * 2.0).g * 0.33 + texture(uNoise, place * 6.1 + warp).b * 0.25;
    float strand = smoothstep(0.4, 0.68, fine);
    float level = glow.r * (0.12 + 1.35 * strand) + glow.g * 1.5 * strand * strand * strand;
    c = c * (1.0 - 0.35 * min(level, 1.0)) + lamp(level * 1.15);
    c += lamp(soft.r) * 0.09;
    float seen = glow.r * 1.1 + glow.g * 1.25 + soft.g * 0.2;
    float points = sparks(place, toScreen, 7.0, seen * 0.8) * 1.5 + sparks(place, toScreen, 17.0, seen) + sparks(place + 3.7, toScreen, 34.0, seen);
    if (uRich > 0.5) points += sparks(place + 9.1, toScreen, 61.0, seen) * 0.8;
    c += mix(lamp(1.0), vec3(1.0), 0.35) * points * 2.6;
    c += lamp(min(soft.r * 1.4 + soft.g, 1.0)) * ring * 2.0;
  }
  c = mix(c, above, mirror);
  c = mix(c, heaven(vec3(d.x, 0.0, d.z)) * 0.6, smoothstep(20.0, 160.0, t) * 0.6);
  color = vec4(c + vec3(1.0, 0.74, 0.42) * 1.6 * lamps, 1.0);
}`

const ROCK_VERTEX = `${HEAD}
layout(location = 0) in vec3 aPlace;
layout(location = 1) in vec3 aNormal;
uniform mat4 uMatrix;
uniform float uFlip, uTime;
out vec3 vWorld, vNormal;
void main() {
  vWorld = aPlace;
  vNormal = aNormal;
  vec3 p = aPlace;
  if (uFlip > 0.5) {
    p.y = -p.y * 0.82;
    p.x += 0.022 * sin(p.y * 34.0 + uTime * 2.4 + p.z) * min(1.0, abs(p.y) * 6.0);
  }
  gl_Position = uMatrix * vec4(p, 1.0);
}`

const ROCK = `${HEAD}${PALETTE}${PLACE}${LAMP}${AIR}
in vec3 vWorld, vNormal;
out vec4 color;
uniform sampler2D uSoft, uRough, uWaves;
uniform float uFlip, uGlow, uTime;
vec3 bump(vec2 p, float much) {
  if (much < 0.03) return vec3(0.0, 0.0, 0.5);
  vec3 c = texture(uRough, p * 0.55).rgb;
  return vec3((c.rg - 0.5) * 0.25, c.b);
}
void main() {
  vec2 q = patch_(vWorld.xz);
  float y = vWorld.y - texture(uWaves, q).r - 0.01 * sin(vWorld.x * 9.0 + uTime * 1.4) - 0.007 * sin(vWorld.z * 14.0 - uTime * 1.9);
  if (uFlip > 0.5 && y < 0.0) discard;
  vec3 n = normalize(vNormal);
  vec3 side = pow(abs(n), vec3(4.0));
  side /= side.x + side.y + side.z;
  if (uFlip > 0.5) side = vec3(0.0);
  vec3 a = bump(vWorld.zy, side.x), b = bump(vWorld.xz + 3.0, side.y), g = bump(vWorld.xy + 7.0, side.z);
  vec3 lean = vec3(0.0, a.y, a.x) * side.x + vec3(b.x, 0.0, b.y) * side.y + vec3(g.x, g.y, 0.0) * side.z;
  float tone = uFlip > 0.5 ? 0.5 : a.z * side.x + b.z * side.y + g.z * side.z;
  vec3 m = normalize(n - lean * 5.0);
  vec3 v = normalize(vec3(0.0, ${EYE.toFixed(2)}, 0.0) - vWorld);
  float crack = smoothstep(0.3, 0.46, tone);
  vec3 base = mix(vec3(0.08, 0.066, 0.058), vec3(0.34, 0.285, 0.25), smoothstep(0.34, 0.7, tone)) * (0.35 + 0.65 * crack);
  float wet = smoothstep(0.17, 0.03, y + (tone - 0.5) * 0.12);
  base *= 1.0 - 0.55 * wet;
  vec3 c = base * (heaven(vec3(m.x, 0.35, m.z)) * (0.35 + 0.65 * max(m.y, 0.0)) * 1.7 + vec3(0.02, 0.017, 0.017) * max(dot(m, vec3(-0.35, 0.55, 0.75)), 0.0) * 2.2 + heaven(vec3(0.0, 0.02, -1.0)) * 0.9 * max(-m.z, 0.0));
  vec3 r = reflect(-v, m);
  c += heaven(vec3(r.x, abs(r.y), r.z)) * (0.02 + 0.55 * pow(1.0 - max(dot(m, v), 0.0), 5.0)) * (0.1 + 0.75 * wet);
  vec2 out_ = normalize(n.xz + 0.0001);
  float glow = 0.0;
  for (float i = 0.0; i < 2.0; i++) glow += dot(texture(uSoft, patch_(vWorld.xz + out_ * (0.18 + i * 0.28))).rg, vec2(0.55, 0.75));
  glow *= 0.54 * uGlow * step(0.0, q.y);
  float up = max(y, 0.0);
  float from = max(dot(m, normalize(vec3(out_.x, -0.35 - up, out_.y))) * 0.75 + 0.25, 0.0);
  c += lamp(min(glow, 0.9)) * from * exp(-up * 3.6) * (base * 3.4 + 0.03 * wet);
  c += lamp(min(glow, 0.8)) * exp(-up * up * 5000.0) * 0.12 * step(0.0, y);
  float show = uFlip > 0.5 ? 0.6 * smoothstep(1.1, 0.0, y) : y > 0.0 ? 1.0 : exp(y * 13.0) * 0.85;
  show *= smoothstep(0.0, 1.0, abs(dot(n, v)) / max(fwidth(dot(n, v)) * 1.5, 0.001));
  color = vec4(c * (uFlip > 0.5 ? 0.7 : 1.0) * show, show);
}`

/** A bay at night. Whatever moves the water makes the plankton in it flash. */
export class Bay implements Scene {
  orbit = FLAT
  bloom = 0.34
  surfaces = false
  settle = 260
  grab = true
  forgets = true
  programs: Program[]
  private move: Program
  private look: Program
  private stone: Program
  private rock: Program
  private spread: Program
  private copy: Program
  private soft: Target | null = null
  private grain!: WebGLTexture
  private rough!: WebGLTexture
  private crag: Program
  private fluid!: Fluid
  private high: Block | null = null
  private rise!: Block
  private solid!: Block
  private shore!: Block
  private packed!: Block
  private waves: WebGLTexture | null = null
  private tile: WebGLTexture | null = null
  private mesh!: { stream: ReturnType<Device["stream"]>; count: number }
  private yaw = 0
  private pitch = 0
  private last: number[] | null = null
  private swim: number[] | null = null
  private idle = 0
  private drop = 1.5
  private loud = 0
  private tell = 0
  private heard = -1

  constructor(private device: Device, private kernel: Kernel) {
    this.move = device.program(SCREEN, MOVE)
    this.look = device.program(SCREEN, SHOW)
    this.stone = device.program(SCREEN, STONES)
    this.rock = device.program(ROCK_VERTEX, ROCK)
    this.spread = device.program(SCREEN, SPREAD)
    this.copy = device.program(SCREEN, GRAIN)
    this.crag = device.program(SCREEN, CRAG)
    this.programs = [this.crag, this.move, this.look, this.stone, this.rock, this.spread, this.copy]
  }

  private build(noise: WebGLTexture) {
    const { device, kernel } = this
    const { gl } = device
    this.high = kernel.reserve(SIDE * SIDE)
    this.rise = kernel.reserve(SIDE * SIDE)
    this.packed = kernel.reserve(SIDE * SIDE)
    this.waves = device.texture(SIDE, SIDE, gl.RG16F, gl.LINEAR)
    this.soft = device.target(128, 128, true)
    const walls = (side: number) => {
      const block = kernel.reserve(side * side)
      const solid = kernel.floats(block)
      const turns = ROCKS.map((rock) => [Math.cos(rock.turn), Math.sin(rock.turn)])
      for (let j = 0; j < side; j++) {
        const z = -((j + 0.5) / side) * WIDE - START
        for (let k = 0; k < ROCKS.length; k++) {
          const rock = ROCKS[k]
          const b = z - rock.z
          if (Math.abs(b) > 1.6) continue
          const c = turns[k][0]
          const s = turns[k][1]
          for (let i = 0; i < side; i++) {
            const a = ((i + 0.5) / side - 0.5) * WIDE - rock.x
            if (Math.abs(a) > 1.6) continue
            const far = Math.hypot((a * c + b * s) / rock.size[0], (-a * s + b * c) / rock.size[2])
            solid[j * side + i] = Math.max(solid[j * side + i], Math.min(1, Math.max(0, (0.95 - far) * 5)))
          }
        }
      }
      return block
    }
    this.solid = walls(CELLS)
    this.shore = walls(SIDE)
    const shore = kernel.floats(this.shore)
    for (let i = 0; i < shore.length; i++) {
      const edge = Math.min(i % SIDE, SIDE - 1 - (i % SIDE), Math.floor(i / SIDE), SIDE - 1 - Math.floor(i / SIDE))
      if (edge < 24) shore[i] = 1 - (1 - shore[i]) * (0.86 + (0.14 * edge) / 24)
    }
    this.tile = this.print(1024, gl.RGBA16F, this.stone.use(), 4)
    this.grain = this.print(256, gl.RGBA8, this.copy.use().texture("uNoise", 0, noise), 2)
    this.rough = this.print(1024, gl.RGBA8, this.crag.use().texture("uNoise", 0, noise), 2)
    const { corners, order } = rocks()
    const stream = device.stream([3, 3])
    stream.write(corners, true)
    stream.index(order)
    this.mesh = { stream, count: order.length }
  }

  /** Draws a square that repeats, with smaller copies for the distance. */
  private print(size: number, format: number, _program: Program, sharp: number) {
    const { device } = this
    const { gl } = device
    const tile = gl.createTexture()!
    const frame = gl.createFramebuffer()
    gl.activeTexture(gl.TEXTURE7)
    gl.bindTexture(gl.TEXTURE_2D, tile)
    gl.texStorage2D(gl.TEXTURE_2D, Math.log2(size) + 1, format, size, size)
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR)
    const sharper = gl.getExtension("EXT_texture_filter_anisotropic")
    if (sharper) gl.texParameteri(gl.TEXTURE_2D, sharper.TEXTURE_MAX_ANISOTROPY_EXT, sharp)
    gl.bindFramebuffer(gl.FRAMEBUFFER, frame)
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, tile, 0)
    gl.viewport(0, 0, size, size)
    gl.disable(gl.BLEND)
    gl.disable(gl.DEPTH_TEST)
    device.fill()
    gl.deleteFramebuffer(frame)
    gl.generateMipmap(gl.TEXTURE_2D)
    return tile
  }

  enter(frame: Frame) {
    this.fluid = Fluid.open(this.device, this.kernel, false)
    if (!this.high) this.build(frame.noise)
    this.kernel.floats(this.high!).fill(0)
    this.kernel.floats(this.rise).fill(0)
    this.last = null
    this.swim = null
    this.idle = 9
  }

  private view({ camera: { aspect } }: Frame) {
    const pitch = (aspect < 0.8 ? 0.34 : 0.27) + this.pitch
    const [c, s] = [Math.cos(pitch), Math.sin(pitch)]
    const back: Vec3 = [Math.sin(this.yaw) * c, s, Math.cos(this.yaw) * c]
    const right = normalize(cross([0, 1, 0], back))
    const tall = aspect < 0.8 ? 0.68 : 0.5
    return { back, right, up: cross(back, right), lens: [tall * aspect, tall] }
  }

  /** The place in the water under the pointer, from 0 to 1, or nothing when it is in the sky. */
  private under(frame: Frame) {
    const { back, right, up, lens } = this.view(frame)
    const [x, y] = [frame.pointer.x * lens[0], frame.pointer.y * lens[1]]
    const ray = [0, 1, 2].map((k) => right[k] * x + up[k] * y - back[k])
    if (ray[1] > -0.03) return null
    const t = -EYE / ray[1]
    const at = [(ray[0] * t) / WIDE + 0.5, (-ray[2] * t - START) / WIDE]
    return at.every((value) => value > 0.01 && value < 0.99) ? at : null
  }

  private dip(at: number[], radius: number, depth: number) {
    this.kernel.call("bay_dip", this.high!, at[0] * SIDE, at[1] * SIDE, radius * 2, depth)
  }

  click(frame: Frame) {
    const at = this.under(frame)
    if (!at) return
    this.dip(at, 1.9, 0.13)
    for (let i = 0; i < 6; i++) {
      const turn = (i / 6) * Math.PI * 2
      this.fluid.push(at[0] + Math.cos(turn) * 0.015, at[1] + Math.sin(turn) * 0.015, Math.cos(turn) * 34, Math.sin(turn) * 34, 3)
    }
    frame.sounds.splash(5, 210, 620, 0.1, 0.8, 0.7)
    frame.sounds.splash(70, 700, 4200, 0.34, 0.9, 0.42, "tick")
  }

  /** Moves something through the water from the place where it was. */
  private stroke(from: number[], to: number[], dt: number, size: number) {
    const speed = [0, 1].map((k) => ((to[k] - from[k]) * CELLS) / dt)
    const fast = Math.hypot(...speed)
    const calm = Math.min(1, 70 / Math.max(fast, 0.001))
    if (fast > 1.5) {
      this.fluid.push(to[0], to[1], speed[0] * calm * 0.75, speed[1] * calm * 0.75, 4 * size)
      this.dip(to, 1.3 * size, Math.min(0.012, fast * 0.0004) * size)
    }
    return { line: [...from, ...to], strong: Math.min(1, fast / 24) }
  }

  /** The sea, the water that laps at the rocks, and the bubbles that follow the pointer. */
  private listen(frame: Frame, hand: number, fish: number) {
    const { sounds, dt, pointer, settings } = frame
    this.loud += (Math.max(hand, fish * 0.35) - this.loud) * (1 - Math.exp(-dt * (hand > this.loud ? 12 : 3.5)))
    this.tell -= dt
    if (this.tell > 0) return
    this.tell = 0.1
    this.heard++
    const kernel = this.kernel
    const side = Math.max(-0.7, Math.min(0.7, pointer.x * 0.7))
    sounds.repeat("sea", 16000, 12, (out) => kernel.call("sound_sea", out, 16000, 5), 0.1 + settings.waves * 0.0022, -0.25, 2600)
    if (this.heard > 0) sounds.repeat("lap", 22050, 8, (out) => kernel.call("sound_water", out, 22050, 90, 260, 1500, 8, 1, 11), 0.05 + settings.waves * 0.0011, 0.35, 2400)
    if (this.heard > 1) sounds.repeat("stir", 22050, 6, (out) => kernel.call("sound_water", out, 22050, 1500, 420, 4200, 6, 1, 77), this.loud * 0.75, side, 700 + this.loud * 5200)
  }

  update(frame: Frame) {
    const { settings, time, pointer, noise } = frame
    const { fluid, kernel } = this
    const { gl } = this.device
    const dt = Math.min(frame.dt, 0.034)
    const ease = 1 - Math.exp(-dt * 0.9)
    const follow = settings.follow ? 1 : 0
    this.yaw += ((pointer.active ? -pointer.x * (frame.camera.aspect < 0.8 ? 0.5 : 0.3) * follow : 0) - this.yaw) * ease
    this.pitch += ((pointer.active ? -pointer.y * 0.1 * follow : 0) - this.pitch) * ease
    if (dt <= 0) return
    const at = pointer.active ? this.under(frame) : null
    let hand = { line: [9, 9, 9, 9], strong: 0 }
    if (at) {
      const from = this.last ?? at
      hand = this.stroke(from, at, dt, 1)
      if (hand.strong > 0.05) this.idle = 0
    }
    this.last = at
    this.idle += dt
    let fish = { line: [9, 9, 9, 9], strong: 0 }
    if (settings.swim && this.idle > 4) {
      const t = time * 0.42
      const to = [0.5 + 0.135 * Math.sin(t) + 0.04 * Math.sin(t * 2.7), 0.27 + 0.105 * Math.cos(t * 1.31) + 0.03 * Math.sin(t * 2.1)]
      if (this.swim) fish = this.stroke(this.swim, to, dt, 0.8)
      this.swim = to
    } else this.swim = null
    this.drop -= dt
    if (settings.swim && this.drop < 0) {
      this.drop = 0.8 + Math.random() * 2.2
      const place = [0.22 + Math.random() * 0.56, 0.08 + Math.random() * 0.6]
      this.dip(place, 1.1, 0.035)
      fluid.push(place[0], place[1], (Math.random() - 0.5) * 50, (Math.random() - 0.5) * 50, 2.4)
    }
    fluid.block(this.solid)
    fluid.step(dt, { swirl: 26, fade: 0.9 })
    const steps = dt > 0.02 ? 2 : 1
    const speed = (0.85 * dt * SIDE) / WIDE / steps
    for (let i = 0; i < steps; i++) kernel.call("bay_wave", this.high!, this.rise, this.shore, speed * speed, Math.exp((-dt * 0.84) / steps))
    kernel.call("ink_image", this.high!, this.rise, this.packed)
    this.device.upload(this.waves!, SIDE, SIDE, gl.RG, gl.HALF_FLOAT, kernel.halves(this.packed))
    fluid.paint(this.move, {
      uStep: dt, uLine: hand.line, uSwim: fish.line, uStrong: [hand.strong, fish.strong], uFade: settings.fade / 4,
    }, { uNoise: noise, uWaves: this.waves! })
    const soft = this.soft!
    gl.bindFramebuffer(gl.FRAMEBUFFER, soft.frame)
    gl.viewport(0, 0, soft.width, soft.height)
    this.spread.use().texture("uImage", 0, fluid.image)
    this.device.fill()
    this.listen(frame, hand.strong, fish.strong)
  }

  draw(frame: Frame) {
    const { gl } = this.device
    const { settings, camera, time } = frame
    const { back, right, up, lens } = this.view(frame)
    const values = {
      uTint: frame.tint, uNatural: frame.natural, uSpecies: settings.species, uGlow: settings.glow / 60, uTime: time, uSwell: 0.25 + settings.waves * 0.018,
      uRich: frame.detail > 0.5, uDot: Math.max(0.8, frame.height / 900), uRight: right, uUp: up, uBack: back, uLens: lens,
    }
    this.fluid.show(frame, this.look, values, { uWaves: this.waves!, uStones: this.tile!, uNoise: this.grain, uSoft: this.soft!.texture })
    const matrix = multiply(perspective(lens[1], camera.aspect, 0.1, 60), viewFrom(right, up, back, [0, EYE, 0]))
    gl.enable(gl.BLEND)
    gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA)
    gl.enable(gl.DEPTH_TEST)
    gl.depthMask(true)
    for (const flip of [1, 0]) {
      gl.clear(gl.DEPTH_BUFFER_BIT)
      this.rock.use({ ...values, uMatrix: matrix, uFlip: flip }).texture("uSoft", 0, this.soft!.texture).texture("uRough", 1, this.rough).texture("uWaves", 2, this.waves!)
      this.mesh.stream.bind()
      gl.drawElements(gl.TRIANGLES, this.mesh.count, gl.UNSIGNED_INT, 0)
    }
    this.device.bare()
    gl.disable(gl.DEPTH_TEST)
    gl.disable(gl.BLEND)
  }
}
