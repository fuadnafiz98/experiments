import type { Device, Program } from "../engine/gl"
import type { Vec3 } from "../engine/math"
import { indexed, type Model } from "./parts"

/** Keeps the models of a scene on the graphics device. */
export class Shop {
  private models = new Map<string, { stream: ReturnType<Device["stream"]>; count: number }>()

  constructor(private device: Device) {}

  put(program: Program, name: string, make: () => Model, place: Vec3, turn = 0) {
    program.use({ uPlace: place, uTurn: turn, uShow: 0 })
    this.draw(name, make)
  }

  /** Draws a model with a frame, for programs made from FRAME_VERTEX. */
  set(program: Program, name: string, make: () => Model, frame: Float32Array) {
    program.use({ uFrame: frame, uShow: 0 })
    this.draw(name, make)
  }

  private draw(name: string, make: () => Model) {
    const { gl } = this.device
    let model = this.models.get(name)
    if (!model) {
      const { corners, order } = indexed(make())
      model = { stream: this.device.stream([3, 3, 3]), count: order.length }
      model.stream.write(corners, true)
      model.stream.index(order)
      this.models.set(name, model)
    }
    model.stream.bind()
    gl.drawElements(gl.TRIANGLES, model.count, gl.UNSIGNED_INT, 0)
  }
}
