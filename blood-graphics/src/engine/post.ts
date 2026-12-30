import type { Device, Program, Target } from "./gl"
import { HEAD, SCREEN } from "./glsl"

const LEVELS = 6

const DOWN = `${HEAD}
in vec2 vUv;
out vec4 color;
uniform sampler2D uImage;
uniform vec2 uStep;
uniform float uFirst;
vec3 take(vec2 o) {
  vec3 c = texture(uImage, vUv + o * uStep).rgb;
  if (uFirst > 0.5) {
    c = min(c, vec3(24.0));
    float m = max(c.r, max(c.g, c.b));
    c *= smoothstep(0.25, 1.4, m) / (1.0 + m * 0.12);
  }
  return c;
}
void main() {
  vec3 c = take(vec2(0.0)) * 4.0;
  c += take(vec2(-1.0, -1.0)) + take(vec2(1.0, -1.0)) + take(vec2(-1.0, 1.0)) + take(vec2(1.0, 1.0));
  color = vec4(c / 8.0, 1.0);
}`

const UP = `${HEAD}
in vec2 vUv;
out vec4 color;
uniform sampler2D uImage;
uniform vec2 uStep;
uniform float uGain;
void main() {
  vec3 c = texture(uImage, vUv + vec2(-2.0, 0.0) * uStep).rgb + texture(uImage, vUv + vec2(2.0, 0.0) * uStep).rgb;
  c += texture(uImage, vUv + vec2(0.0, -2.0) * uStep).rgb + texture(uImage, vUv + vec2(0.0, 2.0) * uStep).rgb;
  c += 2.0 * (texture(uImage, vUv + vec2(-1.0, 1.0) * uStep).rgb + texture(uImage, vUv + vec2(1.0, 1.0) * uStep).rgb);
  c += 2.0 * (texture(uImage, vUv + vec2(-1.0, -1.0) * uStep).rgb + texture(uImage, vUv + vec2(1.0, -1.0) * uStep).rgb);
  color = vec4(c / 12.0 * uGain, 1.0);
}`

const FINISH = `${HEAD}
in vec2 vUv;
out vec4 color;
uniform sampler2D uImage, uBloom;
uniform float uFade, uTime, uStrength;
/* https://iolite-engine.com/blog_posts/minimal_agx_implementation */
const mat3 INTO = mat3(0.842479062, 0.042328242, 0.042375655, 0.0784336, 0.878468636, 0.0784336, 0.079223745, 0.079166127, 0.879142974);
const mat3 BACK = mat3(1.196879005, -0.052896852, -0.052971636, -0.098020881, 1.15190313, -0.09804345, -0.099029744, -0.098961177, 1.151073673);
float luma(vec3 c) { float l = dot(c, vec3(0.299, 0.587, 0.114)); return sqrt(l / (1.0 + l)); }
vec3 film(vec3 c) {
  vec3 x = clamp((log2(max(INTO * c, vec3(1e-10))) + 12.47393) / 16.5, 0.0, 1.0);
  vec3 x2 = x * x;
  vec3 x4 = x2 * x2;
  c = 15.5 * x4 * x2 - 40.14 * x4 * x + 31.96 * x4 - 6.868 * x2 * x + 0.4298 * x2 + 0.1191 * x - 0.00232;
  c = pow(max(c, 0.0), vec3(1.25));
  c = mix(vec3(dot(c, vec3(0.2126, 0.7152, 0.0722))), c, 1.55);
  return clamp(BACK * c, 0.0, 1.0);
}
vec3 smoothed() {
  vec2 s = 1.0 / vec2(textureSize(uImage, 0));
  vec3 m = texture(uImage, vUv).rgb;
  vec3 e = texture(uImage, vUv + vec2(-0.5, -0.5) * s).rgb, f = texture(uImage, vUv + vec2(0.5, -0.5) * s).rgb;
  vec3 g = texture(uImage, vUv + vec2(-0.5, 0.5) * s).rgb, h = texture(uImage, vUv + vec2(0.5, 0.5) * s).rgb;
  float a = luma(e), b = luma(f), c = luma(g), d = luma(h);
  float low = min(min(a, b), min(c, d)), high = max(max(a, b), max(c, d));
  if (high - low < max(0.03, high * 0.12)) return max(m + (m - (e + f + g + h) * 0.25) * 0.4, 0.0);
  vec2 way = vec2(c + d - a - b, a + c - b - d);
  way = clamp(way / (min(abs(way.x), abs(way.y)) + 0.03 * (a + b + c + d) + 0.004), -6.0, 6.0) * s;
  vec3 near = 0.5 * (texture(uImage, vUv - way * 0.1667).rgb + texture(uImage, vUv + way * 0.1667).rgb);
  vec3 far = near * 0.5 + 0.25 * (texture(uImage, vUv - way * 0.5).rgb + texture(uImage, vUv + way * 0.5).rgb);
  float l = luma(far);
  return l < low || l > high ? near : far;
}
void main() {
  vec2 p = vUv - 0.5;
  vec3 c = smoothed();
  c += texture(uBloom, vUv).rgb * uStrength;
  c *= 1.0 - dot(p, p) * 0.75;
  c = film(c * uFade * 1.25);
  float grain = fract(52.9829189 * fract(dot(gl_FragCoord.xy, vec2(0.06711056, 0.00583715)) + uTime * 0.61));
  color = vec4(c + (grain - 0.5) / 255.0, 1.0);
}`

const COPY = `${HEAD}
in vec2 vUv;
out vec4 color;
uniform sampler2D uImage;
void main() { color = vec4(texture(uImage, vUv).rgb, 1.0); }`

/** Below this share of the pixels of the screen, a picture is finished at its own size and enlarged last. */
const SMALL = 0.8

export class Post {
  private copy: Program
  private small: Target | null = null
  private down: Program
  private up: Program
  private finish: Program
  private levels: Target[] = []

  constructor(private device: Device) {
    this.down = device.program(SCREEN, DOWN)
    this.up = device.program(SCREEN, UP)
    this.finish = device.program(SCREEN, FINISH)
    this.copy = device.program(SCREEN, COPY)
  }

  get programs() {
    return [this.down, this.up, this.finish, this.copy]
  }

  resize(width: number, height: number) {
    for (const level of this.levels) level.dispose()
    this.levels = []
    this.small?.dispose()
    this.small = null
    for (let i = 1; i <= LEVELS; i++) {
      const w = Math.max(2, width >> i)
      const h = Math.max(2, height >> i)
      this.levels.push(this.device.target(w, h, false))
    }
  }

  run(image: Target, width: number, height: number, fade: number, time: number, strength: number) {
    const { device, levels } = this
    const { gl } = device
    gl.disable(gl.DEPTH_TEST)
    gl.disable(gl.BLEND)
    let source = image
    if (strength > 0.05) levels.forEach((level, i) => {
      gl.bindFramebuffer(gl.FRAMEBUFFER, level.frame)
      gl.viewport(0, 0, level.width, level.height)
      gl.invalidateFramebuffer(gl.FRAMEBUFFER, [gl.COLOR_ATTACHMENT0])
      this.down.use({ uStep: [1 / source.width, 1 / source.height], uFirst: i === 0 }).texture("uImage", 0, source.texture)
      device.fill()
      source = level
    })
    gl.enable(gl.BLEND)
    gl.blendFunc(gl.ONE, gl.ONE)
    for (let i = strength > 0.05 ? levels.length - 2 : -1; i >= 0; i--) {
      const from = levels[i + 1]
      const to = levels[i]
      gl.bindFramebuffer(gl.FRAMEBUFFER, to.frame)
      gl.viewport(0, 0, to.width, to.height)
      this.up.use({ uStep: [0.5 / from.width, 0.5 / from.height], uGain: 0.85 }).texture("uImage", 0, from.texture)
      device.fill()
    }
    gl.disable(gl.BLEND)
    const small = image.width * image.height < width * height * SMALL ? (this.small ??= device.target(image.width, image.height, false, undefined, true)) : null
    gl.bindFramebuffer(gl.FRAMEBUFFER, small?.frame ?? null)
    gl.viewport(0, 0, small?.width ?? width, small?.height ?? height)
    if (small) gl.invalidateFramebuffer(gl.FRAMEBUFFER, [gl.COLOR_ATTACHMENT0])
    this.finish.use({ uFade: fade, uTime: time % 10, uStrength: strength > 0.05 ? strength : 0 })
    this.finish.texture("uImage", 0, image.texture).texture("uBloom", 1, levels[0].texture)
    device.fill()
    if (!small) return
    gl.bindFramebuffer(gl.FRAMEBUFFER, null)
    gl.viewport(0, 0, width, height)
    this.copy.use().texture("uImage", 0, small.texture)
    device.fill()
  }
}
