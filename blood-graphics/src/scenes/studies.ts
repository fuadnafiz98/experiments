import type { Frame } from "./scene"

/** Shader parts of the light studies: the view ray, a band of colours, and a dial around the object. */

type Stop = [number, string]

/** A band of colours that repeats, from places between 0 and 1. It follows the shared palette when one is chosen. */
export const band = (stops: Stop[]) => `
uniform float uNatural;
const float PLACES[${stops.length}] = float[${stops.length}](${stops.map(([at]) => at.toFixed(4)).join(", ")});
const vec3 PAINTS[${stops.length}] = vec3[${stops.length}](${stops.map(([, paint]) => `vec3(${paint})`).join(", ")});
vec3 band(float t) {
  t = fract(t);
  vec3 c = PAINTS[0];
  for (int i = 1; i < ${stops.length}; i++) c = mix(c, PAINTS[i], smoothstep(PLACES[i - 1], PLACES[i], t));
  return uNatural > 0.5 ? c : tint(t) * dot(c, vec3(0.5, 0.8, 0.5));
}`

export const VIEW = `
in vec2 vUv;
out vec4 color;
uniform vec3 uRight, uUp, uBack, uEye, uAcross, uAlong, uDeep;
uniform vec2 uLens, uShift, uSize;
uniform float uSamples, uDistance, uTime;
vec3 seen(vec3 v) { return vec3(dot(v, uRight), dot(v, uUp), dot(v, uBack)); }
vec3 local(vec3 v) { return vec3(dot(v, uAcross), dot(v, uAlong), dot(v, uDeep)); }
vec3 world(vec3 v) { return uAcross * v.x + uAlong * v.y + uDeep * v.z; }
vec2 plane() { return (vUv * 2.0 - 1.0 + uShift) * uLens * uDistance; }
vec3 ground(vec2 q) {
  float r = length(q);
  float turn = atan(q.y, q.x) / 6.2831853 + uTime * 0.002;
  float at = turn * 72.0;
  float major = step(abs(mod(floor(at + 0.5), 6.0)), 0.5);
  float across = abs(fract(at + 0.5) - 0.5) / 72.0 * 6.2831853 * r;
  float soft = fwidth(r);
  float thick = max(0.0018, soft * 0.45);
  float tick = smoothstep(thick + soft, thick, across) * smoothstep(1.305 - soft, 1.305, r) * smoothstep(1.326 + 0.034 * major + soft, 1.326 + 0.034 * major, r);
  return vec3(0.0015, 0.0016, 0.003) + vec3(0.006, 0.007, 0.03) * exp(-r * r * 0.7) + vec3(0.75, 0.74, 0.7) * tick;
}
vec2 spot(int i) {
  if (uSamples < 1.5) return vec2(0.0);
  return uSamples < 2.5 ? vec2(0.25) * (i == 0 ? 1.0 : -1.0) : vec2(i == 0 ? 0.125 : i == 1 ? -0.375 : i == 2 ? 0.375 : -0.125, i == 0 ? 0.375 : i == 1 ? 0.125 : i == 2 ? -0.125 : -0.375);
}`

/** Averages the samples of a pixel. The function trace returns a colour and how much of the sample it covers. */
export const MAIN = `
void main() {
  vec4 sum = vec4(0.0);
  int count = int(uSamples + 0.5);
  for (int i = 0; i < count; i++) {
    vec2 s = vUv * 2.0 - 1.0 + spot(i) * 2.0 / uSize + uShift;
    vec3 d = normalize(uRight * (s.x * uLens.x) + uUp * (s.y * uLens.y) - uBack);
    sum += trace(local(uEye), local(d));
  }
  sum /= float(count);
  color = vec4(ground(plane()) * (1.0 - sum.a) + sum.rgb, 1.0);
}`

type Axis = number[]

const unit = (v: Axis) => {
  const size = Math.hypot(...v)
  return v.map((value) => value / size)
}

const cross = (a: Axis, b: Axis) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]

/** Three directions at right angles. The second one is the given one. */
export const stand = (along: Axis) => {
  const second = unit(along)
  const third = unit(cross([1, 0, 0.001], second))
  return { uAcross: cross(second, third), uAlong: second, uDeep: third }
}

export const sight = ({ camera, width, height, ratio, rich, tint, natural, time }: Frame) => ({
  uRight: camera.right, uUp: camera.up, uBack: camera.back, uEye: camera.eye, uShift: camera.shift,
  uLens: [camera.tangent * camera.aspect, camera.tangent], uDistance: camera.distance, uSize: [width, height],
  uSamples: ratio >= 2.5 ? 1 : ratio >= 1.9 ? (rich > 0.5 ? 2 : 1) : rich > 0.6 ? 4 : rich > 0.2 ? 2 : 1, uTint: tint, uNatural: natural, uTime: time,
})

export const STAND = { yaw: 0, pitch: 0, distance: 4.6, nearest: 2.2, farthest: 8, low: -1.4, high: 1.4, drift: 0, fov: 0.62 }
