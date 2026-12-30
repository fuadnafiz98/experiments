import { HEAD, PALETTE } from "./glsl"
import { LIGHT } from "./light"

const SPHERE = `
in vec3 vColor;
in vec3 vCentre;
in vec3 vGlow;
in float vRadius;
uniform mat4 uProjection;
vec3 sphere() {
  vec2 q = gl_PointCoord * 2.0 - 1.0;
  q.y = -q.y;
  float r2 = dot(q, q);
  if (r2 > 1.0) discard;
  vec3 n = vec3(q, sqrt(1.0 - r2));
  vec4 clip = uProjection * vec4(vCentre + n * vRadius, 1.0);
  gl_FragDepth = clip.z / clip.w * 0.5 + 0.5;
  return n;
}`

/** Shading for metal spheres drawn as points. The light must be given in view space. */
export const BALL = `${HEAD}${PALETTE}${LIGHT}${SPHERE}
out vec4 color;
uniform float uRough;
void main() {
  vec3 n = sphere();
  vec3 p = vCentre + n * vRadius;
  vec3 v = normalize(-p);
  vec3 c = surface(vColor, uRough, p, n, v) * 0.72 + min(vColor * 1.3, vec3(1.0)) * stage(reflect(-v, n), 0.12) * 0.6;

  color = vec4(c + vGlow * (0.4 + 0.6 * n.z), 1.0);
}`

/** The same spheres for the shadow map. */
export const BALL_SHADOW = `${HEAD}${SPHERE}
void main() { sphere(); }`

/** Size in pixels of a sphere, in the camera's perspective or in the flat view of the light. */
export const BALL_SIZE = `
uniform float uPixels, uFlat;
float ballSize(float radius, float depth) { return 2.0 * radius * uPixels / mix(max(depth, 0.1), 1.0, uFlat) + 1.0; }`

export const HEATED = `
vec3 heated(float celsius) {
  float t = clamp((celsius - 480.0) / 220.0, 0.0, 1.0);
  return vec3(1.5, 0.28 * t, 0.05 * t) * t * t;
}`
