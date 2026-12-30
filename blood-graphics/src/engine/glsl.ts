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

/** Reads a small picture as a smooth surface, with four readings, so that its pixels do not show when it is enlarged. */
export const SOFT = `
vec4 soft(sampler2D image, vec2 uv) {
  vec2 size = vec2(textureSize(image, 0));
  vec2 p = uv * size - 0.5, i = floor(p), f = p - i, g = 1.0 - f;
  vec2 a = g * g * g / 6.0, d = f * f * f / 6.0, b = (4.0 - 6.0 * f * f + 3.0 * f * f * f) / 6.0, s = a + b, t = 1.0 - s;
  vec2 low = (i - 0.5 + b / s) / size, high = (i + 1.5 + d / t) / size;
  return mix(mix(texture(image, high), texture(image, vec2(low.x, high.y)), s.x), mix(texture(image, vec2(high.x, low.y)), texture(image, low), s.x), s.y);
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
uniform float uTime, uGlow, uRoom, uClean;
uniform vec2 uShift;
${PALETTE}
void main() {
  vec2 p = vUv * 2.0 - 1.0;
  if (uClean > 0.5 || uRoom > 0.5) {
    vec2 q = (p + uShift) * uLens;
    float pool = exp(-dot(q * vec2(1.5, 2.3), q * vec2(1.5, 2.3)) * 5.0);
    vec3 c = mix(vec3(0.0035, 0.004, 0.0055), vec3(0.034, 0.039, 0.05), pool);
    if (uRoom > 0.5) {
      c = mix(vec3(0.004, 0.0038, 0.004), vec3(0.05, 0.036, 0.024), pool);
      q.x -= atan(uBack.x, uBack.z);
      vec2 cell = q * 9.0 + vec2(0.0, uBack.y * 5.0 - 0.8);
      vec2 i = floor(cell);
      for (int n = 0; n < 9; n++) {
        vec2 at = i + vec2(float(n % 3), float(n / 3)) - 1.0;
        float id = fract(sin(dot(at, vec2(127.1, 311.7))) * 43758.5453);
        if (id < 0.72 || at.y < 0.0 || at.y > 3.0) continue;
        vec2 gap = cell - at - 0.5 - vec2(fract(id * 37.0) - 0.5, fract(id * 91.0) - 0.5) * 0.5;
        float d = length(gap) / (0.2 + 0.22 * fract(id * 53.0));
        c += mix(vec3(1.0, 0.5, 0.18), vec3(0.45, 0.65, 1.0), step(0.9, id)) * smoothstep(1.0, 0.9, d) * (0.7 + 0.3 * smoothstep(0.5, 0.95, d)) * (0.012 + 0.03 * fract(id * 17.0));
      }
    }
    color = vec4(c, 1.0);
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
