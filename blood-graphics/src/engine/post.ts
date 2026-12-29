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
vec3 film(vec3 x) {
  x *= 0.82;
  return clamp((x * (2.51 * x + 0.03)) / (x * (2.43 * x + 0.59) + 0.14), 0.0, 1.0);
}
void main() {
  vec2 p = vUv - 0.5;
  vec2 shift = p * dot(p, p) * 0.004;
  vec3 c = vec3(texture(uImage, vUv + shift).r, texture(uImage, vUv).g, texture(uImage, vUv - shift).b);
  c += texture(uBloom, vUv).rgb * uStrength;
  c *= 1.0 - dot(p, p) * 0.75;
  c = film(c * uFade);
  float g = dot(c, vec3(0.2126, 0.7152, 0.0722));
  c = clamp(mix(vec3(g), c, 1.18), 0.0, 1.0);
  c = pow(c, vec3(1.0 / 2.2));
  float grain = fract(52.9829189 * fract(dot(gl_FragCoord.xy, vec2(0.06711056, 0.00583715)) + uTime * 0.61));
  color = vec4(c + (grain - 0.5) / 255.0, 1.0);
}`

export class Post {
  private down: Program
  private up: Program
  private finish: Program
  private levels: Target[] = []

  constructor(private device: Device) {
    this.down = device.program(SCREEN, DOWN)
    this.up = device.program(SCREEN, UP)
    this.finish = device.program(SCREEN, FINISH)
  }

  get programs() {
    return [this.down, this.up, this.finish]
  }

  resize(width: number, height: number) {
    for (const level of this.levels) level.dispose()
    this.levels = []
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
    levels.forEach((level, i) => {
      gl.bindFramebuffer(gl.FRAMEBUFFER, level.frame)
      gl.viewport(0, 0, level.width, level.height)
      this.down.use({ uStep: [1 / source.width, 1 / source.height], uFirst: i === 0 }).texture("uImage", 0, source.texture)
      device.fill()
      source = level
    })
    gl.enable(gl.BLEND)
    gl.blendFunc(gl.ONE, gl.ONE)
    for (let i = levels.length - 2; i >= 0; i--) {
      const from = levels[i + 1]
      const to = levels[i]
      gl.bindFramebuffer(gl.FRAMEBUFFER, to.frame)
      gl.viewport(0, 0, to.width, to.height)
      this.up.use({ uStep: [0.5 / from.width, 0.5 / from.height], uGain: 0.85 }).texture("uImage", 0, from.texture)
      device.fill()
    }
    gl.disable(gl.BLEND)
    gl.bindFramebuffer(gl.FRAMEBUFFER, null)
    gl.viewport(0, 0, width, height)
    this.finish.use({ uFade: fade, uTime: time % 10, uStrength: strength })
    this.finish.texture("uImage", 0, image.texture).texture("uBloom", 1, levels[0].texture)
    device.fill()
  }
}
