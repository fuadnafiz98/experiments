import { block, BLACK, BRIGHT, circle, cut, DARK, KNURL, put, screw, spun, STRIPES, turned, YELLOW, type Model } from "./parts.ts"

/** The machines that carry the tool in Milling and the parcel in Crash stop. Sizes are in units of the picture. */
const box = (x0: number, x1: number, y0: number, y1: number, z0: number, z1: number, edge: number, finish: number) =>
  put(block((x1 - x0) / 2, (y1 - y0) / 2, (z1 - z0) / 2, edge, finish), (x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2)
const screws = new Map<number, Model>()
const bolt = (size: number, turn = 0) => {
  const known = screws.get(size) ?? screw(size)
  screws.set(size, known)
  return spun(known, turn)
}
const tops = (places: number[][], y: number, size: number) => places.flatMap(([x, z], i) => put(bolt(size, i * 1.7), x, y, z))
const fronts = (places: number[][], z: number, size: number) => places.flatMap(([x, y], i) => put(bolt(size, i * 1.7), x, y, z, 1))
const both = [-1, 1]
/** Lays an upright model along x. */
const aside = (model: Model): Model => {
  const out = [...model]
  for (let i = 0; i < out.length; i += 9) for (const k of [i, i + 3]) [out[k], out[k + 1]] = [model[k + 1], -model[k]]
  return out
}

export const FLOOR = -34
/** Height of the table that holds the vise. */
export const TABLE = -27.5
/** Height of the middle of the head above the tip of the tool, and the length of the cutter below its holder. */
export const LIFT = 43
export const REACH = 16
/** How far the tool may leave the middle of the block to each side, and its lowest and highest tip. */
export const ROOM = { side: 37, low: -11, high: 20 }
/** Planes of the machine from front to back: the faces of the carriage, the beam and the posts. */
const [FACE, BEAM, POST, BACK] = [-51, -55, -69, -86]
/** The arm runs back from the head and never leaves the carriage. */
const ARM = [-10, -108]
export const PLANES = { face: FACE, post: POST, arm: ARM }

/** Everything of the milling machine that stands still. */
export const stand = (): Model => [
  ...box(-72, 72, FLOOR, FLOOR + 3.4, -94, 42, 0.6, DARK),
  ...box(-72.1, 72.1, FLOOR + 0.9, FLOOR + 2.5, -94.1, 42.1, 0.1, STRIPES),
  ...box(-60, 60, FLOOR + 3.2, TABLE, -38, 36, 0.6, BRIGHT),
  ...both.flatMap((side) => [
    ...box(side * 61 - 9, side * 61 + 9, FLOOR + 3.2, FLOOR + 7, -91, -64, 0.8, DARK),
    ...box(side * 61 - 6.5, side * 61 + 6.5, FLOOR + 6.8, 62, BACK, POST, 1, DARK),
    ...box(side * 61 - 2.2, side * 61 + 2.2, FLOOR + 8, 60, POST - 0.3, POST + 1.2, 0.3, BRIGHT),
    ...fronts(Array.from({ length: 9 }, (_, i) => [side * 61, -20 + i * 9.5]), POST + 1.2, 0.6),
    ...box(side * 61 - 6.6, side * 61 + 6.6, FLOOR + 9, FLOOR + 12, BACK - 0.1, POST + 0.1, 0.1, STRIPES),
    ...tops([[side * 61 - 7.6, -66.5], [side * 61 + 7.6, -66.5], [side * 61 - 7.6, -88.5], [side * 61 + 7.6, -88.5]], FLOOR + 7, 0.8),
    ...put(turned([[0, 9], [3.4, 9, 0.5], [3.4, 0]], BLACK, 40), side * 61, 67.8, -77),
  ]),
  ...box(-68, 68, 61.8, 68, BACK - 1, POST + 1, 0.9, DARK),
  ...box(-68.1, 68.1, 64, 66, BACK - 1.1, POST + 1.1, 0.1, STRIPES),
  ...tops([[-66, 38], [66, 38], [-66, -34], [66, -34]], FLOOR + 3.4, 1),
]

/** The beam that climbs the posts. Its origin is at the height of the head. */
export const beam = (): Model => [
  ...box(-66, 66, -25, -10.5, POST + 1, BEAM, 0.8, DARK),
  ...both.flatMap((side) => [
    ...box(side * 61 - 5, side * 61 + 5, -27, -8.5, POST + 0.2, BEAM - 1.5, 0.7, BRIGHT),
    ...fronts([[side * 63.5, -22.5], [side * 63.5, -13]], BEAM, 0.9),
  ]),
  ...[-22.4, -14.4].flatMap((y) => box(-56, 56, y, y + 1.8, BEAM - 0.3, BEAM + 0.8, 0.25, BRIGHT)),
  ...put(aside(turned([[0, 57], [0.7, 57], [0.7, -57], [0, -57]], KNURL, 20)), 0, -17.6, BEAM + 1.1),
  ...both.flatMap((side) => box(side * 56.4 - 1, side * 56.4 + 1, -19.6, -15.6, BEAM - 0.5, BEAM + 2.6, 0.3, BLACK)),
]

/** The carriage that runs along the beam and holds the arm. */
export const carriage = (): Model => [
  ...box(-12, 12, -26.5, 10.5, BEAM + 0.6, FACE, 0.8, DARK),
  ...box(-12, 12, -10.3, 10.5, POST + 1.5, FACE, 0.8, DARK),
  ...box(-12.1, 12.1, 7.4, 9.6, POST + 1.4, FACE + 0.1, 0.1, STRIPES),
  ...box(-8.6, 8.6, -8.6, 6.9, FACE - 0.4, FACE + 0.5, 0.3, BLACK),
  ...fronts([[-10.2, -24.5], [10.2, -24.5], [-10.2, -12], [10.2, -12]], FACE, 0.8),
]

/** The arm and the head that turns the tool. The origin is the middle of the head. */
export const arm = (): Model => [
  ...box(-6.8, 6.8, -6.8, 6.2, ARM[1], ARM[0], 0.7, BRIGHT),
  ...box(-9, 9, -9, 9, -11.8, -9.6, 0.6, DARK),
  ...put(cut([[-10, 11, 1], [10, 11, 1], [10, -10, 1.6], [7.8, -12.4, 1.6], [-7.8, -12.4, 1.6], [-10, -10, 1.6]], 10, 0.9, YELLOW), 0, 0, 0),
  ...box(-10.1, 10.1, 7.6, 10, -10.1, 10.1, 0.1, STRIPES),
  ...box(-8.4, 8.4, 10.8, 13.6, -8.4, 8.4, 0.6, BLACK),
  ...box(-7, 7, 13.4, 20, -7, 7, 0.8, DARK),
  ...[14.6, 16.2, 17.8].flatMap((y) => box(-7.4, 7.4, y, y + 0.8, -7.4, 7.4, 0.2, BLACK)),
  ...box(7, 9.6, 14.6, 18.6, -2.6, 2.6, 0.5, YELLOW),
  ...put(turned([[0, 1.1], [5.2, 1.1, 0.3], [5.6, 0.6, 0.2], [5.6, -0.3]], DARK, 56), 0, -1.6, 10, 1),
  ...put(circle(6, 4.1, 1.1, 0.42), 0, -1.6, 10, 1),
  ...fronts([[-8, -8], [8, -8], [-8, 5.4], [8, 5.4]], 10, 0.65),
]

/** What turns with the cutter: its holder, and the end of the spindle inside the head. The origin is the tip. */
export const holder = (): Model => [
  ...turned([[0, 9], [4.6, 9, 0.4], [5.6, 2.5, 0.4], [4.4, 0, 0.5], [0, 0]], BRIGHT),
  ...turned([[0, 11.2], [7.4, 11.2, 0.4], [7.4, 8.8, 0.4], [0, 8.8]], DARK),
  ...turned([[0, 17], [6.2, 17], [6.2, 11, 0.4], [0, 11]], BRIGHT),
]

export const vise = (): Model => {
  const jaw = (way: number) => [
    ...put(block(3.5, 7.5, 27, 0.4, BRIGHT), way * 33.5, -16.5, 0),
    ...put(block(4.2, 9, 30, 0.7, DARK), way * 41, -18, 0),
    ...tops([[way * 41.2, -20], [way * 41.2, 0], [way * 41.2, 20]], -9, 1.5),
  ]
  return [
    ...jaw(1), ...jaw(-1),
    ...put(block(52, 3.6, 27, 0.6, DARK), 0, -23.6, 0),
    ...box(-52.3, 52.3, TABLE - 0.1, -25.3, -27.3, 27.3, 0.2, STRIPES),
  ]
}

/** Crash stop: the height of its floor, of the plate that the stop stands on, and of the rollers. */
export const GROUND = -40
export const PLATE = -35
export const ROLL = 16.3
const WAY = [-100, 38]
/** Half the distance between the side rails. */
const HALF = 26.4
const LEGS = [-90, -34, 30]

/** The plate that the stop is bolted to. */
export const plate = (): Model => [
  ...box(-36, 36, GROUND, PLATE, -20, 20, 0.5, DARK),
  ...box(-36.06, 36.06, GROUND + 1.4, GROUND + 3.2, -20.06, 20.06, 0.06, STRIPES),
  ...tops([-32, 32].flatMap((x) => [-16, 16].map((z) => [x, z])), PLATE, 1.1),
  ...both.flatMap((side) => [
    ...box(side * 18.6 - 2.6, side * 18.6 + 2.6, PLATE - 0.1, PLATE + 3.4, -7, 7, 0.5, BRIGHT),
    ...tops([[side * 19, -4], [side * 19, 4]], PLATE + 3.4, 0.9),
  ]),
]

const roller = (): Model => aside([
  ...turned([[0, HALF - 1.7], [1.75, HALF - 1.7, 0.2], [1.75, 1.7 - HALF, 0.2], [0, 1.7 - HALF]], BRIGHT, 28),
  ...turned([[0, HALF], [0.6, HALF], [0.6, -HALF], [0, -HALF]], DARK, 16),
])

/** The rails, rollers and legs that carry the parcel. The rollers leave room for the stop. */
export const conveyor = (): Model => {
  const one = roller()
  const rollers = Array.from({ length: 28 }, (_, i) => WAY[0] + 3 + i * 4.9).filter((z) => z < -15 || z > 21)
  return [
    ...rollers.flatMap((z) => put(one, 0, ROLL - 1.75, z)),
    ...both.flatMap((side) => [
      ...box(side * HALF - 1.2, side * HALF + 1.2, 11.4, ROLL + 0.6, WAY[0], WAY[1], 0.4, DARK),
      ...box(side * HALF - 1.9, side * HALF + 1.9, 10.6, 11.8, WAY[0], WAY[1], 0.3, BRIGHT),
      ...LEGS.flatMap((z) => [
        ...box(side * HALF - 1.5, side * HALF + 1.5, GROUND + 1, 11, z - 1.5, z + 1.5, 0.35, DARK),
        ...box(side * HALF - 3.6, side * HALF + 3.6, GROUND, GROUND + 1.2, z - 3.6, z + 3.6, 0.3, BRIGHT),
        ...tops([[side * (HALF + 2.5), z - 2.5], [side * (HALF + 2.5), z + 2.5], [side * (HALF - 2.5), z - 2.5], [side * (HALF - 2.5), z + 2.5]], GROUND + 1.2, 0.5),
      ]),
      ...box(side * HALF - 0.9, side * HALF + 0.9, -25.6, -23, LEGS[0], LEGS[1], 0.3, DARK),
    ]),
    ...LEGS.flatMap((z) => box(-HALF, HALF, -25.8, -22.8, z - 1, z + 1, 0.3, DARK)),
    ...[LEGS[0], -62].flatMap((z) => box(-HALF, HALF, 8.6, 11.2, z - 1.2, z + 1.2, 0.3, DARK)),
    ...box(-6.4, 6.4, 1.6, 8.8, -68, -56, 0.7, YELLOW),
    ...box(-6.5, 6.5, 5.4, 7.2, -68.1, -55.9, 0.1, STRIPES),
    ...put(aside(turned([[0, 11], [3, 11, 0.6], [3, 0]], BLACK, 40)), 6.2, 4.6, -62),
  ]
}
export const pad = (unit: number): Model => block(20 * unit, 8 * unit, 0.5, 0.12, YELLOW)
