import { block, BLACK, BRIGHT, DARK, put, screw, STRIPES, turned, YELLOW, type Model } from "./parts.ts"

/** The press of the Sheet press scene. One unit of the picture is 2 mm, and the flat sheet lies at height 0. */
export const UNIT = 0.5
export const BOTTOM = -58
const HOLE = 40
const HALF = 54
const POST = 45
const both = [-1, 1]
const corners = both.flatMap((x) => both.map((z) => [x * POST, z * POST]))
const box = (x: number, y0: number, y1: number, z: number, edge: number, finish: number) => put(block(x, (y1 - y0) / 2, z, edge, finish), 0, (y0 + y1) / 2, 0)

/** A square plate with a round hole, which is wider by `flare` at the top. */
export function ringPlate(half: number, y0: number, y1: number, flare: number, finish: number, sides = 96): Model {
  const model: Model = []
  const add = (p: number[], n: number[]) => model.push(p[0], p[1], p[2], n[0], n[1], n[2], finish, Math.abs(n[1]) > 0.7 ? p[0] : p[0] + p[2], Math.abs(n[1]) > 0.7 ? p[2] : p[1])
  const quad = (all: number[][], n: number[][]) => { for (const k of [0, 1, 2, 0, 2, 3]) add(all[k], n[k]) }
  const lip = y1 - Math.min(flare, (y1 - y0) * 0.6)
  const slope = Math.hypot(flare, y1 - lip) || 1
  for (let i = 0; i < sides; i++) {
    const [a, b] = [i, i + 1].map((k) => {
      const turn = (k / sides) * Math.PI * 2
      const [c, s] = [Math.cos(turn), Math.sin(turn)]
      const far = half / Math.max(Math.abs(c), Math.abs(s))
      return { c, s, far }
    })
    const at = ({ c, s }: { c: number; s: number }, r: number, y: number) => [c * r, y, s * r]
    const [up, down] = [[0, 1, 0], [0, -1, 0]]
    quad([at(a, HOLE + flare, y1), at(b, HOLE + flare, y1), at(b, b.far, y1), at(a, a.far, y1)], [up, up, up, up])
    quad([at(a, HOLE, y0), at(b, HOLE, y0), at(b, b.far, y0), at(a, a.far, y0)], [down, down, down, down])
    const middle = ((i + 0.5) / sides) * Math.PI * 2
    const [c, s] = [Math.cos(middle), Math.sin(middle)]
    const side = Math.abs(c) > Math.abs(s) ? [Math.sign(c), 0, 0] : [0, 0, Math.sign(s)]
    quad([at(a, a.far, y0), at(b, b.far, y0), at(b, b.far, y1), at(a, a.far, y1)], [side, side, side, side])
    const [ia, ib] = [[-a.c, 0, -a.s], [-b.c, 0, -b.s]]
    quad([at(a, HOLE, y0), at(b, HOLE, y0), at(b, HOLE, lip), at(a, HOLE, lip)], [ia, ib, ib, ia])
    if (!flare) continue
    const tilt = ({ c, s }: { c: number; s: number }) => [(-c * (y1 - lip)) / slope, flare / slope, (-s * (y1 - lip)) / slope]
    quad([at(a, HOLE, lip), at(b, HOLE, lip), at(b, HOLE + flare, y1), at(a, HOLE + flare, y1)], [tilt(a), tilt(b), tilt(b), tilt(a)])
  }
  return model
}

/** Everything that stands still: the base with its cylinder, four posts and the two plates that hold the sheet. */
export const frame = (): Model => {
  const bolt = screw(1.5)
  const nut = turned([[0, 4.4], [4.6, 4.4, 0.5], [4.6, 0]], BLACK, 6)
  return [
    ...box(HALF + 4, BOTTOM, BOTTOM + 9, HALF + 4, 0.9, DARK),
    ...box(HALF + 4.06, BOTTOM + 2.6, BOTTOM + 6.4, HALF + 4.06, 0.06, STRIPES),
    ...turned([[0, BOTTOM + 21], [21, BOTTOM + 21, 0.8], [23, BOTTOM + 18, 0.6], [23, BOTTOM + 11.5, 0.6], [29, BOTTOM + 11.5, 0.6], [29, BOTTOM + 8.5]], YELLOW),
    ...Array.from({ length: 8 }, (_, i) => (i / 8) * Math.PI * 2 + 0.39).flatMap((turn) => put(bolt, Math.cos(turn) * 26, BOTTOM + 11.5, Math.sin(turn) * 26)),
    ...corners.flatMap(([x, z]) => [
      ...put(turned([[0, 12], [4, 12, 0.6], [4, BOTTOM + 8]], BRIGHT, 40), x, 0, z),
      ...put(turned([[0, BOTTOM + 12], [7, BOTTOM + 12, 0.6], [7, BOTTOM + 8.5]], DARK, 40), x, 0, z),
      ...put(nut, x, 6.4, z),
      ...put(turned([[0, -8], [6, -8], [6, -11, 0.5], [0, -11]], DARK, 40), x, 0, z),
    ]),
    ...ringPlate(HALF, -8, -0.2, 0, DARK),
    ...ringPlate(HALF, 0.2, 6.6, 4, DARK),
    ...rim(2, 4.8),
    ...Array.from({ length: 12 }, (_, i) => (i / 12) * Math.PI * 2 + 0.262).flatMap((turn) => put(bolt, Math.cos(turn) * 49, 6.6, Math.sin(turn) * 49)),
  ]
}

/** Stripes around the upper plate. */
const rim = (y0: number, y1: number): Model => both.flatMap((side) => [
  ...put(block(HALF, (y1 - y0) / 2, 0.05, 0.02, STRIPES), 0, (y0 + y1) / 2, side * (HALF + 0.02)),
  ...put(block(0.05, (y1 - y0) / 2, HALF, 0.02, STRIPES), side * (HALF + 0.02), (y0 + y1) / 2, 0),
])

/** The ball-shaped punch and the upper part of its stem. The origin is its tip. */
export const punch = (): Model => {
  const round = Array.from({ length: 25 }, (_, i): [number, number] => {
    const turn = (i / 24) * Math.PI * 0.5
    return [25 * Math.sin(turn), 25 * Math.cos(turn) - 25]
  })
  const body = turned([...round, [25, -31, 0.6], [14, -31], [14, -54], [0, -54]], DARK, 96)
  for (let i = 0; i < body.length; i += 9) {
    const [x, y, z] = [body[i], body[i + 1] + 25, body[i + 2]]
    if (y >= 0 && Math.hypot(x, y, z) > 24.9) [body[i + 3], body[i + 4], body[i + 5]] = [x / 25, y / 25, z / 25]
  }
  return [
    ...body,
    ...put(turned([[25.1, 1.4], [25.1, 0]], STRIPES, 96), 0, -29.6, 0),
  ]
}

/** The outer part of the stem, which rises half as far. */
export const sleeve = (): Model => turned([[0, -34.5], [16.6, -34.5, 0.6], [16.6, -56], [0, -56]], DARK, 72)
