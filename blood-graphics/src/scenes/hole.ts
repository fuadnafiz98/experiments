import type { Device, Program } from "../engine/gl"
import { HEAD, PALETTE, RANDOM, SCREEN } from "../engine/glsl"
import type { Block, Kernel } from "../engine/kernel"
import type { Frame, Scene } from "./scene"

const COLUMNS = 512
const ROWS = 256
const SWEEP = 9.6

const FRAGMENT = `${HEAD}${PALETTE}${RANDOM}
in vec2 vUv;
out vec4 color;
uniform sampler2D uPaths, uNoise;
uniform vec3 uRight, uUp, uBack, uEye;
uniform vec2 uLens;
uniform vec2 uShift;
uniform float uFlare, uShadow, uTime, uDisk, uGlow;
const float HALF = ${COLUMNS / 2}.0;
float column(float angle) {
  if (angle < uShadow) return HALF - 0.5 - clamp(sqrt(1.0 - angle / uShadow) * HALF - 0.5, 0.0, HALF - 1.0) - 0.5;
  return HALF + clamp(sqrt((angle - uShadow) / (3.14159265 - uShadow)) * HALF - 0.5, 0.0, HALF - 1.0);
}
float path(float x, float y) {
  y = clamp(y, 0.0, ${ROWS - 1}.0);
  ivec2 at = ivec2(int(x), min(int(y), ${ROWS - 2}));
  vec2 f = vec2(x, y) - vec2(at);
  float side = f.x > 0.001 ? 1.0 : 0.0;
  ivec2 r = ivec2(int(side), 0);
  float a = mix(texelFetch(uPaths, at, 0).r, texelFetch(uPaths, at + r, 0).r, f.x);
  float b = mix(texelFetch(uPaths, at + ivec2(0, 1), 0).r, texelFetch(uPaths, at + ivec2(0, 1) + r, 0).r, f.x);
  return mix(a, b, f.y);
}
vec3 stars(vec3 d) {
  vec3 c = vec3(0.0);
  for (int layer = 0; layer < 2; layer++) {
    float scale = layer == 0 ? 70.0 : 150.0;
    vec3 p = d * scale;
    vec3 cell = floor(p);
    float pick = hash(cell + float(layer) * 17.0);
    if (pick > 0.975) {
      vec3 centre = cell + 0.3 + 0.4 * vec3(hash(cell + 1.7), hash(cell + 5.1), hash(cell + 9.4));
      vec3 away = cross(p, normalize(centre));
      float glow = exp(-dot(away, away) * 26.0);
      c += mix(vec3(1.0), tint(pick * 80.0), 0.6) * glow * (pick - 0.975) * 90.0;
    }
  }
  vec2 q = vec2(atan(d.z, d.x) / 6.2831853, d.y * 0.5);
  float a = textureLod(uNoise, q, 0.0).r;
  float b = textureLod(uNoise, q * vec2(2.0, 2.0) + 0.3, 0.0).b;
  float belt = exp(-pow((d.y * 0.8 + d.x * 0.35 + (a - 0.5) * 0.5) * 2.2, 2.0));
  c += tint(0.1 + a * 0.9 + d.x * 0.2) * belt * (0.05 + 0.5 * a * a) * 0.75;
  c += tint(0.75 + b * 0.3) * belt * b * b * 0.16;
  return c;
}
vec4 disk(vec3 p, vec3 heading, float r) {
  float inner = smoothstep(2.9, 3.5, r);
  float outer = smoothstep(uDisk, uDisk * 0.62, r);
  float turns = atan(p.z, p.x) / 6.2831853;
  float rate = 0.8 / pow(r, 1.5);
  float cloud = 0.0;
  for (int k = 0; k < 2; k++) {
    float phase = fract(uTime * 0.15 + float(k) * 0.5);
    float spin = turns + rate * (phase - 0.5) / 0.15;
    float weight = 1.0 - abs(phase * 2.0 - 1.0);
    vec2 q = vec2(r * 0.085 + float(k) * 0.37, spin);
    float n = textureLod(uNoise, q * vec2(1.0, 1.0), 0.0).r * 0.55;
    n += textureLod(uNoise, q * vec2(3.1, 2.0) + 0.2, 0.0).g * 0.45;
    n = n * 0.72 + textureLod(uNoise, q * vec2(7.0, 3.0) + 0.6, 0.0).b * 0.28;
    cloud += n * weight;
  }
  float dust = smoothstep(0.24, 0.78, cloud);
  float beta = sqrt(0.5 / (r - 1.0));
  vec3 orbit = normalize(vec3(p.z, 0.0, -p.x));
  float shift = sqrt((1.0 - 1.0 / r) * (1.0 - beta * beta)) / (1.0 - beta * dot(orbit, -heading));
  float warmth = pow(3.0 / r, 0.75) * shift;
  vec3 c = tint(1.12 - warmth * 0.95 + cloud * 0.22) + vec3(1.0, 0.85, 0.7) * smoothstep(0.75, 1.5, warmth) * 0.9;
  float left = 1.0 - uFlare / 14.0;
  if (left > 0.0) {
    float home = 6.5 * pow(left, 0.6667);
    float along = fract(turns - 0.8 / pow(6.5, 1.5) * 14.0 * log(left) + 0.5) - 0.5;
    float wide = 0.035 + 0.02 * uFlare;
    float far = (r - home) * 2.6;
    float hot = exp(-far * far - along * along / (wide * wide)) * smoothstep(0.0, 0.8, uFlare);
    c += (tint(1.0 - warmth * 0.6) + vec3(1.0, 0.8, 0.6)) * hot * 5.0 * 0.05 / (wide + 0.02);
    dust = max(dust, hot);
  }
  float power = pow(shift, 3.0) * pow(3.2 / r, 1.5) * (0.12 + 2.6 * dust * dust);
  float cover = inner * outer * (0.2 + 0.8 * dust);
  return vec4(c * power * 3.4 * uGlow * inner * outer, cover * 0.92);
}
void main() {
  vec2 s = vUv * 2.0 - 1.0;
  vec3 d = normalize(uRight * (s.x + uShift.x) * uLens.x + uUp * (s.y + uShift.y) * uLens.y - uBack);
  vec3 e1 = normalize(uEye);
  float along = dot(d, e1);
  vec3 lateral = d - along * e1;
  float side = length(lateral);
  vec3 e2 = lateral / max(side, 0.00001);
  float x = column(atan(side, -along));
  float node = atan(-e1.y, e2.y);
  if (node < 0.0) node += 3.14159265;
  vec3 c = vec3(0.0);
  float clear = 1.0;
  float scale = ${ROWS - 1}.0 / ${SWEEP};
  for (int k = 0; k < 3; k++) {
    float phi = node + float(k) * 3.14159265;
    float y = phi * scale;
    if (y > ${ROWS - 2}.0) break;
    float u = path(x, y);
    if (u > 1.0 / uDisk && u < 0.34) {
      float r = 1.0 / u;
      float slope = (path(x, y + 0.5) - path(x, y - 0.5)) * scale;
      vec3 out1 = cos(phi) * e1 + sin(phi) * e2;
      vec3 out2 = cos(phi) * e2 - sin(phi) * e1;
      vec3 heading = normalize(out2 * r - out1 * slope * r * r);
      vec4 hit = disk(out1 * r, heading, r);
      c += hit.rgb * clear;
      clear *= 1.0 - hit.a;
    }
  }
  ivec2 at = ivec2(int(x), ${ROWS});
  float f = fract(x);
  float end = texelFetch(uPaths, at, 0).r;
  float end2 = f > 0.001 ? texelFetch(uPaths, at + ivec2(1, 0), 0).r : end;
  if (x >= HALF && end > 0.0) {
    if (end2 > 0.0) end = mix(end, end2, f);
    c += stars(normalize(cos(end) * e1 + sin(end) * e2)) * clear;
  }
  color = vec4(c, 1.0);
}`

export class Hole implements Scene {
  orbit = { yaw: 0.4, pitch: 0.13, distance: 17, nearest: 6, farthest: 45, low: -1.45, high: 1.45, drift: 0.03, fov: 0.95 }
  bloom = 0.4
  programs: Program[]
  private sky: Program
  private table!: Block
  private texture!: WebGLTexture
  private distance = 0
  private shadow = 0
  private clock = 0
  private flare = 14

  constructor(private device: Device, private kernel: Kernel) {
    this.sky = device.program(SCREEN, FRAGMENT)
    this.programs = [this.sky]
  }

  enter() {
    if (this.table) return
    const { gl } = this.device
    this.table = this.kernel.reserve(COLUMNS * (ROWS + 1))
    this.texture = this.device.texture(COLUMNS, ROWS + 1, gl.R32F, gl.NEAREST)
  }

  click() {
    this.flare = 0
  }

  update(frame: Frame) {
    this.flare = Math.min(14, this.flare + (frame.dt * frame.settings.speed) / 100)
    const { gl } = this.device
    this.clock += (frame.dt * frame.settings.speed) / 100
    const { distance } = frame.camera
    if (Math.abs(distance - this.distance) < 0.002) return
    this.distance = distance
    this.shadow = this.kernel.call("hole_shadow", distance)
    this.kernel.call("hole_table", this.table, COLUMNS, ROWS, distance, SWEEP)
    this.device.upload(this.texture, COLUMNS, ROWS + 1, gl.RED, gl.FLOAT, this.kernel.floats(this.table))
  }

  draw(frame: Frame) {
    const { camera, settings } = frame
    this.device.gl.disable(this.device.gl.DEPTH_TEST)
    this.sky.use({
      uRight: camera.right, uUp: camera.up, uBack: camera.back, uEye: camera.eye,
      uLens: [camera.tangent * camera.aspect, camera.tangent], uTint: frame.tint,
      uShift: camera.shift, uFlare: this.flare, uShadow: this.shadow, uTime: this.clock, uDisk: settings.disk, uGlow: settings.glow / 100,
    })
    this.sky.texture("uPaths", 0, this.texture).texture("uNoise", 1, frame.noise)
    this.device.fill()
  }
}
