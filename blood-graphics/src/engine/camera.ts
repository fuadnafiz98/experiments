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

/** Where a scene wants to be seen from. */
export type View = { yaw: number; pitch: number; distance: number; target: Vec3; spread: number }

/** Seconds for which the user keeps a view that a scene wants to change. */
const KEPT = 5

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
  private goal: View | null = null
  private pull = [0, 0, 0, 0, 0, 0, 0]
  private kept = 0

  reset(orbit: Orbit) {
    this.orbit = orbit
    this.yaw = orbit.yaw
    this.pitch = orbit.pitch
    this.zoom = 1.25
    this.wantedZoom = 1
    this.spinX = this.spinY = 0
    this.goal = null
    this.kept = 0
  }

  /** Eases to a view. A drag or a pinch holds it back for a few seconds, unless `now` is set. */
  aim(view: View, now = false) {
    if (now || !this.goal) this.kept = 0
    this.goal = view
  }

  /** Moves everything that belongs to the view like a weight on a damped spring. */
  private lead(dt: number) {
    const { goal, orbit, pull } = this
    this.kept = Math.max(0, this.kept - dt)
    if (!goal || this.kept > 0 || this.held) return void pull.fill(0)
    const target = orbit.target ?? [0, 0, 0]
    const turn = Math.round((this.yaw - goal.yaw) / (Math.PI * 2)) * Math.PI * 2
    const size = orbit.distance * this.zoom
    const now = [this.yaw, this.pitch, Math.log(size), ...target, orbit.spread ?? 1.25]
    const want = [goal.yaw + turn, goal.pitch, Math.log(goal.distance), ...goal.target, goal.spread]
    const stiff = 3.6
    for (let left = Math.min(dt, 0.1); left > 1e-6; left -= 0.008) {
      const h = Math.min(left, 0.008)
      for (let i = 0; i < 7; i++) {
        pull[i] += ((want[i] - now[i]) * stiff * stiff - pull[i] * 2 * stiff) * h
        now[i] += pull[i] * h
      }
    }
    this.yaw = now[0]
    this.pitch = now[1]
    this.zoom = this.wantedZoom = Math.exp(now[2]) / orbit.distance
    orbit.target = [now[3], now[4], now[5]]
    orbit.spread = now[6]
  }

  hold(held: boolean) {
    this.held = held
  }

  drag(dx: number, dy: number) {
    this.kept = KEPT
    this.spinX = -dx * 3.2
    this.spinY = dy * 3.2
    this.turn(this.spinX, this.spinY)
  }

  scale(amount: number) {
    const { distance, nearest, farthest } = this.orbit
    this.kept = KEPT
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
    if (drifting) this.lead(dt)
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
