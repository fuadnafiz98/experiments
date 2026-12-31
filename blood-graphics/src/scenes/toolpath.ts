/** Plans how to cut a shape from a block, and what the machine does meanwhile. Lengths are in mm. */
export const BLOCK = 120
export const STOCK = 40
/** Height above the block where the tool travels between layers. */
const SAFE = 8

export type Tool = { name: string; width: number; ball: number; teeth: number; bite: number }

/** `bite` is what each tooth takes, in mm. */
export const TOOLS: Tool[] = [
  { name: "10 mm flat tool", width: 10, ball: 0, teeth: 3, bite: 0.06 },
  { name: "6 mm ball tool", width: 6, ball: 1, teeth: 2, bite: 0.05 },
]

/** Typical cutting speed in m/min, and energy that it takes to cut away 1 mm³, in J. */
export type Stock = { name: string; speed: number; energy: number; color: [number, number, number] }

export const STOCKS: Stock[] = [
  { name: "Aluminium", speed: 400, energy: 0.7, color: [0.86, 0.87, 0.89] },
  { name: "Brass", speed: 250, energy: 1.4, color: [0.9, 0.68, 0.3] },
  { name: "Steel", speed: 150, energy: 3, color: [0.6, 0.6, 0.62] },
  { name: "Titanium", speed: 60, energy: 3.5, color: [0.56, 0.52, 0.49] },
]

/** Turns per minute of the tool, and mm per second along its path. `speed` and `push` are shares of the usual cutting speed and of the usual bite of a tooth. */
export function pace(stock: Stock, tool: Tool, speed = 1, push = 1) {
  const turns = (stock.speed * speed * 1000) / (Math.PI * tool.width)
  return { turns, feed: (turns * tool.teeth * tool.bite * push) / 60 }
}

/** Four values per place: x, y, z and the number of the tool. `drop` gives the lowest safe height of a tool. */
export function plan(drop: (x: number, y: number, tool: Tool) => number, deepest = 17) {
  const moves: number[] = []
  const line = (y: number, back: boolean, tool: number, height: (x: number) => number) => {
    const out = TOOLS[tool].width / 2 + 1
    const steps = Math.round(BLOCK + out * 2)
    const places = Array.from({ length: steps + 1 }, (_, i) => -out + i)
    if (back) places.reverse()
    const last = moves.slice(-4)
    if (last.length && (last[3] !== tool || last[2] === SAFE || Math.abs(last[1] - y) > 7)) moves.push(last[0], last[1], SAFE, last[3], places[0], y, SAFE, tool)
    places.forEach((x, i) => {
      const z = height(x)
      const n = moves.length
      const straight = i > 1 && Math.abs(moves[n - 2] - z) < 0.0001 && Math.abs(moves[n - 6] - z) < 0.0001 && Math.abs(moves[n - 4] - moves[n - 8]) < 6
      if (straight) moves[n - 4] = x
      else {
        const before = moves[n - 2]
        const steep = i > 0 && Math.abs(z - before) > (tool ? 3 : 0.6)
        if (steep) moves.push(z > before ? moves[n - 4] : x, y, Math.max(z, before), tool)
        moves.push(x, y, z, tool)
      }
    })
  }
  const layers = Math.ceil(deepest / 4)
  const heights = (tool: Tool) => {
    const high = new Float32Array(SIDE * SIDE)
    for (let j = 0; j < SIDE; j++) for (let i = 0; i < SIDE; i++) high[j * SIDE + i] = drop(i - OUT, j - OUT, tool)
    return high
  }
  const flat = heights(TOOLS[0])
  for (let layer = 1; layer <= layers; layer++) {
    for (let row = 0; row <= 20; row++) line(row * 6, row % 2 === 1, 0, (x) => Math.max(-Math.min(deepest, layer * 4), drop(x, row * 6, TOOLS[0]) + (layer < layers ? 0.6 : 0)))
    if (layer < layers) around(moves, drop, flat, -layer * 4, 0, true)
  }
  for (const floor of floors(flat, deepest)) around(moves, drop, flat, floor, 0)
  for (let row = 0; row <= 80; row++) line(row * 1.5, row % 2 === 1, 1, (x) => Math.max(-deepest, drop(x, row * 1.5, TOOLS[1])))
  const high = heights(TOOLS[1])
  for (let level = 1.75; level < deepest - 1.6; level += 1.5) around(moves, drop, high, -level)
  for (const level of [1.1, 0.1]) around(moves, drop, high, level - deepest)
  return new Float32Array(moves)
}

/** The heights of the level areas, from the highest to the lowest. */
function floors(high: Float32Array, deepest: number) {
  const counts = new Map<number, number>()
  for (const value of high) {
    const level = Math.max(-deepest, Math.round(value * 100) / 100)
    if (value > -60 && Math.abs(value - level) < 0.001) counts.set(level, (counts.get(level) ?? 0) + 1)
  }
  return [...counts].filter(([level, count]) => count > 60 && level < -0.5).map(([level]) => level).sort((a, b) => b - a)
}

/** The heights of a tool are known every mm, and this far outside the block. */
const OUT = 4
const SIDE = BLOCK + OUT * 2 + 1

/** Follows every steep wall at one height, so that curved walls come out smooth. The flat tool runs along the foot of the wall, or cleans up one layer of a rough cut. */
function around(moves: number[], drop: (x: number, y: number, tool: Tool) => number, high: Float32Array, base: number, kind = 1, rough = false) {
  const tool = TOOLS[kind]
  const level = kind ? base : base + (rough ? -0.6 : 0.1)
  const places = new Map<number, number[]>()
  /** The place on the line between two neighbours where the tool stands at this height. */
  const place = (a: number, b: number) => {
    const key = Math.min(a, b) * 2 + (Math.abs(a - b) === 1 ? 0 : 1)
    const known = places.get(key)
    if (known) return key
    const [low, top] = high[a] < level ? [a, b] : [b, a]
    const [ax, ay, bx, by] = [low % SIDE, Math.floor(low / SIDE), top % SIDE, Math.floor(top / SIDE)]
    let [from, to] = [0, 1]
    for (let k = 0; k < 7; k++) {
      const t = (from + to) / 2
      if (drop(ax + (bx - ax) * t - OUT, ay + (by - ay) * t - OUT, tool) < level) from = t
      else to = t
    }
    places.set(key, [ax + (bx - ax) * from - OUT, ay + (by - ay) * from - OUT])
    return key
  }
  const links = new Map<number, number[]>()
  const link = (a: number, b: number) => {
    for (const [p, q] of [[a, b], [b, a]]) links.set(p, [...(links.get(p) ?? []), q])
  }
  for (let j = 1; j < SIDE; j++)
    for (let i = 1; i < SIDE; i++) {
      const ring = [(j - 1) * SIDE + i - 1, (j - 1) * SIDE + i, j * SIDE + i, j * SIDE + i - 1]
      const tall = ring.map((k) => high[k])
      const low = Math.min(...tall)
      const lower = !rough && low < level - (kind ? 2.5 : 0.3)
      if (Math.max(...tall) - low < 1.5 || low < -60 || lower) continue
      const cuts = ring.flatMap((k, n) => (high[k] < level !== high[ring[(n + 1) % 4]] < level ? [place(k, ring[(n + 1) % 4])] : []))
      for (let n = 1; n < cuts.length; n += 2) link(cuts[n - 1], cuts[n])
    }
  const left = new Set(links.keys())
  const lines: number[][] = []
  const walk = (start: number) => {
    const line = [start]
    left.delete(start)
    for (let next = links.get(start)!.find((k) => left.has(k)); next !== undefined; next = links.get(next)!.find((k) => left.has(k))) {
      line.push(next)
      left.delete(next)
    }
    if (line.length > 2 && links.get(start)!.includes(line[line.length - 1])) line.push(start)
    if (line.length > 3) lines.push(line)
  }
  for (const [key, ends] of links) if (ends.length === 1 && left.has(key)) walk(key)
  for (const key of links.keys()) if (left.has(key)) walk(key)
  const far = (key: number) => Math.hypot(places.get(key)![0] - moves[moves.length - 4], places.get(key)![1] - moves[moves.length - 3])
  while (lines.length) {
    const nearest = (line: number[]) => Math.min(far(line[0]), far(line[line.length - 1]))
    const best = lines.reduce((a, b, i) => (nearest(b) < nearest(lines[a]) ? i : a), 0)
    const [line] = lines.splice(best, 1)
    if (far(line[line.length - 1]) < far(line[0])) line.reverse()
    const [x, y] = places.get(line[0])!
    moves.push(moves[moves.length - 4], moves[moves.length - 3], SAFE, kind, x, y, SAFE, kind)
    for (const key of line) moves.push(...places.get(key)!, base, kind)
  }
  moves.push(moves[moves.length - 4], moves[moves.length - 3], SAFE, moves[moves.length - 1])
}

/** How fast the picture of the machine may gain or lose speed, in mm/s². */
export const HASTE = 50000

/** The highest speed at each place of a path, so that the machine slows down before a corner. */
export function corners(path: Float32Array) {
  const count = path.length / 4
  const most = new Float32Array(count).fill(1e6)
  const step = (i: number) => [0, 1, 2].map((k) => path[i * 4 + k] - path[i * 4 - 4 + k])
  const size = (v: number[]) => Math.hypot(...v)
  most[0] = most[count - 1] = 30
  for (let i = 1; i < count - 1; i++) {
    const [a, b] = [step(i), step(i + 1)]
    const along = (a[0] * b[0] + a[1] * b[1] + a[2] * b[2]) / (size(a) * size(b) || 1)
    if (along < 0.75) most[i] = along < 0.3 ? 200 : 600
    if (path[i * 4 + 3] !== path[i * 4 + 7]) most[i] = 30
  }
  for (let i = count - 1; i > 0; i--) most[i - 1] = Math.min(most[i - 1], Math.sqrt(most[i] ** 2 + 2 * HASTE * size(step(i))))
  return most
}
