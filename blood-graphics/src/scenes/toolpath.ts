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

/** Turns per minute of the tool, and mm per second along its path. */
export function pace(stock: Stock, tool: Tool) {
  const turns = (stock.speed * 1000) / (Math.PI * tool.width)
  return { turns, feed: (turns * tool.teeth * tool.bite) / 60 }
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
    if (last.length && (last[3] !== tool || Math.abs(last[1] - y) > 7)) moves.push(last[0], last[1], SAFE, last[3], places[0], y, SAFE, tool)
    places.forEach((x, i) => {
      const z = height(x)
      const n = moves.length
      const straight = i > 1 && Math.abs(moves[n - 2] - z) < 0.0001 && Math.abs(moves[n - 6] - z) < 0.0001 && Math.abs(moves[n - 4] - moves[n - 8]) < 6
      if (straight) moves[n - 4] = x
      else moves.push(x, y, z, tool)
    })
  }
  const layers = Math.ceil(deepest / 4)
  for (let layer = 1; layer <= layers; layer++)
    for (let row = 0; row <= 20; row++) line(row * 6, row % 2 === 1, 0, (x) => Math.max(-Math.min(deepest, layer * 4), drop(x, row * 6, TOOLS[0]) + 0.6))
  for (let row = 0; row <= 80; row++) line(row * 1.5, row % 2 === 1, 1, (x) => Math.max(-deepest, drop(x, row * 1.5, TOOLS[1])))
  return new Float32Array(moves)
}
