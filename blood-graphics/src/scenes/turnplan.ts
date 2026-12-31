/** The machine that makes a shaft: its sizes, its tools and every move, in mm, degrees and seconds. x runs along the spindles from the jaws of the left one, y points up and z towards the viewer. */
export type Point = [x: number, y: number, z: number]
type Limit = { v: number; a: number; j: number }

/** Where the finished front face stands. */
export const FACE = 110
export const BAR = { radius: 22, front: -1.5, back: 140 }
/** From the point the head tilts about to the end of its spindle. */
export const GAUGE = 70
export const HEAD = { rear: 60, half: 55 }
export const TRAVEL = { x: [-60, 420], y: [0, 300], z: [-70, 70], tilt: [-100, 100], right: [40, 350] }
export const LIMIT = {
  x: { v: 500, a: 5000, j: 100000 }, y: { v: 500, a: 5000, j: 100000 }, z: { v: 350, a: 4000, j: 80000 },
  tilt: { v: 180, a: 900, j: 18000 }, turn: { v: 1200, a: 6000, j: 120000 }, right: { v: 400, a: 3000, j: 60000 },
}
const FEED = { a: 2000, j: 40000 }
/** `side` is how far the cutting corner lies beside the axis of the tool, and `place` its fork in the disc. */
export type Tool = { name: string; long: number; radius: number; slim: number; side: number; place: number; teeth: number; wide: number }
export const [TURN, GROOVE, THREAD, DRILL, MILL, SMALL] = [0, 1, 2, 3, 4, 5]
export const TOOLS: Tool[] = [
  { name: "Turning tool", long: 80, radius: 12, slim: 16, side: 14, place: 0, teeth: 0, wide: 0 },
  { name: "Grooving blade", long: 85, radius: 12, slim: 30, side: 0, place: 2, teeth: 0, wide: 3 },
  { name: "Threading tool", long: 80, radius: 12, slim: 16, side: 14, place: 3, teeth: 0, wide: 0 },
  { name: "10 mm drill", long: 85, radius: 5, slim: 0, side: 0, place: 4, teeth: 2, wide: 10 },
  { name: "10 mm milling tool", long: 70, radius: 5, slim: 0, side: 0, place: 5, teeth: 3, wide: 10 },
  { name: "4 mm drill", long: 65, radius: 2, slim: 0, side: 0, place: 6, teeth: 2, wide: 4 },
]
/** Jaw face of the right spindle when it waits and when it takes the part. */
export const FAR = 350
/** The front face of the part lies this far inside the right jaws. */
export const INSIDE = 43.5
export const NEAR = FACE - INSIDE
/** The place under the lowest fork of the tool disc. */
export const POCKET = { x: -35, y: 195, z: -20, slide: 48, pull: 40 }
export const DISC = { y: 300, z: -20, radius: 105 }
export const PARK: Point = [150, 240, 0]
const SAFE = 240
/** Distance along the axis that the thread moves for each turn. */
export const PITCH = 2
export const CUTS = { rough: 0.3, smooth: 0.1, groove: 0.08, drill: 0.15, tooth: 0.05, small: 0.08, back: 0.12 }

const radians = (degrees: number) => (degrees * Math.PI) / 180
/** Along the tool for a tilt. A positive tilt points the tool at the left spindle. */
export const along = (tilt: number): Point => [-Math.sin(radians(tilt)), -Math.cos(radians(tilt)), 0]
export const across = (tilt: number): Point => [Math.cos(radians(tilt)), -Math.sin(radians(tilt)), 0]
const move = (from: Point, a: Point, much: number, b: Point, more: number) => from.map((value, k) => value + a[k] * much + b[k] * more) as Point
export const pivotOf = (tip: Point, tilt: number, tool: Tool) => move(tip, along(tilt), -(GAUGE + tool.long), across(tilt), tool.side)
export const tipOf = (pivot: Point, tilt: number, tool: Tool) => move(pivot, along(tilt), GAUGE + tool.long, across(tilt), -tool.side)

/** The parts of a move that starts and ends at rest, with limits on its speed, its acceleration and how fast that changes. */
function shape(far: number, { v, a, j }: Limit) {
  const ramp = a / j
  const reach = (peak: number) => {
    const rise = Math.min(ramp, Math.sqrt(peak / j))
    return peak * (rise + peak / (j * rise))
  }
  let top = v
  if (reach(top) > far) {
    let [low, high] = [0, top]
    for (let i = 0; i < 50; i++) {
      const middle = (low + high) / 2
      if (reach(middle) > far) high = middle
      else low = middle
    }
    top = low
  }
  const jerk = Math.min(ramp, Math.sqrt(top / j))
  const steady = top / (j * jerk) - jerk
  return { top, jerk, steady, rise: 2 * jerk + steady, half: reach(top) / 2, cruise: (far - reach(top)) / top }
}
/** Seconds that a move over `far` takes, and its share done at a time. */
export function glide(far: number, limit: Limit) {
  far = Math.abs(far)
  if (far < 1e-9) return { time: 0, at: () => 1 }
  const { top, jerk, steady, rise, half, cruise } = shape(far, limit)
  const { j } = limit
  const time = 2 * rise + cruise
  const start = (t: number) => {
    if (t < jerk) return (j * t ** 3) / 6
    if (t < jerk + steady) return (j * jerk ** 3) / 6 + ((j * jerk * jerk) / 2) * (t - jerk) + (j * jerk * (t - jerk) ** 2) / 2
    const left = rise - t
    return half - (top * left - (j * left ** 3) / 6)
  }
  const at = (t: number) => {
    if (t <= 0) return 0
    if (t >= time) return 1
    return (t < rise ? start(t) : t < rise + cruise ? half + top * (t - rise) : far - start(time - t)) / far
  }
  return { time, at }
}

export type Pose = { pivot: Point; tilt: number }
/** What a move does to the metal. */
export type Work =
  | { kind: "turn"; tool: number; finish: number }
  | { kind: "thread"; deep: number }
  | { kind: "slot" | "drill"; turn: number; radius: number; cone: number; back?: boolean }
export type Move = {
  step: number
  tool: number
  time: number
  /** How many times faster than real it is shown. */
  rate: number
  pose: (t: number) => Pose
  right: (t: number) => number
  /** Angle that the left and the right spindle hold, or null while they run. */
  left: number | null
  back: number | null
  /** Cutting speed as a share of the turning speed, and the feed for each turn or tooth. */
  work?: Work
  feed: number
  share: number
  note: string
  /** The tool disc turns during this move. */
  disc?: boolean
  changing?: boolean
  grip?: boolean
  parted?: boolean
  /** Ends in a crash when the tool reaches this share of the move. */
  crash?: number
}

export const STEPS = [
  { name: "Shape", title: "Shaping the bar", rate: 4.5 },
  { name: "Smooth", title: "Smoothing", rate: 4.5 },
  { name: "Thread", title: "Cutting the thread", rate: 2.5 },
  { name: "Drill", title: "Drilling the middle", rate: 2.5 },
  { name: "Flats", title: "Milling flat sides", rate: 2.5 },
  { name: "Angled", title: "Drilling at an angle", rate: 2 },
  { name: "Swap", title: "Changing sides", rate: 2.5 },
  { name: "Back", title: "Finishing the back", rate: 2.5 },
]
export const [NONE, LOW, SHORT, LOOSE] = [0, 1, 2, 3]

/** Path of the corner of a turning tool for a wanted outline, so that its round nose just touches every line. */
export function compensated(outline: [number, number][], nose = 0.8) {
  const lines = outline.slice(1).map((b, i) => {
    const a = outline[i]
    const size = Math.hypot(b[0] - a[0], b[1] - a[1])
    const n = [-(b[1] - a[1]) / size, (b[0] - a[0]) / size]
    return [[a[0] + n[0] * nose, a[1] + n[1] * nose], [b[0] + n[0] * nose, b[1] + n[1] * nose]]
  })
  const centres = [lines[0][0]]
  for (let i = 1; i < lines.length; i++) {
    const [[p, a], [q, b]] = [lines[i - 1], lines[i]]
    const [u, v] = [[a[0] - p[0], a[1] - p[1]], [b[0] - q[0], b[1] - q[1]]]
    const t = ((q[0] - p[0]) * v[1] - (q[1] - p[1]) * v[0]) / (u[0] * v[1] - u[1] * v[0])
    centres.push([p[0] + u[0] * t, p[1] + u[1] * t])
  }
  centres.push(lines[lines.length - 1][1])
  return centres.map(([s, y]) => [s + nose, y - nose] as [number, number])
}

const SPEED = 300
/** Turns each second for a share of the turning speed at a radius in mm, for aluminium. */
const turns = (share: number, radius: number, most: number) => Math.min(most, (SPEED * share * 1000) / (2 * Math.PI * Math.max(radius, 1))) / 60

/** Lists every move of the eight steps. A mistake ends the list in a crash. */
export function plan(mistake = NONE): Move[] {
  const moves: Move[] = []
  let [pivot, tilt, right, tool, step, changes] = [PARK, 0, FAR, TURN, 0, 0]
  let left: number | null = null
  let back: number | null = 0
  let changing = false
  const push = (time: number, more: Partial<Move> = {}) => {
    const [p, b, w] = [pivot, tilt, right]
    const later = changing && changes > 1 ? 1.6 : 1
    moves.push({ step, tool, time, rate: more.work ? STEPS[step].rate : later, pose: () => ({ pivot: p, tilt: b }), right: () => w, left, back, feed: 0, share: 0, note: "", changing, ...more })
    return moves[moves.length - 1]
  }
  const joints = (goal: Point, lean = tilt, more: Partial<Move> = {}) => {
    const [from, start] = [pivot, tilt]
    const all = [glide(goal[0] - from[0], LIMIT.x), glide(goal[1] - from[1], LIMIT.y), glide(goal[2] - from[2], LIMIT.z), glide(lean - start, LIMIT.tilt)]
    const { time, at } = all.reduce((slow, one) => (one.time > slow.time ? one : slow))
    if (time > 0) push(time, {
      pose: (t) => {
        const s = at(t)
        return { pivot: from.map((value, k) => value + (goal[k] - value) * s) as Point, tilt: start + (lean - start) * s }
      }, ...more,
    })
    pivot = goal
    tilt = lean
  }
  const rapid = (tip: Point, more: Partial<Move> = {}) => joints(pivotOf(tip, tilt, TOOLS[tool]), tilt, more)
  /** A straight line of the tip at a speed in mm/s. */
  const line = (to: Point, speed: number, more: Partial<Move> = {}) => {
    const [from, lean, with_] = [tipOf(pivot, tilt, TOOLS[tool]), tilt, TOOLS[tool]]
    const { time, at } = glide(Math.hypot(...to.map((value, k) => value - from[k])), { v: speed, ...FEED })
    push(time, { pose: (t) => ({ pivot: pivotOf(from.map((value, k) => value + (to[k] - value) * at(t)) as Point, lean, with_), tilt: lean }), ...more })
    pivot = pivotOf(to, lean, with_)
  }
  /** Tilts the head while the tip of the tool stays where it is. */
  const swing = (lean: number) => {
    const [tip, start, with_] = [tipOf(pivot, tilt, TOOLS[tool]), tilt, TOOLS[tool]]
    const { time, at } = glide(lean - start, { v: 120, a: 540, j: 10800 })
    const pose = (t: number) => {
      const b = start + (lean - start) * at(t)
      return { pivot: pivotOf(tip, b, with_), tilt: b }
    }
    push(time, { pose })
    pivot = pivotOf(tip, lean, with_)
    tilt = lean
  }
  const slide = (to: number, more: Partial<Move> = {}) => {
    const from = right
    const { time, at } = glide(to - from, LIMIT.right)
    push(time, { right: (t) => from + (to - from) * at(t), ...more })
    right = to
  }
  const lift = () => joints([pivot[0], SAFE, pivot[2]])
  /** Up to a safe height, across while tilting, then down. */
  const go = (tip: Point, lean = 0, more: Partial<Move> = {}) => {
    const goal = pivotOf(tip, lean, TOOLS[tool])
    if (goal[1] < SAFE) {
      lift()
      joints([goal[0], SAFE, goal[2]], lean)
    }
    joints(goal, lean, more)
  }
  const change = (next: number) => {
    const { x, y, z, slide: far, pull } = POCKET
    const at = x + GAUGE
    changing = true
    changes++
    lift()
    joints([150, SAFE, z], 90)
    joints([150, y - far, z], 90, { disc: true })
    joints([at, y - far, z])
    joints([at, y, z])
    push(0.15)
    joints([at + pull, y, z])
    push(0.45, { disc: true, note: TOOLS[next].name })
    tool = next
    joints([at, y, z])
    push(0.15)
    joints([at, y - far, z])
    joints([150, y - far, z])
    changing = false
  }
  const at = (s: number, r: number, z = 0): Point => [FACE - s, r, z]
  const cut = (share: number, feed: number, note: string, finish = feed): Partial<Move> => ({ work: { kind: "turn", tool: tool === GROOVE ? 1 : tilt < -80 ? 2 : 0, finish }, share, feed, note })
  const begin = (n: number) => { step = n }

  begin(0)
  push(1)
  if (mistake === LOW) {
    joints([pivotOf(at(6, 12), 0, TOOLS[tool])[0], SAFE, 0])
    const goal = at(6, 12)
    const from = tipOf(pivot, 0, TOOLS[tool])[1]
    rapid(goal, { crash: (from - 21.2) / (from - 12), note: "low" })
    return moves
  }
  go(at(0, 25))
  line(at(0, -0.6), CUTS.rough * 0.85 * turns(1, 12, 4000), cut(1, 0.25, "Facing the end"))
  rapid(at(-2, 1))
  rapid(at(-2, 23))
  for (const [r, end] of [[21.4, 77], [18.7, 46.2], [16.4, 44.3], [14.4, 23.8], [12.4, 23.8]]) {
    rapid(at(-2, r))
    line(at(end, r), CUTS.rough * turns(1, r, 4000), cut(1, CUTS.rough, "Taking off thick layers"))
    line(at(end - 0.6, r + 1.2), 20)
    rapid(at(-2, r + 1.2))
  }
  begin(1)
  const outline: [number, number][] = [[-1.2, 8.8], [0, 10], [2, 12], [24, 12], [24, 15], [25, 16], [44, 16], [49, 21], [77, 21]]
  const path = compensated(outline)
  rapid(at(...path[0]))
  path.slice(1).forEach((to, i) => line(at(...to), CUTS.smooth * turns(1.25, outline[i + 1][1], 4000), cut(1.25, CUTS.smooth, "One thin pass")))
  rapid(at(77.8, 26))
  begin(2)
  change(GROOVE)
  go(at(23, 26))
  for (const [s, r] of [[22.5, 10], [21.5, 10], [66.5, 18.5]]) {
    const clear = s < 30 ? 17 : 22
    rapid(at(s, 26))
    rapid(at(s, clear))
    line(at(s, r), CUTS.groove * turns(0.6, 14, 4000), cut(0.6, CUTS.groove, "Cutting a groove"))
    push(0.1)
    line(at(s, clear), 30)
    rapid(at(s, 26))
  }
  change(THREAD)
  go(at(21.4, 19))
  rapid(at(21.4, 14))
  for (const deep of [0.5, 0.95, 1.23]) {
    rapid(at(21.4, 12 - deep))
    line(at(-4, 12 - deep), (PITCH * 1000) / 60, { work: { kind: "thread", deep }, rate: 0.5, share: 0.25, feed: PITCH, note: `${PITCH} mm along for each turn` })
    rapid(at(-4, 18))
    rapid(at(21.4, 18))
  }
  begin(3)
  left = 0
  change(DRILL)
  if (mistake === SHORT) {
    const goal = pivotOf(at(3, 0), 90, TOOLS[tool])
    lift()
    joints([goal[0] + 11, SAFE, 0], 90)
    joints([goal[0] + 11, goal[1], 0])
    rapid(at(3, 0), { crash: 8 / 11, note: "short" })
    return moves
  }
  go(at(-8, 0), 90)
  line(at(22, 0), CUTS.drill * turns(0.3, 5, 12000), { work: { kind: "drill", turn: 0, radius: 5, cone: 0.6 }, share: 0.3, feed: CUTS.drill, note: "The part stands still, the drill turns" })
  line(at(-8, 0), 60)
  begin(4)
  change(MILL)
  go(at(57, 26, -24))
  for (const quarter of [0, 1, 2, 3]) {
    left = quarter * 90
    push(0.42)
    rapid(at(57, 18, quarter % 2 ? 24 : -24))
    line(at(57, 18, quarter % 2 ? -24 : 24), CUTS.tooth * 3 * turns(1, 5, 12000), { work: { kind: "slot", turn: left, radius: 5, cone: 0 }, share: 1, feed: CUTS.tooth, note: `Flat side ${quarter + 1} of 4` })
  }
  rapid(at(57, 26, -24))
  left = 405
  push(0.42)
  rapid(at(31, 26))
  rapid(at(31, 17))
  line(at(31, 11), 6, { work: { kind: "drill", turn: left, radius: 5, cone: 0 }, share: 1, feed: 0.02, note: "A slot for the key that locks a wheel" })
  line(at(37, 11), 0.04 * 3 * turns(1, 5, 12000), { work: { kind: "slot", turn: left, radius: 5, cone: 0 }, share: 1, feed: 0.04, note: "A slot for the key that locks a wheel" })
  line(at(37, 17), 40)
  begin(5)
  change(SMALL)
  const inwards = along(45)
  const [start, deep] = [-4, 12].map((far) => at(46.5, 18.5).map((value, k) => value + inwards[k] * far) as Point)
  left = 495
  push(0.42)
  go(start)
  swing(45)
  for (const angle of [495, 675]) {
    if (left !== angle) {
      left = angle
      push(0.5)
    }
    line(deep, CUTS.small * turns(0.3, 2, 12000), { work: { kind: "drill", turn: angle, radius: 2, cone: 0.6 }, share: 0.3, feed: CUTS.small, note: "The whole head leans over" })
    line(start, 60)
  }
  begin(6)
  left = back = null
  change(GROOVE)
  lift()
  if (mistake === LOOSE) back = 0
  push(1)
  slide(NEAR)
  const grip = push(0.3, { grip: true, note: "The right spindle spins along and takes hold" })
  if (mistake === LOOSE) {
    grip.crash = 0.9
    grip.note = "loose"
    return moves
  }
  go(at(74.5, 26))
  rapid(at(74.5, 22.6))
  line(at(74.5, -0.2), CUTS.groove * turns(0.6, 12, 3000), cut(0.6, CUTS.groove, "Cutting the part free"))
  push(0.15, { parted: true })
  slide(FAR, { rate: 0.6, note: "The part is free" })
  line(at(74.5, 26), 60)
  begin(7)
  change(TURN)
  const behind = FAR - (72 - INSIDE)
  go([behind - 1, 24, 0], -90)
  rapid([behind, 24, 0])
  line([behind, -0.6, 0], CUTS.back * turns(1, 11, 4000), cut(1, CUTS.back, "Facing the other end"))
  rapid([behind - 3, -0.6, 0])
  back = 0
  change(SMALL)
  go([behind - 6, 13, 0], -90)
  for (const quarter of [0, 1, 2, 3]) {
    back = quarter * 90
    push(quarter ? 0.42 : 0.1)
    line([behind + 8, 13, 0], CUTS.small * turns(0.3, 2, 12000), { work: { kind: "drill", turn: back, radius: 2, cone: 0.6, back: true }, share: 0.3, feed: CUTS.small, note: `Screw hole ${quarter + 1} of 4` })
    line([behind - 6, 13, 0], 60)
  }
  lift()
  back = null
  joints(PARK, 0)
  push(3, { note: "Finished" })
  return moves
}

/** Where a step begins in the list. */
export const starts = (moves: Move[]) => STEPS.map((_, n) => moves.findIndex((one) => one.step === n))
