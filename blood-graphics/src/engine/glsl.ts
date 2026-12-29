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
uniform float uTime, uGlow, uRoom;
uniform vec2 uShift;
${PALETTE}
void main() {
  vec2 p = vUv * 2.0 - 1.0;
  if (uRoom > 1.5) {
    color = vec4(mix(vec3(0.4, 0.41, 0.43), vec3(0.62, 0.65, 0.69), smoothstep(-0.5, 0.9, p.y + uShift.y)), 1.0);
    return;
  }
  if (uRoom > 0.5) {
    vec2 q = (p + uShift) * uLens;
    float heading = atan(uBack.x, uBack.z);
    q.x -= heading * 1.0;
    vec3 c = mix(vec3(0.02, 0.013, 0.008), vec3(0.007, 0.009, 0.014), smoothstep(-0.2, 0.5, q.y));
    vec2 cell = q * 4.6 + vec2(0.0, uBack.y * 2.5);
    vec2 i = floor(cell);
    for (int n = 0; n < 9; n++) {
      vec2 at = i + vec2(float(n % 3), float(n / 3)) - 1.0;
      float id = fract(sin(dot(at, vec2(127.1, 311.7))) * 43758.5453);
      if (id < 0.62 || at.y < 0.0) continue;
      vec2 gap = cell - at - 0.5 - vec2(fract(id * 37.0) - 0.5, fract(id * 91.0) - 0.5) * 0.6;
      float size = 0.22 + 0.4 * fract(id * 53.0);
      float d = length(gap) / size;
      float disc = smoothstep(1.0, 0.82, d) * (0.55 + 0.45 * smoothstep(0.4, 0.95, d));
      c += mix(vec3(1.0, 0.48, 0.16), vec3(0.4, 0.62, 1.0), step(0.86, id)) * disc * (0.03 + 0.09 * fract(id * 17.0));
    }
    color = vec4(c * uGlow * 1.8, 1.0);
    return;
  }
  vec3 d = normalize(uRight * (p.x + uShift.x) * uLens.x + uUp * (p.y + uShift.y) * uLens.y - uBack);
  vec2 q = vec2(atan(d.z, d.x) / 6.2831853, d.y * 0.35);
  float a = textureLod(uNoise, q * vec2(1.0, 1.0) + uTime * 0.002, 0.0).r;
  float b = textureLod(uNoise, q * vec2(2.0, 1.6) - uTime * 0.003, 0.0).g;
  float cloud = smoothstep(0.35, 0.95, a * 0.65 + b * 0.45);
  vec3 c = tint(0.15 + a * 0.55 + d.y * 0.25) * cloud * 0.16;
  c += tint(0.62 + b * 0.4) * exp(-3.2 * dot(p, p)) * 0.07;
  color = vec4(c * uGlow, 1.0);
}`
