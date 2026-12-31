import { block, BLACK, BRIGHT, circle, cut, cutter, DARK, KNURL, put, screw, spun, STRIPES, turned, YELLOW, type Model } from "./parts.ts"
import { DISC, DRILL, GROOVE, MILL, SMALL, THREAD, TOOLS, TURN } from "./turnplan.ts"

/** Models of the machine that makes a shaft. The sizes in this file are in mm, and one unit of the picture is 5 mm. */
export const UNIT = 0.2

type Outline = [x: number, y: number, round?: number][]
const small = (outline: Outline) => outline.map(([x, y, bend = 0]): [number, number, number] => [x * UNIT, y * UNIT, bend * UNIT])
const round = (outline: Outline, finish: number, sides = 72) => turned(small(outline), finish, sides)
const solid = (outline: Outline, from: number, to: number, edge: number, finish: number, middle: [number, number]) =>
  put(cut(small(outline), ((to - from) / 2) * UNIT, edge * UNIT, finish, [middle[0] * UNIT, middle[1] * UNIT]), 0, 0, ((from + to) / 2) * UNIT)
const box = (x0: number, x1: number, y0: number, y1: number, z0: number, z1: number, edge: number, finish: number) =>
  put(block(((x1 - x0) / 2) * UNIT, ((y1 - y0) / 2) * UNIT, ((z1 - z0) / 2) * UNIT, edge * UNIT, finish), ((x0 + x1) / 2) * UNIT, ((y0 + y1) / 2) * UNIT, ((z0 + z1) / 2) * UNIT)
/** A flat strip around a box, slightly proud of it. */
const band = (x0: number, x1: number, y0: number, y1: number, z0: number, z1: number, finish = STRIPES) => box(x0 - 0.4, x1 + 0.4, y0, y1, z0 - 0.4, z1 + 0.4, 0.3, finish)
const at = (model: Model, x: number, y: number, z: number, lay = 0, flip = false) => put(model, x * UNIT, y * UNIT, z * UNIT, lay, flip)
/** Lays a model on its side, so that its top points along +x. */
const aside = (model: Model): Model => {
  const out = [...model]
  for (let i = 0; i < out.length; i += 9) for (const k of [i, i + 3]) [out[k], out[k + 1]] = [model[k + 1], -model[k]]
  return out
}
const screws = new Map<number, Model>()
const bolt = (size: number, turn = 0) => {
  const known = screws.get(size) ?? screw(size * UNIT)
  screws.set(size, known)
  return spun(known, turn)
}
/** Screws on the front of a box, at places in the x-y plane. */
const front = (places: number[][], z: number, size: number) => places.flatMap(([x, y], i) => at(bolt(size, i * 1.7), x, y, z, 1))
/** Cooling slots on the front of a box. */
const slots = (x0: number, x1: number, y: number, z: number, count: number) =>
  Array.from({ length: count }, (_, i) => box(x0, x1, y - i * 9, y - i * 9 + 3.6, z - 1, z + 0.35, 0.3, BLACK)).flat()

/** Everything that stands still. */
export const base = (): Model => [
  ...box(-190, 540, -142, -130, -260, 130, 2, DARK),
  ...band(-190, 540, -139, -133, -260, 130),
  ...box(-170, 520, -130, -80, -240, 110, 5, DARK),
  ...box(-60, 180, -121, -90, 109, 111.5, 1, BLACK),
  ...slots(300, 400, -92, 111, 4),
  ...front([[-150, -105], [-80, -105], [200, -105], [280, -105], [420, -105], [500, -105]], 110, 5),
  ...box(-30, 400, -80, -76.5, -51, 51, 1, BLACK),
  ...[-60, 60].flatMap((z) => box(-34, 512, -80, -72, z - 8, z + 8, 1.2, BRIGHT)),
  ...[-225, -160].flatMap((z) => box(-160, 510, -80, -72, z - 8, z + 8, 1.2, BRIGHT)),
  ...solid([[-160, 70, 8], [-140, 95, 8], [-40, 95, 9], [-40, -80, 7], [-160, -80, 7]], -85, 85, 6, DARK, [-100, 10]),
  ...band(-160, -40, -74, -62, -85, 85),
  ...box(-150, -52, 0, 70, 84, 88, 2, BLACK),
  ...slots(-140, -62, 58, 88, 6),
  ...front([[-150, -45], [-50, -45], [-150, -15], [-50, -15]], 85, 4.4),
  ...aside(round([[52, -40], [52, -36.4], [56, -36.4, 1], [56, -40]], BRIGHT)),
  ...box(-165, -135, 90, 330, -110, -60, 4, DARK),
  ...box(-165, -135, 268, 332, -112, 14, 5, DARK),
  ...band(-165, -135, 252, 262, -110, -60),
  ...at(aside(round([[0, -52], [16, -52, 1.5], [16, -76, 1], [24, -80, 1.5], [24, -128, 1], [34, -130, 1.5], [34, -135.5]], BRIGHT)), 0, DISC.y, DISC.z),
]

/** A chuck with its axis along y and its face at -12, which carries the jaws. `wide` is its radius. */
const body = (wide: number): Model => [
  ...round([[0, -13], [23, -13], [23, -12, 0.6], [wide * 0.62, -12], [wide * 0.62 + 0.6, -12.7], [wide * 0.62 + 2, -12.7], [wide * 0.62 + 2.6, -12], [wide - 3, -12, 0.5], [wide, -15, 0.5], [wide, -24.5]], BRIGHT, 96),
  ...round([[wide, -24.5], [wide - 1.6, -25.3], [wide - 1.6, -27], [wide, -27.8], [wide, -36, 2], [30, -36]], DARK, 96),
  ...round([[45, -36], [45, -41]], BRIGHT),
  ...circle(3, wide * 0.8 * UNIT, -12 * UNIT, 4.4 * UNIT, 0.5),
  ...circle(6, wide * 0.44 * UNIT, -12 * UNIT, 2.4 * UNIT, 0.5),
]
export const chuck = () => body(62)
export const smallChuck = () => body(54)

/** A jaw. Its x axis points outwards from the metal that it holds, which it touches at zero. */
export const jaw = (long: number) => (): Model => [
  ...solid([[0, 0, 1], [13, 0, 1.2], [13, -5, 0.4], [26, -5, 1.2], [26, -9.5, 0.4], [long, -9.5, 1.2], [long, -13], [0, -13]], -10, 10, 0.8, BRIGHT, [6, -11]),
  ...at(bolt(3.2), 20, -5, 0),
  ...box(3, long - 2, -14.5, -12, -6.5, 6.5, 0.4, DARK),
]

/** The column behind the work. Its origin is the point that the head tilts about, but it stays on the bed. */
export const column = (): Model => [
  ...box(-98, 98, -72, -58, -238, -148, 3, DARK),
  ...band(-98, 98, -69, -62, -238, -148),
  ...[-1, 1].flatMap((side) => [
    ...box(side * 73 - 18, side * 73 + 18, -60, 400, -215, -155, 5, DARK),
    ...box(side * 73 - 8, side * 73 + 8, -50, 384, -156, -149.5, 1.2, BRIGHT),
    ...front(Array.from({ length: 9 }, (_, i) => [side * 73, -34 + i * 50]), -149.5, 2.6),
  ]),
  ...box(-93, 93, 384, 414, -220, -146, 6, DARK),
  ...band(-93, 93, 391, 399, -220, -146),
  ...at(round([[0, 34], [20, 34, 2], [20, 0]], BLACK), 0, 414, -185),
  ...at(round([[0, 414], [6, 414], [6, -58], [0, -58]], KNURL, 28), 0, 0, -196),
]

/** The part that climbs the column. Its origin is the height of the head. */
export const saddle = (): Model => [
  ...box(-88, 88, -54, 70, -149, -132, 4, DARK),
  ...box(-54, 54, -54, 70, -214, -132, 4, DARK),
  ...front([[-76, -42], [-76, 8], [-76, 58], [76, -42], [76, 8], [76, 58]], -132, 4),
  ...box(-54.5, 54.5, -54.5, 54.5, -133, -128, 1.5, BLACK),
]

/** The arm that reaches forwards out of the saddle. */
export const ram = (): Model => [
  ...box(-48, 48, -48, 48, -300, -66, 3, BRIGHT),
  ...box(-54, 54, -54, 54, -72, -61, 3, DARK),
  ...front([[-46, -46], [46, -46], [-46, 46], [46, 46]], -61, 3.4),
  ...at(round([[46, 0], [46, 8], [52, 8, 1], [52, 0]], BLACK), 0, 0, -62, 1),
]

/** The tool head, with y towards the tip of the tool and z towards the viewer. */
export const head = (): Model => [
  ...solid([[-55, 40, 6], [55, 40, 6], [55, -46, 8], [42, -60, 8], [-42, -60, 8], [-55, -46, 8]], -55, 55, 5, YELLOW, [0, -5]),
  ...box(-55.4, 55.4, 28, 39, -55.4, 55.4, 1, STRIPES),
  ...box(-50, 50, 39, 52, -50, 50, 3, BLACK),
  ...at(round([[0, 6], [29, 6, 1.5], [31, 3.5, 1], [31, -1]], DARK), 0, -14, 55, 1),
  ...at(circle(6, 23 * UNIT, 6 * UNIT, 2.2 * UNIT), 0, -14, 55, 1),
  ...front([[-46, -46], [46, -46], [-46, 18], [46, 18]], 55, 3.4),
  ...at(round([[0, 2], [32, 2, 1], [32, -1]], DARK), 0, 0, -55, -1),
]

/** The end of the tool spindle. */
export const nose = (): Model => [
  ...round([[0, 70], [27, 70], [27, 69.2], [30, 69.2, 0.6], [32, 66, 0.8], [32, 51], [0, 51]], BRIGHT),
]

const mirrored = (model: Model): Model => {
  const out = [...model]
  for (let i = 0; i < out.length; i += 9) for (const k of [i, i + 1, i + 3, i + 4]) out[k] = -model[k]
  return out
}

const holder = (end = 30): Model => mirrored([
  ...round([[0, 0], [22, 0, 0.6], [22, -6, 0.6], [17, -8, 0.6], [17, -20, 0.6], [22, -21.5, 0.8], [22, -end, 1.4], [0, -end]], BLACK),
])
const nut = (): Model => mirrored([
  ...round([[13, -29], [14.6, -30, 0.4], [14.6, -39, 0.4], [13, -40]], KNURL, 48),
  ...round([[13, -40], [8, -42.5, 0.6], [0, -42.5]], BRIGHT, 48),
])

/** An insert, 4.8 thick, with its cutting face towards the viewer. */
const insert = (outline: Outline, middle: [number, number]): Model => [
  ...solid(outline, -4.8, 0, 0.12, YELLOW, middle),
  ...at(round([[0, 0.5], [2, 0.5, 0.2], [2, -0.2]], DARK, 28), middle[0], middle[1], 0, 1),
  ...at(round([[0, 0.55], [1, 0.55]], BLACK, 6), middle[0], middle[1], 0, 1),
]

/** Models of the tools. The origin is the end of the spindle, y points to the tip and z to the viewer. A broken tool has lost its edge. */
export function tool(kind: number, broken = false): Model {
  const { long, side } = TOOLS[kind]
  if (kind === TURN) {
    const edge = 12.9
    const [a, b] = [[-0.0872 * edge, -0.9962 * edge], [-0.9962 * edge, -0.0872 * edge]]
    return [
      ...holder(),
      ...box(-12, 12, 28, 60, -12, 12, 1, DARK),
      ...solid([[-12, 58], [-12, 62, 2], [0.5, 77.2, 1], [12.4, 78.3, 0.5], [11, 62, 1], [12, 58]], -12, -4.6, 0.6, DARK, [2, 66]),
      ...at(bolt(2.6), -5, 60, 5),
      ...(broken ? [] : insert([[side + b[0], long + b[1], 0.8], [side, long, 0.7], [side + a[0], long + a[1], 0.8], [side + a[0] + b[0], long + a[1] + b[1], 0.8]], [side + (a[0] + b[0]) / 2, long + (a[1] + b[1]) / 2])),
    ]
  }
  if (kind === THREAD) return [
    ...holder(),
    ...box(-12, 12, 28, 60, -12, 12, 1, DARK),
    ...solid([[-12, 58], [-12, 62, 2], [6, 73, 1], [14, 73.5, 1], [16, 70, 1], [12, 58]], -12, -4.6, 0.6, DARK, [4, 65]),
    ...insert([[side, long, 0.25], [side + 6.35, long - 11, 0.8], [side - 6.35, long - 11, 0.8]], [side, long - 7.4]),
  ]
  if (kind === GROOVE) return [
    ...holder(),
    ...box(-12, 12, 28, 55, -14, 12, 1, DARK),
    ...box(-1.15, 1.15, 40, 81, -26, -0.4, 0.3, BRIGHT),
    ...box(-6, 6, 44, 53, -24, 4, 1, BLACK),
    ...box(-1.5, 1.5, 78, long, -8, 0, 0.2, YELLOW),
  ]
  const { wide, teeth } = TOOLS[kind]
  const drill = kind !== MILL
  const from = 41
  const end = broken ? 58 : long
  return [
    ...holder(), ...nut(),
    ...at(mirrored(cutter((wide / 2) * UNIT, (end - from) * UNIT, teeth, false, drill && !broken ? 0.6 : 0)), 0, end, 0),
  ]
}

const FORKS = 8
/** The disc that holds the tools, with its axis along y and place 0 along +x. */
export const disc = (): Model => [
  ...round([[0, 5], [70, 5, 1], [72, 3, 1], [72, -3, 1], [70, -5, 1], [0, -5]], DARK, 96),
  ...round([[0, 15], [22, 15, 2], [26, 11, 2], [26, 4.8]], YELLOW),
  ...circle(6, 38 * UNIT, 5 * UNIT, 3 * UNIT),
  ...circle(16, 64 * UNIT, 5 * UNIT, 2 * UNIT),
  ...Array.from({ length: FORKS }, (_, i) => spun([
    ...box(66, 86.5, -5.6, 5.6, -26, 26, 1.4, BRIGHT),
    ...[-1, 1].flatMap((side) => [
      ...box(84, 120, -5, 5, side * 22.6 - 5, side * 22.6 + 5, 1.6, BRIGHT),
      ...at(bolt(1.8, i), 113, 5, side * 22.6),
    ]),
  ], (i / FORKS) * Math.PI * 2)).flat(),
]

/** The right headstock. Its origin is the jaw face, on the axis. */
export const right = (): Model => [
  ...solid([[40, 85, 9], [140, 85, 8], [160, 62, 8], [160, -72, 7], [40, -72, 7]], -80, 80, 6, DARK, [100, 0]),
  ...band(40, 160, -66, -54, -80, 80),
  ...box(56, 146, 0, 62, 79, 83, 2, BLACK),
  ...slots(66, 136, 50, 83, 5),
  ...front([[54, -40], [146, -40], [54, -14], [146, -14]], 80, 4.4),
]

export const TOOL_KINDS = [TURN, GROOVE, THREAD, DRILL, MILL, SMALL]
