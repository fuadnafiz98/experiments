/** Shared shading for polished spheres drawn as points. */
export const BALL = `
in vec3 vColor;
in vec3 vCentre;
in vec3 vGlow;
in float vRadius;
out vec4 color;
uniform mat4 uProjection;
void main() {
  vec2 q = gl_PointCoord * 2.0 - 1.0;
  q.y = -q.y;
  float r2 = dot(q, q);
  if (r2 > 1.0) discard;
  vec3 n = vec3(q, sqrt(1.0 - r2));
  vec4 clip = uProjection * vec4(vCentre + n * vRadius, 1.0);
  gl_FragDepth = clip.z / clip.w * 0.5 + 0.5;
  vec3 v = normalize(-vCentre);
  vec3 r = reflect(-v, n);
  float box = smoothstep(0.8, 0.93, dot(r, normalize(vec3(-0.5, 0.75, 0.45))));
  float strip = smoothstep(0.08, 0.02, abs(r.x - 0.72)) * smoothstep(-0.6, 0.0, r.y);
  float sky = smoothstep(-0.1, 1.0, r.y);
  float edge = pow(1.0 - max(dot(n, v), 0.0), 3.0);
  float key = max(dot(n, normalize(vec3(-0.5, 0.75, 0.5))), 0.0);
  vec3 c = vColor * (0.05 + 0.5 * key + 0.35 * sky + 0.9 * edge) + (vColor * 0.5 + 0.5) * (box * 1.3 + strip * 0.5);
  color = vec4(c + vGlow * (0.4 + 0.6 * n.z), 1.0);
}`

export const HEATED = `
vec3 heated(float celsius) {
  float t = clamp((celsius - 480.0) / 220.0, 0.0, 1.0);
  return vec3(1.5, 0.28 * t, 0.05 * t) * t * t;
}`
