import { clamp, cross, multiply, normalize, perspective, viewFrom, type Vec3 } from "./math"

export type Orbit = {
  yaw: number
  pitch: number
  distance: number
  nearest: number
  farthest: number
  low: number
  high: number
  drift: number
  fov: number
  spread?: number
  target?: Vec3
}

export class Camera {
  eye: Vec3 = [0, 0, 1]
  right: Vec3 = [1, 0, 0]
  up: Vec3 = [0, 1, 0]
  back: Vec3 = [0, 0, 1]
  view = new Float32Array(16)
  projection = new Float32Array(16)
  matrix = new Float32Array(16)
  tangent = 1
  aspect = 1
  distance = 1
  shift = [0, 0]
  /** Shares of the height that the interface covers at the top and at the bottom. */
  inset = [0, 0]
  private cover = [0, 0]
  private orbit!: Orbit
  private yaw = 0
  private pitch = 0
  private zoom = 1
  private wantedZoom = 1
  private spinX = 0
  private spinY = 0
  private held = false

  reset(orbit: Orbit) {
    this.orbit = orbit
    this.yaw = orbit.yaw
    this.pitch = orbit.pitch
    this.zoom = 1.25
    this.wantedZoom = 1
    this.spinX = this.spinY = 0
  }

  hold(held: boolean) {
    this.held = held
  }

  drag(dx: number, dy: number) {
    this.spinX = -dx * 3.2
    this.spinY = dy * 3.2
    this.turn(this.spinX, this.spinY)
  }

  scale(amount: number) {
    const { distance, nearest, farthest } = this.orbit
    this.wantedZoom = clamp(this.wantedZoom * amount, nearest / distance, farthest / distance)
  }

  private turn(x: number, y: number) {
    this.yaw += x
    this.pitch = clamp(this.pitch + y, this.orbit.low, this.orbit.high)
  }

  update(dt: number, aspect: number, drifting: boolean) {
    const { orbit } = this
    if (this.held) {
      this.spinX *= Math.exp(-dt * 24)
      this.spinY *= Math.exp(-dt * 24)
    } else {
      this.turn(this.spinX * dt * 60, this.spinY * dt * 60)
      this.spinX *= Math.exp(-dt * 5)
      this.spinY *= Math.exp(-dt * 5)
      if (drifting) this.yaw += orbit.drift * dt
    }
    for (const i of [0, 1]) this.cover[i] += (this.inset[i] - this.cover[i]) * (1 - Math.exp(-dt * 8))
    const [over, under] = this.cover
    this.shift = [0, over - under]
    this.zoom += (this.wantedZoom - this.zoom) * (1 - Math.exp(-dt * 6))
    this.aspect = aspect
    this.tangent = Math.tan(orbit.fov / 2)
    this.distance = orbit.distance * this.zoom * Math.max(1, (orbit.spread ?? 1.25) / aspect, 1 / Math.max(0.4, 1 - over - under))
    const cp = Math.cos(this.pitch)
    this.back = [Math.sin(this.yaw) * cp, Math.sin(this.pitch), Math.cos(this.yaw) * cp]
    this.right = normalize(cross([0, 1, 0], this.back))
    this.up = cross(this.back, this.right)
    const target = orbit.target ?? [0, 0, 0]
    this.eye = [
      target[0] + this.back[0] * this.distance,
      target[1] + this.back[1] * this.distance,
      target[2] + this.back[2] * this.distance,
    ]
    this.view = viewFrom(this.right, this.up, this.back, this.eye)
    this.projection = perspective(this.tangent, aspect, this.distance * 0.05, this.distance * 6)
    this.projection[8] = this.shift[0]
    this.projection[9] = this.shift[1]
    this.matrix = multiply(this.projection, this.view)
  }

  ray(x: number, y: number): Vec3 {
    const sx = (x + this.shift[0]) * this.tangent * this.aspect
    const sy = (y + this.shift[1]) * this.tangent
    return normalize([
      this.right[0] * sx + this.up[0] * sy - this.back[0],
      this.right[1] * sx + this.up[1] * sy - this.back[1],
      this.right[2] * sx + this.up[2] * sy - this.back[2],
    ])
  }
}
