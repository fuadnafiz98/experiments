import { FLAPPED, chord, flapOutline, HINGE, mainOutline, PIVOT, SPAN } from "./aero.ts"
import { BLACK, BRIGHT, DARK, put, turned, type Model } from "./parts.ts"

/** Finishes of the wing next to those of the machines. */
export const [GOLD, CARBON, PALE] = [7, 8, 9]

type Spot = [number, number]

/** Ten units of a model are one length of the section at that place, and ten units along the span. */
const main = mainOutline().map(([x, z]): Spot => [x * 10, z * 10])
const flap = flapOutline().map(([x, z]): Spot => [x * 10, z * 10])
/** Where the covered part of the wing begins, and the places of the ribs. */
export const COVER = 7.5
const RIBS = [0, 2.5, 5, COVER]
const TIP = SPAN * 10
export const FLAP_END = FLAPPED * SPAN * 10
/** Places of the hinges along the span. */
export const HINGES = [1.4, 6.5, 12.1]
const TUBE = 0.255

const area = (line: Spot[]) => line.reduce((sum, [x, z], i) => { const [a, b] = line[(i + 1) % line.length]; return sum + x * b - a * z }, 0)
const side = (a: Spot, b: Spot, c: Spot) => (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

/** Cuts a flat shape with holes into triangles. */
export function flat(outline: Spot[], holes: Spot[][] = []) {
  let line = area(outline) > 0 ? [...outline] : outline.toReversed()
  for (const hole of holes.toSorted((a, b) => Math.max(...b.map((p) => p[0])) - Math.max(...a.map((p) => p[0])))) {
    const inner = area(hole) < 0 ? hole : hole.toReversed()
    const first = inner.reduce((best, p, i) => (p[0] > inner[best][0] ? i : best), 0)
    const from = inner[first]
    const free = (to: Spot) => line.every((a, i) => {
      const b = line[(i + 1) % line.length]
      if (a === to || b === to) return true
      return side(from, to, a) * side(from, to, b) > 0 || side(a, b, from) * side(a, b, to) > 0
    })
    const far = (p: Spot) => Math.hypot(p[0] - from[0], p[1] - from[1])
    let at = -1
    line.forEach((p, i) => { if ((at < 0 || far(p) < far(line[at])) && free(p)) at = i })
    line = [...line.slice(0, at + 1), ...inner.slice(first), ...inner.slice(0, first + 1), ...line.slice(at)]
  }
  const out: Spot[] = []
  let k = 0
  let missed = 0
  while (line.length > 2 && missed <= line.length) {
    const count = line.length
    const [a, b, c] = [line[(k + count - 1) % count], line[k % count], line[(k + 1) % count]]
    const ear = side(a, b, c) > 1e-9 && line.every((p) => p === a || p === b || p === c || side(a, b, p) < -1e-9 || side(b, c, p) < -1e-9 || side(c, a, p) < -1e-9)
    if (ear || Math.abs(side(a, b, c)) <= 1e-9) {
      if (ear) out.push(a, b, c)
      line.splice(k % count, 1)
      missed = 0
    } else {
      k++
      missed++
    }
    k %= Math.max(line.length, 1)
  }
  return out
}

const sheet = (outline: Spot[], holes: Spot[][], y: number, way: number, finish: number): Model =>
  flat(outline, holes).flatMap(([x, z]) => [x, y, z, 0, way, 0, finish, x, z])

const ringAt = (x: number, z: number, radius: number, count = 32): Spot[] =>
  Array.from({ length: count }, (_, i) => [x + Math.cos((i / count) * Math.PI * 2) * radius, z + Math.sin((i / count) * Math.PI * 2) * radius])

const known = new Map<Spot[], Spot[]>()
/** Direction away from a body at every corner of its outline. */
function outwards(line: Spot[]) {
  const before = known.get(line)
  if (before) return before
  const ways = line.map((_, i): Spot => {
    const a = line[Math.max(i - 1, 0)]
    const b = line[Math.min(i + 1, line.length - 1)]
    const [dx, dz] = [b[0] - a[0], b[1] - a[1]]
    const size = Math.hypot(dx, dz) || 1
    return [-dz / size, dx / size]
  })
  known.set(line, ways)
  return ways
}

/** A sheet along the span over the corners `from` to `to` of an outline. `first` is the panel of its first corner. */
function skin(line: Spot[], from: number, to: number, places: number[], finish: number, first: number, lift = 0, thin: (y: number) => number = () => 1): Model {
  const model: Model = []
  const ways = outwards(line)
  const middle = line.reduce((sum, p) => sum + p[1], 0) / line.length
  const corner = (i: number, y: number) => {
    const [x, z] = [line[i][0] + ways[i][0] * lift, line[i][1] + ways[i][1] * lift]
    const t = thin(y)
    model.push(x, y, middle + (z - middle) * t, ways[i][0], t < 1 ? 1.5 * (1 - t) : 0, ways[i][1], finish, first + i, y)
  }
  for (let k = 1; k < places.length; k++)
    for (let i = from; i < to; i++) {
      const [a, b] = [places[k - 1], places[k]]
      for (const [n, y] of [[i, a], [i + 1, a], [i + 1, b], [i, a], [i + 1, b], [i, b]] as const) corner(n, y)
    }
  return model
}

const steps = (low: number, high: number, count: number) => Array.from({ length: count + 1 }, (_, i) => low + ((high - low) * i) / count)

/** Stands a model at a place with its top towards `(nx, 0, nz)`. */
function mount(model: Model, x: number, y: number, z: number, nx: number, nz: number): Model {
  const out: Model = []
  const size = Math.hypot(nx, nz) || 1
  const [a, b] = [nx / size, nz / size]
  const wide = chord(Math.max(0, y / TIP))
  for (let i = 0; i < model.length; i += 9) {
    const [px, py, pz, mx, my, mz] = model.slice(i, i + 6)
    out.push(x + px * b + py * a, y + pz * wide, z - px * a + py * b, mx * b + my * a, mz, -mx * a + my * b, model[i + 6], model[i + 7], model[i + 8])
  }
  return out
}

/** Stands a model at a place of the root with its top away from the wing. */
const below = (model: Model, x: number, y: number, z: number) => {
  const out = [...model]
  for (let i = 0; i < out.length; i += 9) {
    out[i] += x
    out[i + 1] = y - out[i + 1]
    out[i + 2] += z
    out[i + 4] = -out[i + 4]
  }
  return out
}

const bolt = (size: number, sides = 20): Model => [
  ...turned([[size * 0.35, 0.012], [size * 1.5, 0.012], [size * 1.5, -0.02]], DARK, sides),
  ...turned([[0, size * 0.55], [size, size * 0.55, size * 0.18], [size, -0.02]], BRIGHT, sides),
  ...turned([[0, size * 0.55 + 0.004], [size * 0.5, size * 0.55 + 0.004]], BLACK, 6),
]
const rivets = new Map<number, Model>()
const rivet = (size: number): Model => {
  if (!rivets.has(size)) rivets.set(size, newRivet(size))
  return rivets.get(size)!
}
const newRivet = (size: number): Model => [
  ...turned([[0, 0.018], [size, 0.018], [size * 1.25, -0.01]], PALE, 12),
  ...turned([[0, 0.022], [size * 0.5, 0.022]], BLACK, 5),
]

/** Upper or lower surface of an outline at a distance from its front. */
function surface(line: Spot[], x: number, up: boolean): [number, number, number] {
  const ways = outwards(line)
  const half = (line.length - 1) / 2
  for (let i = up ? half : 0; i < (up ? line.length - 1 : half); i++) {
    const [a, b] = [line[i], line[i + 1]]
    if ((a[0] - x) * (b[0] - x) > 0 || a[0] === b[0]) continue
    const t = (x - a[0]) / (b[0] - a[0])
    return [a[1] + (b[1] - a[1]) * t, ways[i][0] * (1 - t) + ways[i + 1][0] * t, ways[i][1] * (1 - t) + ways[i + 1][1] * t]
  }
  return [0, 0, up ? 1 : -1]
}

const riveted = (line: Spot[], x: number, y: number, up: boolean, size = 0.075) => {
  const [z, nx, nz] = surface(line, x, up)
  return mount(rivet(size), x, y, z, nx, nz)
}

/** Middle between the two sides at a distance from the front. */
const centre = (x: number) => (surface(main, x, true)[0] + surface(main, x, false)[0]) / 2

type Hole = { x: number; radius: number; kind: "open" | "spar" | "post" }
const HOLES: Hole[] = [
  { x: 0.86, radius: 0.5, kind: "open" },
  { x: 2.35, radius: 0.64, kind: "spar" },
  { x: PIVOT * 10, radius: 0.66, kind: "open" },
  { x: 5.4, radius: 0.46, kind: "spar" },
  { x: 6.45, radius: 0.18, kind: "open" },
]

/** A rib: a plate with holes and an edge that carries the skin. */
function rib(y: number): Model {
  const [thick, wide] = [0.16, 0.34]
  const root = y === 0
  const [low, high] = [y, y + wide]
  const web = root ? low : low + 0.09
  const ways = outwards(main)
  const inside = main.slice(0, -1).map(([x, z], i): Spot => [x - ways[i][0] * 0.02, z - ways[i][1] * 0.02])
  const holes = HOLES.filter((hole) => !(root && hole.x === PIVOT * 10)).map(({ x, radius }) => ringAt(x, centre(x), radius))
  const model: Model = [
    ...sheet(inside, holes, web, -1, PALE),
    ...sheet(inside, holes, web + thick, 1, PALE),
    ...skin(main, 5, 59, [low, high], PALE, 0, 0.012),
    ...skin(main, 0, 64, [low, high], DARK, 0, -0.07),
  ]
  for (const edge of [low, high])
    for (let i = 5; i < 59; i++) {
      const way = edge === low ? -1 : 1
      const at = (n: number, lift: number) => [main[n][0] + ways[n][0] * lift, edge, main[n][1] + ways[n][1] * lift, 0, way, 0, PALE, n, lift]
      model.push(...at(i, 0.012), ...at(i + 1, 0.012), ...at(i + 1, -0.07), ...at(i, 0.012), ...at(i + 1, -0.07), ...at(i, -0.07))
    }
  for (const { x, radius, kind } of HOLES) {
    if (root && x === PIVOT * 10) continue
    const z = centre(x)
    const lip = Math.min(0.06, radius * 0.3)
    model.push(...put(turned([[radius - 0.01, thick + 0.05], [radius + lip, thick + 0.05, 0.02], [radius + lip, -0.05, 0.02], [radius - 0.01, -0.05], [radius - 0.01, thick + 0.05]], BRIGHT, 48), x, web, z))
    if (root && kind === "spar") model.push(...below([
      ...turned([[radius * 0.7, 0.13], [radius * 0.96, 0.13, 0.03], [radius * 0.96, -0.2]], GOLD, 48),
      ...turned([[0, -1.1], [radius * 0.7, -1.1], [radius * 0.7, 0.13]], DARK, 48),
    ], x, web, z))
  }
  for (const x of root ? [1.55, 3.2, 3.25, 4.95, 6.05] : []) {
    const tall = surface(main, x, true)[0] - centre(x)
    const up = x === 3.2 ? 1 : -1
    for (const way of x === 1.55 || x === 6.05 || x === 4.95 ? [-1, 1] : [up]) model.push(...below(bolt(0.085), x, web, centre(x) + way * tall * 0.58))
  }
  for (let x = 0.75; x < 7.2; x += 0.72) for (const up of [true, false]) model.push(...riveted(main, x, y + wide / 2, up))
  return model
}

/** The open frame at the root with its tubes, and the metal front edge along the whole span. */
export const frame = (): Model => {
  const model: Model = RIBS.flatMap(rib)
  for (const { x, radius, kind } of HOLES) if (kind === "spar") {
    model.push(...put(turned([[0, COVER + 0.4], [radius * 0.98, COVER + 0.4], [radius * 0.98, 0.1]], GOLD, 48), x, 0, centre(x)))
    for (const y of RIBS.slice(1)) model.push(...put(turned([[radius, 0.55], [radius + 0.07, 0.55, 0.03], [radius + 0.07, 0.3]], BRIGHT, 40), x, y, centre(x)))
  }
  return model
}

/** Thin rods between the ribs. */
export const rods = (): Model => {
  const model: Model = []
  for (const [x, share] of [[1.5, 0.5], [3.3, -0.62], [4.8, 0.62], [6.1, 0.2]]) {
    const z = centre(x) + (surface(main, x, true)[0] - centre(x)) * share
    model.push(...put(turned([[0.085, COVER], [0.085, 0.1]], BRIGHT, 14), x, 0, z))
    for (const y of RIBS.slice(0, 3)) model.push(...put(turned([[0.08, 0.3], [0.14, 0.3, 0.02], [0.14, 0.1]], BRIGHT, 14), x, y + 0.15, z))
  }
  return model
}

const nose = (line: Spot[], x: number) => {
  const inside = line.map((p, i) => (p[0] < x ? i : -1)).filter((i) => i >= 0)
  return [inside[0], inside[inside.length - 1]]
}

/** The covered part of the wing, its front edge, its back edge and its tip. */
export const cover = (): Model => {
  const long = steps(COVER + 0.3, TIP - 0.45, 36)
  const [a, b] = nose(main, 0.62)
  const model = [
    ...skin(main, 0, 64, long, CARBON, 0, 0.016),
    ...skin(main, a, b, steps(0, TIP - 0.45, 60), PALE, 0, 0.035),
    ...skin(main, 0, 5, steps(0, COVER + 0.3, 16), CARBON, 0, 0.02),
    ...skin(main, 59, 64, steps(0, COVER + 0.3, 16), CARBON, 0, 0.02),
    ...skin(main, 0, 64, [TIP - 0.45, TIP - 0.12, TIP - 0.05, TIP - 0.015, TIP], BRIGHT, 0, 0.035, (y) => (y < TIP - 0.11 ? 1 : Math.sqrt(Math.max(0, 1 - ((y - TIP + 0.12) / 0.12) ** 2)))),
  ]
  for (let y = COVER + 0.9; y < TIP - 1; y += 1.05) for (const up of [true, false]) model.push(...riveted(main, 0.98, y, up), ...riveted(main, 6.7, y, up))
  for (const y of [COVER + 0.62, 13.6]) for (let x = 1.4; x < 6.4; x += 0.8) for (const up of [true, false]) model.push(...riveted(main, x, y, up))
  return model
}

/** The flap with the tube in its front edge. The tube is at the origin. */
export const flapModel = (): Model => {
  const [low, high] = [-0.35, FLAP_END - 0.15]
  const inside = flap.slice(0, -1)
  const model = [
    ...skin(flap, 0, 40, steps(low, high, 24), CARBON, 64),
    ...skin(flap, 0, 40, [low, low + 0.28], DARK, 64, 0.012),
    ...skin(flap, 0, 40, [high - 0.28, high], DARK, 64, 0.012),
    ...sheet(inside, [], low, -1, DARK),
    ...sheet(inside, [], high, 1, DARK),
    ...put(turned([[0, high + 0.12], [TUBE, high + 0.12, 0.03], [TUBE, low - 0.12, 0.03], [0, low - 0.12]], BRIGHT, 40), 0, 0, 0),
  ]
  for (const x of [0.5, 1.05, 1.6]) model.push(...below(bolt(0.06, 14), x, low, (surface(flap, x, true)[0] + surface(flap, x, false)[0]) / 2))
  for (let y = 0.6; y < high; y += 1.25) {
    model.push(...mount(rivet(0.07), 0, y, TUBE, 0, 1))
    for (const up of [true, false]) model.push(...riveted(flap, 0.75, y + 0.5, up, 0.055))
  }
  return model
}

/** A bar with round ends between two places, `thick` high, with its lower side at the height `low`. */
function bar(from: number, to: number, round: number, low: number, thick: number, finish: number): Model {
  const shape: Spot[] = []
  for (let i = 0; i <= 16; i++) { const t = Math.PI * (0.5 + i / 16); shape.push([from + Math.cos(t) * round, Math.sin(t) * round]) }
  for (let i = 0; i <= 16; i++) { const t = Math.PI * (-0.5 + i / 16); shape.push([to + Math.cos(t) * round, Math.sin(t) * round]) }
  const edge = Math.min(0.045, thick / 3)
  const model: Model = []
  const count = shape.length
  const away = shape.map(([x, z]): Spot => { const near = Math.min(to, Math.max(from, x)); return [(x - near) / round, z / round] })
  const rows: [number, number, number, number][] = [[edge, low, 0, -1], [0, low + edge, 1, -0.3], [0, low + edge, 1, 0], [0, low + thick - edge, 1, 0], [0, low + thick - edge, 1, 0.3], [edge, low + thick, 0, 1]]
  const at = (i: number, [inset, h, side, up]: (typeof rows)[number]) => {
    const [x, z] = shape[i % count]
    const [a, b] = away[i % count]
    const size = Math.hypot(side, up)
    return [x - a * inset, h, z - b * inset, (a * side) / size, up / size, (b * side) / size, finish, x, z]
  }
  for (let i = 0; i < count; i++)
    for (let k = 1; k < rows.length; k++) {
      const [p, q] = [rows[k - 1], rows[k]]
      model.push(...at(i, p), ...at(i + 1, p), ...at(i + 1, q), ...at(i, p), ...at(i + 1, q), ...at(i, q))
    }
  for (const [h, way] of [[low, -1], [low + thick, 1]] as const)
    for (const [x, z] of flat(shape.map(([x, z], i): Spot => [x - away[i][0] * edge, z - away[i][1] * edge]))) model.push(x, h, z, 0, way, 0, finish, x, z)
  return model
}

/** A bolt in a golden bushing, with its shaft down to `low`. */
const bushed = (high: number, low: number, wide: number): Model => [
  ...turned([[wide, high - 0.02], [wide, low]], DARK, 28),
  ...turned([[0.17, high + 0.05], [0.27, high + 0.05, 0.03], [0.27, high - 0.03]], GOLD, 32),
  ...turned([[0, high + 0.12], [0.19, high + 0.12, 0.035], [0.19, high]], BRIGHT, 28),
  ...turned([[0, high + 0.125], [0.1, high + 0.125]], BLACK, 6),
]

/** Stacked links that are bolted to the wing and hold the tube of the flap. */
function hinge(y: number): Model {
  const [hx, hz] = [HINGE[0] * 10, HINGE[1] * 10]
  const from = 6.15
  const [z] = surface(main, from, true)
  const [ax, az] = [from, z + 0.2]
  const [bx, bz] = [hx, hz + TUBE + 0.2]
  const long = Math.hypot(bx - ax, bz - az)
  const [tx, tz] = [(bx - ax) / long, (bz - az) / long]
  const near = long * 0.68
  const own: Model = [
    ...bar(0, long, 0.36, 0, 0.13, DARK),
    ...bar(0, near, 0.31, 0.15, 0.17, BRIGHT),
    ...bar(0.42, near - 0.42, 0.1, 0.315, 0.03, DARK),
    ...bar(near, long, 0.3, 0.15, 0.1, PALE),
    ...bushed(0.32, -0.45, 0.24),
    ...put(bushed(0.32, 0, 0.24), near, 0, 0),
    ...put(bushed(0.27, -0.12, 0.26), long, 0, 0),
  ]
  const wide = chord(y / TIP)
  const model: Model = []
  for (let i = 0; i < own.length; i += 9) {
    const [u, h, w, a, b, c] = own.slice(i, i + 6)
    model.push(ax + tx * u - tz * h, y + w * wide, az + tz * u + tx * h, tx * a - tz * b, c, tz * a + tx * b, own[i + 6], own[i + 7], own[i + 8])
  }
  const [foot, nx, nz] = surface(main, from, true)
  model.push(...mount(turned([[0, 0.07], [0.42, 0.07, 0.03], [0.42, -0.04]], BRIGHT, 32), from, y, foot, nx, nz))
  const ring = turned([[TUBE + 0.005, 0.27], [TUBE + 0.13, 0.27, 0.04], [TUBE + 0.13, -0.27, 0.04], [TUBE + 0.005, -0.27], [TUBE + 0.005, 0.27]], BRIGHT, 40)
  return [...model, ...put(ring, hx, y, hz)]
}

export const hinges = (): Model => HINGES.flatMap(hinge)

/** Length of the post. */
export const POST = 40

/** The post that carries the wing. */
export const post = (): Model => below([
  ...turned([[0.3, 0.3], [0.78, 0.3, 0.05], [0.86, 0.12, 0.05], [0.86, -0.02]], BRIGHT, 64),
  ...turned([[0.3, 0.34], [0.62, 0.34, 0.04], [0.62, 0.28]], DARK, 64),
  ...[0.5, 0.64, 0.78, 0.92].flatMap((y) => turned([[0.5, y + 0.06], [0.56, y + 0.06, 0.02], [0.56, y - 0.05, 0.02], [0.5, y - 0.05]], BRIGHT, 56)),
  ...turned([[0.51, 1.1], [0.51, 0.3]], DARK, 56),
  ...turned([[0.5, 1.0], [0.56, 1.0, 0.03], [0.6, 1.7, 0.1], [0.42, 3.3, 0.2], [0.42, POST]], BRIGHT, 64),
], PIVOT * 10, 0, centre(PIVOT * 10))
