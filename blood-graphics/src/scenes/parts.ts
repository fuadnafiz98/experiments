/** Models of the machine parts. Each corner has nine values: position, direction, finish and the place on the surface. */
export type Model = number[]

/** Finishes: dark steel, polished steel, knurling, black and yellow stripes, black, thread and yellow paint. */
export const [DARK, BRIGHT, KNURL, STRIPES, BLACK, THREAD, YELLOW] = [0, 1, 2, 3, 4, 5, 6]

/** Width of a yellow and a black stripe together. */
export const PAIR = 2.4

type Corner = [x: number, y: number, round?: number]
type Sample = { x: number; y: number; nx: number; ny: number; along: number }

const unit = (x: number, y: number) => {
  const size = Math.hypot(x, y) || 1
  return [x / size, y / size]
}

/** Follows the corners clockwise and rounds them. The outside is on the left. */
function trace(corners: Corner[], closed: boolean, steps = 4) {
  const out: Sample[] = []
  const count = corners.length
  let along = 0
  const add = (x: number, y: number, n: number[]) => {
    const last = out[out.length - 1]
    if (last) along += Math.hypot(x - last.x, y - last.y)
    const [nx, ny] = unit(n[0], n[1])
    out.push({ x, y, nx, ny, along })
  }
  for (let i = 0; i < count; i++) {
    const [x, y, round = 0] = corners[i]
    const before = corners[(i + count - 1) % count]
    const after = corners[(i + 1) % count]
    const a = unit(x - before[0], y - before[1])
    const b = unit(after[0] - x, after[1] - y)
    const [first, second] = [[-a[1], a[0]], [-b[1], b[0]]]
    if (!closed && i === 0) add(x, y, second)
    else if (!closed && i === count - 1) add(x, y, first)
    else if (!round) {
      add(x, y, first)
      add(x, y, second)
    } else
      for (let k = 0; k <= steps; k++) {
        const t = k / steps
        const [p, q] = [(1 - t) ** 2 * round, t ** 2 * round]
        add(x - a[0] * p + b[0] * q, y - a[1] * p + b[1] * q, [first[0] * (1 - t) + second[0] * t, first[1] * (1 - t) + second[1] * t])
      }
  }
  if (closed) {
    const { x, y, nx, ny } = out[0]
    add(x, y, [nx, ny])
  }
  return out
}

type Point = [x: number, y: number, z: number, nx: number, ny: number, nz: number, u: number, v: number]

const corner = (model: Model, p: Point, finish: number) => model.push(p[0], p[1], p[2], p[3], p[4], p[5], finish, p[6], p[7])

function quad(model: Model, a: Point, b: Point, c: Point, d: Point, finish: number) {
  for (const p of [a, b, c, a, c, d]) corner(model, p, finish)
}

/** Turns an outline of radius and height around the upright axis. */
export function turned(outline: Corner[], finish: number, sides = 72): Model {
  const model: Model = []
  const line = trace(outline, false)
  const widest = Math.max(...outline.map((p) => p[0]))
  const around = finish === STRIPES ? (Math.max(1, Math.round((widest * Math.PI * 2) / PAIR)) * PAIR) / (Math.PI * 2) : widest
  const at = (s: Sample, i: number): Point => {
    const angle = (i / sides) * Math.PI * 2
    const [c, w] = [Math.cos(angle), Math.sin(angle)]
    return [c * s.x, s.y, w * s.x, c * s.nx, s.ny, w * s.nx, angle * around, Math.abs(s.ny) > 0.7 ? s.x : s.y]
  }
  for (let n = 1; n < line.length; n++) {
    const [a, b] = [line[n - 1], line[n]]
    if (a.along === b.along) continue
    for (let i = 0; i < sides; i++) quad(model, at(a, i), at(a, i + 1), at(b, i + 1), at(b, i), finish)
  }
  return model
}

/** Gives an outline a depth of `half` to both sides along z, with rounded edges. `middle` must see the whole outline. */
export function cut(outline: Corner[], half: number, edge: number, finish: number, middle: [number, number] = [0, 0]): Model {
  const model: Model = []
  const line = trace(outline, true)
  const rows = [0, 1, 2, 3].map((k) => (k / 3) * Math.PI * 0.5)
  const at = (s: Sample, turn: number, way: number): Point => {
    const inwards = -edge * (1 - Math.cos(turn))
    const z = way * (half - edge + edge * Math.sin(turn))
    return [s.x + s.nx * inwards, s.y + s.ny * inwards, z, s.nx * Math.cos(turn), s.ny * Math.cos(turn), way * Math.sin(turn), z, s.along]
  }
  for (let n = 1; n < line.length; n++) {
    const [a, b] = [line[n - 1], line[n]]
    quad(model, at(a, 0, -1), at(b, 0, -1), at(b, 0, 1), at(a, 0, 1), finish)
    for (const way of [-1, 1]) {
      for (let k = 1; k < rows.length; k++) quad(model, at(a, rows[k - 1], way), at(b, rows[k - 1], way), at(b, rows[k], way), at(a, rows[k], way), finish)
      const flat = (s: Sample): Point => {
        const p = at(s, Math.PI / 2, way)
        return [p[0], p[1], p[2], 0, 0, way, p[0], p[1]]
      }
      for (const p of [flat(a), flat(b), [middle[0], middle[1], way * half, 0, 0, way, middle[0], middle[1]] as Point]) corner(model, p, finish)
    }
  }
  return model
}

export const block = (x: number, y: number, z: number, edge: number, finish: number) =>
  cut([[-x, y, edge], [x, y, edge], [x, -y, edge], [-x, -y, edge]], z, edge, finish)

/** Lists every different corner once, and the order that draws them. */
export function indexed(model: Model) {
  const all = model.length / 9
  const rounded = new Int32Array(model.length)
  for (let i = 0; i < rounded.length; i++) rounded[i] = Math.round(model[i] * 1e4)
  const slots = new Int32Array(2 ** Math.ceil(Math.log2(all * 2 + 2)))
  const mask = slots.length - 1
  const corners = new Float32Array(model.length)
  const from = new Uint32Array(all)
  const order = new Uint32Array(all)
  let count = 0
  for (let n = 0; n < all; n++) {
    const i = n * 9
    let slot = 17
    for (let k = 0; k < 9; k++) {
      slot = Math.imul(slot ^ rounded[i + k], 0x9e3779b1)
      slot ^= slot >>> 15
    }
    for (slot &= mask; ; slot = (slot + 1) & mask) {
      const at = slots[slot] - 1
      if (at < 0) {
        for (let k = 0; k < 9; k++) corners[count * 9 + k] = model[i + k]
        from[count] = i
        order[n] = count++
        slots[slot] = count
        break
      }
      let same = true
      for (let k = 0; same && k < 9; k++) same = rounded[from[at] + k] === rounded[i + k]
      if (same) {
        order[n] = at
        break
      }
    }
  }
  return { corners: corners.slice(0, count * 9), order }
}

/** Moves a model. `lay` tips its top towards +z (1) or -z (-1), and `flip` mirrors it upside down. */
export function put(model: Model, x: number, y: number, z: number, lay = 0, flip = false): Model {
  const out: Model = new Array(model.length)
  for (let i = 0; i < model.length; i += 9) {
    for (let k = i; k < i + 6; k += 3) {
      const b = flip ? -model[k + 1] : model[k + 1]
      const c = model[k + 2]
      out[k] = model[k]
      out[k + 1] = lay ? -c * lay : b
      out[k + 2] = lay ? b * lay : c
    }
    out[i] += x
    out[i + 1] += y
    out[i + 2] += z
    for (let k = i + 6; k < i + 9; k++) out[k] = model[k]
  }
  return out
}

/** Turns a model around its upright axis. */
export function spun(model: Model, angle: number): Model {
  const [c, s] = [Math.cos(angle), Math.sin(angle)]
  const out = [...model]
  for (let i = 0; i < out.length; i += 9)
    for (const k of [i, i + 3]) [out[k], out[k + 2]] = [model[k] * c - model[k + 2] * s, model[k] * s + model[k + 2] * c]
  return out
}

/** A socket screw that stands on the origin. */
export function screw(size: number): Model {
  const top = size * 0.8
  return [
    ...turned([[size * 0.9, 0.06], [size * 1.35, 0.06], [size * 1.35, 0]], BLACK, 28),
    ...turned([[0, top], [size, top, size * 0.16], [size, 0]], BRIGHT, 28),
    ...turned([[0, top + 0.012], [size * 0.55, top + 0.012]], BLACK, 6),
  ]
}

/** A cutter with grooves that wind around it, with its tip on the origin. A drill has a `point`, the height of its cone as a share of the radius. */
export function cutter(radius: number, long: number, teeth: number, ball: boolean, point = 0): Model {
  const model: Model = []
  const [around, up] = [60, 30]
  const at = (i: number, j: number) => {
    const angle = (i / around) * Math.PI * 2
    const y = (j / up) ** (ball ? 1.6 : 1) * long
    const wave = (((angle * teeth) / (Math.PI * 2) + (y * 0.42 * teeth) / (radius * Math.PI * 2)) % 1 + 1) % 1
    const groove = y < long * 0.72 ? 1 - 0.42 * Math.exp(-(((wave - 0.3) / 0.2) ** 2)) - 0.1 * wave : 1
    const r = groove * (ball && y < radius ? Math.sqrt(Math.max(0, radius ** 2 - (radius - y) ** 2)) : radius)
    return [Math.cos(angle) * r, y, Math.sin(angle) * r]
  }
  const lean = (i: number, j: number) => {
    const [a, b] = [at(i - 1, j), at(i + 1, j)]
    const [c, d] = [at(i, Math.max(0, j - 1)), at(i, Math.min(up, j + 1))]
    const [e, f] = [b.map((x, k) => x - a[k]), d.map((x, k) => x - c[k])]
    const n = [f[1] * e[2] - f[2] * e[1], f[2] * e[0] - f[0] * e[2], f[0] * e[1] - f[1] * e[0]]
    const size = Math.hypot(...n) || 1
    return n.map((x) => x / size)
  }
  const add = (i: number, j: number) => model.push(...at(i, j), ...lean(i, j), BRIGHT, i, j)
  for (let j = 0; j < up; j++)
    for (let i = 0; i < around; i++) for (const [a, b] of [[0, 0], [1, 0], [1, 1], [0, 0], [1, 1], [0, 1]]) add(i + a, j + b)
  if (!ball)
    for (let i = 0; i < around; i++)
      for (const p of [at(i + 1, 0), at(i, 0), [0, point ? -point * radius : 0.2, 0]]) {
        const [x, z] = point ? [Math.cos(((i + 0.5) / around) * Math.PI * 2) * point, Math.sin(((i + 0.5) / around) * Math.PI * 2) * point] : [0, 0]
        const size = Math.hypot(x, 1, z)
        model.push(...p, x / size, -1 / size, z / size, point ? BRIGHT : DARK, 0, 0)
      }
  return model
}

/** Screws in a circle. */
export const circle = (count: number, radius: number, y: number, size: number, start = 0) =>
  Array.from({ length: count }, (_, i) => {
    const angle = ((i + start) / count) * Math.PI * 2
    return put(spun(screw(size), i * 1.9), Math.cos(angle) * radius, y, Math.sin(angle) * radius)
  }).flat()

const rod = (radius: number, low: number, high: number, finish: number) => turned([[0, high], [radius, high], [radius, low]], finish, 48)

/** A striped sleeve on a moving rod, standing at `low`. */
const sleeve = (radius: number, low: number) =>
  turned([[radius - 0.1, low + 3.4], [radius + 0.35, low + 3.4, 0.12], [radius + 0.35, low]], STRIPES)

/** Half a circle as corners, clockwise from `from` in turns. */
const half = (radius: number, from: number): Corner[] => {
  const count = 14
  const size = 2 * radius * Math.tan(Math.PI / count / 2)
  return Array.from({ length: count }, (_, i) => {
    const angle = (from - (i + 0.5) / count / 2) * Math.PI * 2
    const far = radius / Math.cos(Math.PI / count / 2)
    return [Math.cos(angle) * far, Math.sin(angle) * far, size / 2 - 1e-4] as Corner
  })
}

const chuck = (): Model => [
  ...turned([[5.2, 3.3], [5.5, 3.5, 0.05], [6.15, 3.5, 0.2], [6.35, 2.2, 0.2], [7.1, 1.5, 0.25], [7.1, 1.1]], BRIGHT),
  ...turned([[7.1, 1.1, 0], [7.35, 1.0, 0.08], [7.35, -1.0, 0.08], [7.1, -1.1]], KNURL),
  ...turned([[7.1, -1.1], [6.7, -1.2, 0.05], [6.7, -1.5, 0.05], [8.6, -1.5, 0.22], [8.6, -2.9, 0.22], [7, -2.9]], DARK),
  ...circle(8, 7.75, -1.5, 0.42),
]

/** The lower grip on its base plate. The floor is at -25.7. */
export const lowerGrip = (): Model => [
  ...put(chuck(), 0, -21.5, 0),
  ...put(block(12, 0.65, 12, 0.3, DARK), 0, -25.05, 0),
  ...put(block(12.06, 0.42, 12.06, 0.05, STRIPES), 0, -25.08, 0),
  ...[-10.2, 10.2].flatMap((x) => [-10.2, 10.2].flatMap((z) => put(screw(0.7), x, -24.4, z))),
]

/** The upper grip with its load cell, around the end of the specimen at 21. */
export const upperGrip = (): Model => [
  ...put(chuck(), 0, 21.5, 0, 0, true),
  ...turned([[3.3, 25.5], [5.2, 25.5, 0.3], [5.2, 24.4]], DARK),
  ...turned([[5.1, 24.4], [7.1, 24.4]], DARK),
  ...turned([[3.4, 26.7], [3.4, 25.4]], BRIGHT),
  ...turned([[2.4, 30.4], [5.9, 30.4, 0.35], [5.9, 29.6]], DARK),
  ...turned([[5.9, 29.6], [6.02, 29.5, 0.05], [6.02, 27.5, 0.05], [5.9, 27.4]], STRIPES),
  ...turned([[5.9, 27.4], [5.9, 26.6, 0.35], [3.3, 26.6]], DARK),
  ...circle(6, 4.6, 30.4, 0.36),
  ...rod(2.5, 30.4, 62, THREAD),
]

/** A striking edge with the radius that the specimen meets. */
const nose = (radius: number, wide: number, high: number): Model =>
  cut([[-wide, high, 0.3], [wide, high, 0.3], [wide, high - 1.4, 0.4], [radius, radius * 0.3, 0.6], ...half(radius, 0), [-radius, radius * 0.3, 0.6], [-wide, high - 1.4, 0.4]], 6.5, 0.28, BRIGHT, [0, radius * 0.2])

/** The falling hammer. The origin is the centre of its striking edge. */
export const hammer = (): Model => [
  ...nose(2.2, 3.3, 4.6),
  ...put(block(6, 0.45, 6.8, 0.2, BLACK), 0, 4.95, 0),
  ...put(block(6.6, 3.5, 7.1, 0.5, YELLOW), 0, 8.9, 0),
  ...put(block(6.72, 0.85, 7.22, 0.12, STRIPES), 0, 6.55, 0),
  ...[-1, 1].flatMap((side) => [-4.9, 4.9].flatMap((x) => [8.2, 11.2].flatMap((y) => put(screw(0.62), x, y, side * 7.1, side)))),
  ...[-1, 1].flatMap((side) => put(turned([[0, 0.1], [2.1, 0.1, 0.1], [2.1, 0]], BRIGHT, 48), 0, 9.7, side * 7.1, side)),
  ...put(turned([[1.1, 3], [1.9, 2.2, 0.3], [1.9, 0]], BRIGHT, 48), 0, 12.4, 0),
  ...rod(1.15, 12.4, 60, BRIGHT),
]

/** The upper tool of the bend test. */
export const ram = (): Model => [
  ...nose(3, 3.6, 5.6),
  ...put(turned([[2.5, 5.2], [5.4, 5.2, 0.4], [5.4, 2], [5.52, 1.9, 0.05], [5.52, 0.9, 0.05], [5.4, 0.8], [5.4, 0, 0.4], [2, 0]], DARK), 0, 5.6, 0),
  ...circle(6, 4.2, 10.8, 0.4),
  ...sleeve(2.6, 10.8),
  ...rod(2.6, 10.8, 60, BRIGHT),
]

/** A support with a rounded top. The origin is the centre of the rounding, and the bed lies at `-high`. */
export const anvil = (radius: number, high: number): Model => {
  const foot = radius + 2.3
  return [
    ...cut([...half(radius, 0.5), [radius, -high + 1.5, 0.9], [foot, -high + 1.5, 0.2], [foot, -high, 0.1], [-foot, -high, 0.1], [-foot, -high + 1.5, 0.2], [-radius, -high + 1.5, 0.9]], 6.5, 0.26, BRIGHT, [0, -high + 0.9]),
    ...[-1, 1].flatMap((side) => [-4.4, 0, 4.4].flatMap((z) => put(screw(0.46), side * (radius + 1.35), -high + 1.5, z))),
  ]
}

/** The bed that carries the supports. Its top is at `level`. */
export const bed = (level: number, long: number): Model => [
  ...put(block(long, 0.6, 8.6, 0.25, DARK), 0, level - 0.6, 0),
  ...[-1, 1].flatMap((side) => put(block(long - 1.2, 0.03, 0.34, 0.02, BLACK), 0, level + 0.005, side * 7.4)),
  ...put(block(long + 0.06, 0.4, 8.66, 0.05, STRIPES), 0, level - 0.62, 0),
]

const rings: Corner[] = [10.4, 8.6, 6.8].flatMap((r) => [[r - 0.14, 0], [r - 0.07, -0.1], [r + 0.07, -0.1], [r + 0.14, 0]] as Corner[]).toSorted((a, b) => a[0] - b[0])

/** The lower plate of the crush and dent tests, with its face at the origin. */
export const lowerPlate = (radius: number): Model => [
  ...turned([[0, 0], ...rings, [radius, 0, 0.18], [radius, -1.2, 0.12], [radius - 0.3, -1.3]], BRIGHT, 96),
  ...turned([[radius - 0.3, -1.3], [radius + 1.6, -1.3, 0.2], [radius + 1.6, -2.1]], STRIPES, 96),
  ...circle(10, radius + 0.8, -1.3, 0.36),
]

export const upperPlate = (): Model => [
  ...turned([[4, 2], [10.7, 2], [11, 1.9, 0.12], [11, 0, 0.18], [0, 0]], BRIGHT, 96),
  ...turned([[2.8, 5.2], [5.6, 5.2, 0.4], [6.6, 2.7, 0.3], [8.4, 2.7, 0.3], [8.4, 2]], YELLOW),
  ...sleeve(2.9, 5.2),
  ...circle(8, 7.5, 2.7, 0.38),
  ...rod(2.9, 5.2, 60, BRIGHT),
]

/** The ball of the dent test in its holder. The origin is the centre of the ball. */
export const ball = (radius: number): Model => {
  const sphere: Corner[] = Array.from({ length: 33 }, (_, i) => {
    const angle = (i / 32) * Math.PI
    return [Math.sin(angle) * radius, Math.cos(angle) * radius, i % 32 ? (Math.PI / 32) * radius * 0.49 : 0]
  })
  return [
    ...turned(sphere, BRIGHT, 96),
    ...turned([[2.4, 8.4], [5.1, 8.4, 0.3], [5.1, 7.6]], DARK),
    ...turned([[5.1, 7.6], [5.3, 7.5, 0.05], [5.3, 5.9, 0.05], [5.1, 5.8]], KNURL),
    ...turned([[5.1, 5.8], [5.1, 4.6, 0.2], [4.6, 2.4, 0.15], [4.2, 2.4]], YELLOW),
    ...circle(6, 4, 8.4, 0.34),
    ...sleeve(2.5, 8.4),
    ...rod(2.5, 8.4, 60, BRIGHT),
  ]
}

/** The clamp that holds the end of a flat plate, 40 wide. The plate ends at the origin and hangs below. */
const clamp = (): Model => [
  ...put(block(22.5, 5, 6.5, 0.6, DARK), 0, 5, 0),
  ...put(block(22.56, 1, 6.56, 0.06, STRIPES), 0, 8.2, 0),
  ...[-1, 1].flatMap((side) => [-16, -5.5, 5.5, 16].flatMap((x) => put(screw(1.1), x, 3.6, side * 6.5, side))),
]

/** The upper clamp of the stress solver with its rod. */
export const plateTop = (): Model => [
  ...clamp(),
  ...put(block(7, 1.6, 6, 0.4, YELLOW), 0, 11.6, 0),
  ...rod(3, 13.2, 280, BRIGHT),
]

/** The lower clamp on its base plate, which stands on the floor 14 below the plate. */
export const plateFoot = (): Model => [
  ...put(clamp(), 0, 0, 0, 0, true),
  ...put(block(27, 2, 15, 0.5, DARK), 0, -12, 0),
  ...put(block(27.06, 0.9, 15.06, 0.06, STRIPES), 0, -12.2, 0),
  ...[-24, 24].flatMap((x) => [-12, 12].flatMap((z) => put(screw(1), x, -10, z))),
]

/** The wall that holds a beam, whose fixed end is at the origin. It stands on the floor 30 below. */
export const wall = (): Model => [
  ...put(block(7, 24, 13, 0.7, DARK), -7, -4, 0),
  ...put(block(7.06, 1.4, 13.06, 0.06, STRIPES), -7, 16.5, 0),
  ...put(block(12, 1.5, 17, 0.4, DARK), -7, -28.5, 0),
  ...[-15, 1].flatMap((x) => [-13.5, 13.5].flatMap((z) => put(screw(1), x, -27, z))),
]

/** The round-nosed rod that pushes on a beam. The origin is the lowest point. */
export const pusher = (): Model => [
  ...turned([[2.6, 5], [2.6, 1.6, 0.3], [1.2, 0, 0.8], [0, 0]], BRIGHT, 48),
  ...turned([[2.4, 9.5], [4.4, 9.5, 0.4], [4.4, 5, 0.4], [2.4, 5]], YELLOW),
  ...sleeve(2.4, 9.5),
  ...rod(2.4, 9.5, 280, BRIGHT),
]
