export const HEAD = `#version 300 es
precision highp float;
precision highp int;
precision highp sampler2D;
`

export const SCREEN = `${HEAD}
out vec2 vUv;
void main() {
  vUv = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2);
  gl_Position = vec4(vUv * 2.0 - 1.0, 0.0, 1.0);
}`

export const PALETTE = `
uniform mat4 uTint;
vec3 tint(float t) {
  vec3 c = uTint[0].xyz + uTint[1].xyz * cos(6.2831853 * (uTint[2].xyz * t + uTint[3].xyz));
  return c * c;
}`

export const RANDOM = `
float hash(float n) { return fract(sin(n * 12.9898) * 43758.5453); }
float hash(vec3 p) {
  p = fract(p * vec3(0.1031, 0.1030, 0.0973));
  p += dot(p, p.yxz + 33.33);
  return fract((p.x + p.y) * p.z);
}`

export const BACKDROP = `${HEAD}
in vec2 vUv;
out vec4 color;
uniform sampler2D uNoise;
uniform vec3 uRight, uUp, uBack;
uniform vec2 uLens;
uniform float uTime, uGlow;
uniform vec2 uShift;
${PALETTE}
void main() {
  vec2 p = vUv * 2.0 - 1.0;
  vec3 d = normalize(uRight * (p.x + uShift.x) * uLens.x + uUp * (p.y + uShift.y) * uLens.y - uBack);
  vec2 q = vec2(atan(d.z, d.x) / 6.2831853, d.y * 0.35);
  float a = textureLod(uNoise, q * vec2(1.0, 1.0) + uTime * 0.002, 0.0).r;
  float b = textureLod(uNoise, q * vec2(2.0, 1.6) - uTime * 0.003, 0.0).g;
  float cloud = smoothstep(0.35, 0.95, a * 0.65 + b * 0.45);
  vec3 c = tint(0.15 + a * 0.55 + d.y * 0.25) * cloud * 0.16;
  c += tint(0.62 + b * 0.4) * exp(-3.2 * dot(p, p)) * 0.07;
  color = vec4(c * uGlow, 1.0);
}`
