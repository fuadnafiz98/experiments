import type { Device, Program } from "../engine/gl"
import type { Vec3 } from "../engine/math"
import { ball, inView } from "./bounds"
import { indexed, type Model } from "./parts"

/** Keeps the models of a scene on the graphics device. */
export class Shop {
  private models = new Map<string, { stream: ReturnType<Device["stream"]>; count: number; ball: number[] }>()
  /** What the camera or the light sees. Models placed with a frame are left out when they lie outside it. */
  sight: Float32Array | null = null

  constructor(private device: Device) {}

  put(program: Program, name: string, make: () => Model, place: Vec3, turn = 0) {
    program.use({ uPlace: place, uTurn: turn, uShow: 0 })
    this.draw(name, make)
  }

  /** Draws a model with a frame, for programs made from FRAME_VERTEX. */
  set(program: Program, name: string, make: () => Model, frame: Float32Array) {
    if (this.sight && !inView(this.sight, frame, this.model(name, make).ball)) return
    program.use({ uFrame: frame, uShow: 0 })
    this.draw(name, make)
  }

  /** Makes a model before it is needed, and says whether it was new. */
  store(name: string, make: () => Model) {
    if (this.models.has(name)) return false
    this.model(name, make)
    return true
  }

  private model(name: string, make: () => Model) {
    let model = this.models.get(name)
    if (!model) {
      const { corners, order } = indexed(make())
      model = { stream: this.device.stream([3, 3, 3]), count: order.length, ball: ball(corners) }
      model.stream.write(corners, true)
      model.stream.index(order)
      this.models.set(name, model)
    }
    return model
  }

  private draw(name: string, make: () => Model) {
    const { gl } = this.device
    const model = this.model(name, make)
    model.stream.bind()
    gl.drawElements(gl.TRIANGLES, model.count, gl.UNSIGNED_INT, 0)
  }
}
