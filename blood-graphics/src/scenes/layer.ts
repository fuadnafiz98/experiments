import type { Device, Program, Target } from "../engine/gl"
import { HEAD, SCREEN, SOFT } from "../engine/glsl"
import type { Frame } from "./scene"

const JOIN = `${HEAD}${SOFT}
in vec2 vUv;
out vec4 color;
uniform sampler2D uImage;
void main() { color = soft(uImage, vUv); }`

/**
 * A picture with half the width and half the height of the scene, for clouds and glows that have no fine detail.
 * Whatever is painted on it must give its colour already multiplied by its cover, and the cover as alpha.
 */
export class Layer {
  readonly program: Program
  private picture?: Target

  constructor(private device: Device) {
    this.program = device.program(SCREEN, JOIN)
  }

  /** Paints on the small picture. This comes before anything is drawn on the scene, so that the scene is drawn in one go. */
  paint(frame: Frame, paint: () => void) {
    const { device } = this
    const { gl } = device
    const { output } = frame
    const width = Math.max(2, Math.ceil(output.width / 2))
    const height = Math.max(2, Math.ceil(output.height / 2))
    let picture = this.picture
    if (!picture || picture.width !== width || picture.height !== height) {
      picture?.dispose()
      picture = this.picture = device.target(width, height, true)
    }
    gl.bindFramebuffer(gl.FRAMEBUFFER, picture.frame)
    gl.viewport(0, 0, width, height)
    gl.disable(gl.BLEND)
    gl.disable(gl.DEPTH_TEST)
    gl.clearColor(0, 0, 0, 0)
    gl.clear(gl.COLOR_BUFFER_BIT)
    paint()
    gl.bindFramebuffer(gl.FRAMEBUFFER, output.frame)
    gl.viewport(0, 0, output.width, output.height)
  }

  /** Lays the small picture over the scene. */
  lay() {
    const { device, picture } = this
    const { gl } = device
    if (!picture) return
    gl.enable(gl.BLEND)
    gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA)
    this.program.use().texture("uImage", 0, picture.texture)
    device.fill()
    gl.disable(gl.BLEND)
  }

  release() {
    this.picture?.dispose()
    this.picture = undefined
  }
}
