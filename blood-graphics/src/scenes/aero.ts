import type { Block, Kernel } from "../engine/kernel"

export const PLACES = 24
export const ANGLES = 41
const LOWEST = -10
const EDGES = PLACES + 1
const BACK = 72
export const MAIN = 64
export const PANELS = 104
/** Length of the wing from the wall to its tip. All lengths count in lengths of the section at the wall. */
export const SPAN = 2
/** Share of the span that has a flap. */
export const FLAPPED = 0.66
/** Length of the main body and of the flap, and where the flap turns. */
export const BODY = 0.76
export const FLAP = 0.3
export const HINGE: [number, number] = [0.86, -0.02]
/** The wing turns around this place. */
export const PIVOT = 0.41
/** Speed of sound in m/s, stickiness of air in m²/s, and the length of the section at the wall in m. */
const SOUND = 340
const STICKY = 1.46e-5
const CHORD = 0.3
/** Radius of the core of the vortices. */
const CORE = 0.055

const RAD = Math.PI / 180

/** Front edge of the wing at a share of the span. The tip sweeps back. */
export const front = (share: number) => 0.84 * share + 0.24 * Math.max(0, (share - 0.62) / 0.38) ** 2
/** Length of the section at a share of the span. */
export const chord = (share: number) => 1 - 0.7 * share - 0.1 * Math.max(0, (share - 0.62) / 0.38) ** 2

/** Upper and lower side of a section of the NACA four digit family with a closed back edge, at a share of its length. */
export function sides(at: number, camber: number, thick: number): [number, number, number] {
  const half = 5 * thick * (0.2969 * Math.sqrt(at) - 0.126 * at - 0.3516 * at ** 2 + 0.2843 * at ** 3 - 0.1036 * at ** 4)
  const middle = at < 0.4 ? (camber / 0.16) * (0.8 * at - at * at) : (camber / 0.36) * (0.2 + 0.8 * at - at * at)
  return [middle + half, middle - half, middle]
}

/** Corners around a section, from the back edge along the lower side and back along the upper side. */
export function around(count: number, camber: number, thick: number) {
  return Array.from({ length: count + 1 }, (_, i): [number, number] => {
    const at = 0.5 + 0.5 * Math.cos((i / count) * Math.PI * 2)
    const [up, down] = sides(at, camber, thick)
    return [at, i < count / 2 ? down : up]
  })
}

export const MAIN_SHAPE = [0.05, 0.3] as const
export const FLAP_SHAPE = [0.02, 0.22] as const
export const mainOutline = () => around(MAIN, ...MAIN_SHAPE).map(([x, z]): [number, number] => [x * BODY, z * BODY])
/** The flap when it lies straight behind the wing, with the tube of its hinge at the origin. */
export const flapOutline = () => around(PANELS - MAIN, ...FLAP_SHAPE).map(([x, z]): [number, number] => [x * FLAP - 0.03, z * FLAP])

/** A place on the flap after it has turned down by an angle in degrees. */
export const lowered = ([x, z]: [number, number], degrees: number): [number, number] => {
  const [c, s] = [Math.cos(degrees * RAD), Math.sin(degrees * RAD)]
  return [HINGE[0] + x * c + z * s, HINGE[1] - x * s + z * c]
}

export type Design = { angle: number; flap: number; twist: number; mach: number }
export type Result = { lift: number; friction: number; trailing: number; shock: number; torn: number; drag: number; ratio: number }

/** Works out the air around the wing. */
export class Aero {
  near: Block
  outer: Block
  air: Block
  private nearTable: Block
  private outerTable: Block
  private corners: Block
  private matrix: Block
  private plan: Block
  private shape: Block
  private starts: Block
  private wake: Block
  private whole: Block
  private place: Block
  private path: Block
  private kernel: Kernel
  private flap = NaN
  private reynolds = NaN

  constructor(kernel: Kernel, steps = 130) {
    this.kernel = kernel
    this.near = kernel.reserve(1148)
    this.outer = kernel.reserve(1148)
    this.nearTable = kernel.reserve(ANGLES * 5)
    this.outerTable = kernel.reserve(ANGLES * 5)
    this.corners = kernel.reserve(212)
    this.matrix = kernel.reserve(106 * 108)
    this.plan = kernel.reserve(PLACES * 6)
    this.shape = kernel.reserve(EDGES * 4 + 2)
    this.starts = kernel.reserve(EDGES * 3)
    this.air = kernel.reserve(PLACES * 7)
    this.wake = kernel.reserve(BACK * EDGES * 2 + EDGES)
    this.whole = kernel.reserve(5)
    this.place = kernel.reserve(3)
    this.path = kernel.reserve(steps * 4)
    this.section(0, this.outer, 0)
  }

  /** Shares of the span at the edges between the places, closer together at the tip. */
  static edge = (i: number) => Math.sin((i / PLACES) * Math.PI * 0.5)

  private section(flap: number, into: Block, both: number) {
    const corners = [...mainOutline(), ...flapOutline().map((p) => lowered(p, flap))].flat()
    this.kernel.floats(this.corners).set(corners)
    this.kernel.call("wing_solve", this.corners, both, into, this.matrix)
  }

  reynoldsOf(mach: number) {
    return (mach * SOUND * CHORD) / STICKY
  }

  solve({ angle, flap, twist, mach }: Design): Result {
    const { kernel } = this
    const reynolds = this.reynoldsOf(mach)
    const again = flap !== this.flap
    if (again) this.section(flap, this.near, 1)
    if (again || reynolds !== this.reynolds) kernel.call("wing_polar", this.near, 1, reynolds, flap * RAD, this.nearTable)
    if (reynolds !== this.reynolds) kernel.call("wing_polar", this.outer, 0, reynolds, 0, this.outerTable)
    this.flap = flap
    this.reynolds = reynolds
    const plan = kernel.floats(this.plan)
    for (let i = 0; i < PLACES; i++) {
      const [low, high] = [Aero.edge(i), Aero.edge(i + 1)]
      const share = (low + high) / 2
      const lean = Math.atan2(front(high) + chord(high) / 4 - front(low) - chord(low) / 4, (high - low) * SPAN)
      plan.set([share * SPAN, (high - low) * SPAN, chord(share), Math.cos(lean), share < FLAPPED ? 1 : 0, twist * RAD * share], i * 6)
    }
    kernel.call("wing_load", this.nearTable, this.outerTable, this.plan, angle * RAD, mach, this.air, this.whole)
    const [lift, friction, trailing, shock, torn] = kernel.floats(this.whole)
    const drag = friction + trailing + shock
    return { lift, friction, trailing, shock, torn, drag, ratio: lift / drag }
  }

  /** Rolls up the wake. This comes before `follow`. */
  roll({ angle, twist }: Design) {
    const { kernel } = this
    const [starts, shape] = [kernel.floats(this.starts), kernel.floats(this.shape)]
    for (let e = 0; e < EDGES; e++) {
      const share = Aero.edge(e)
      const turn = (angle + twist * share) * RAD
      const back = front(share) + chord(share) * (share < FLAPPED ? 1 : BODY) - PIVOT
      starts.set([share * SPAN, -back * Math.sin(turn), PIVOT + back * Math.cos(turn)], e * 3)
      shape.set([share * SPAN, front(share), chord(share), twist * RAD * share], e * 4)
    }
    shape[EDGES * 4] = 0
    shape[EDGES * 4 + 1] = FLAPPED * SPAN
    kernel.call("wing_roll", this.plan, this.air, this.starts, CORE, this.wake)
  }

  /** The way of the wind from a place, with four values per step: the place and how torn the air is. */
  follow(place: number[], step: number, { angle }: Design) {
    this.kernel.floats(this.place).set(place)
    this.kernel.call("wing_follow", this.near, this.outer, this.shape, this.air, this.starts, this.wake, this.place, angle * RAD, PIVOT, step, CORE, this.path)
    return this.kernel.floats(this.path)
  }

  /** Pressure on every panel at a place of the wing: 1 where the air stands still and below 0 where it is fast. */
  pressure(place: number) {
    const flapped = this.kernel.floats(this.plan)[place * 6 + 4] > 0.5
    const section = this.kernel.floats(flapped ? this.near : this.outer)
    const wind = this.kernel.floats(this.air)[place * 7 + 1]
    return Float32Array.from({ length: flapped ? PANELS : MAIN }, (_, i) => 1 - (section[936 + i] * Math.cos(wind) + section[936 + PANELS + i] * Math.sin(wind)) ** 2)
  }

  /** Seven values for every place along the span, as `wing_load` gives them. */
  forces() {
    return this.kernel.floats(this.air)
  }

  /** Lift, drag and holds of a section for each degree from -10. */
  table(flapped: boolean) {
    return this.kernel.floats(flapped ? this.nearTable : this.outerTable)
  }

  static angle = (row: number) => row + LOWEST
}

const LIMITS = { angle: [-2, 16], flap: [0, 45], twist: [-8, 4] } as const
const WAYS = ["angle", "flap", "twist"] as const
const SCALE = { angle: 1, flap: 3, twist: 1 }

/** Looks for the shape with the most lift for its drag. Every round tries small changes and walks uphill. */
export class Search {
  round = 0
  history: number[] = []
  done = false
  design: Design
  private aero: Aero
  private pace = 0.9
  private speed = { angle: 0, flap: 0, twist: 0 }

  constructor(aero: Aero, design: Design) {
    this.aero = aero
    this.design = design
    this.history.push(0, aero.solve(design).ratio)
  }

  /** Tries one shape at a time, so that the work fits between two frames. */
  *walk() {
    const { aero } = this
    while (!this.done) {
      const { design } = this
      const slope = { angle: 0, flap: 0, twist: 0 }
      for (const way of WAYS) {
        const by = 0.15 * SCALE[way]
        const [low, high] = LIMITS[way]
        slope[way] = aero.solve({ ...design, [way]: Math.min(high, design[way] + by) }).ratio
        yield
        slope[way] -= aero.solve({ ...design, [way]: Math.max(low, design[way] - by) }).ratio
        yield
      }
      const size = Math.hypot(...WAYS.map((way) => slope[way])) || 1
      const before = this.history[this.history.length - 1]
      const next = { ...design }
      for (const way of WAYS) {
        this.speed[way] = this.speed[way] * 0.55 + (slope[way] / size) * 0.45
        next[way] = Math.min(LIMITS[way][1], Math.max(LIMITS[way][0], design[way] + this.speed[way] * SCALE[way] * this.pace))
      }
      const { ratio } = aero.solve(next)
      if (ratio < before) {
        this.pace *= 0.65
        for (const way of WAYS) this.speed[way] = 0
      } else this.design = next
      this.round++
      this.history.push(this.round, Math.max(ratio, before))
      this.done = this.pace < 0.04 || this.round >= 80
      yield
    }
  }
}
