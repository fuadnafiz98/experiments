import type { Vec3 } from "../engine/math"
import { DRILL, GROOVE, MILL, SMALL, THREAD, TOOLS, type Move } from "./turnplan.ts"

/** `force` is the push in N/mm² that a chip 1 mm thick needs, and `thin` how much harder thin chips are to cut (Kienzle).
 * `speed` is in m/min for turning, `heat` in MJ for each m³ and kelvin, `spread` in mm²/s. `chip` is how long a chip gets in mm before it breaks. */
export type Stock = { name: string; force: number; thin: number; speed: number; heat: number; spread: number; chip: number; color: Vec3 }
export const STOCKS: Stock[] = [
  { name: "Aluminium", force: 700, thin: 0.25, speed: 300, heat: 2.4, spread: 69, chip: 95, color: [0.86, 0.87, 0.89] },
  { name: "Brass", force: 780, thin: 0.18, speed: 220, heat: 3.2, spread: 34, chip: 7, color: [0.92, 0.7, 0.3] },
  { name: "Steel", force: 1700, thin: 0.25, speed: 180, heat: 3.6, spread: 12, chip: 26, color: [0.58, 0.585, 0.61] },
  { name: "Stainless", force: 2000, thin: 0.21, speed: 130, heat: 4, spread: 4, chip: 110, color: [0.66, 0.65, 0.63] },
  { name: "Titanium", force: 1400, thin: 0.23, speed: 55, heat: 2.3, spread: 2.9, chip: 18, color: [0.57, 0.53, 0.5] },
]
/** Turns a minute and kW that the spindles can give. */
export const MOST = { turns: 4000, tool: 12000, power: 7.5, toolPower: 3.7 }
export const NOSE = 0.8

export type Numbers = { turns: number; feed: number; force: number; power: number; rough: number; wide: number; thick: number; hot: number; limit: number }

/** What a cut asks of the machine. `radius` is where it cuts and `deep` how much it takes off, in mm. `speed` and `feed` are shares of the usual values. */
export function numbers(stock: Stock, move: Pick<Move, "tool" | "share" | "feed">, radius: number, deep: number, speed = 1, feed = 1): Numbers {
  const { teeth, wide } = TOOLS[move.tool]
  const f = move.feed * feed
  const turning = !teeth
  const across = turning ? Math.max(radius * 2, 2) : wide
  const turns = Math.min(turning ? MOST.turns : MOST.tool, (stock.speed * move.share * speed * 1000) / (Math.PI * across))
  const quick = (turns * Math.PI * across) / 1000
  const energy = (thick: number) => stock.force * Math.max(thick, 0.005) ** -stock.thin
  let [force, power, thick, width, rate] = [0, 0, f, deep, turns * f]
  if (move.tool === MILL) {
    thick = f * (2 / Math.PI)
    rate = turns * f * teeth
    power = (deep * wide * rate * energy(thick)) / 6e7
    force = (power * 6e4) / Math.max(quick, 1)
  } else if (move.tool === DRILL || move.tool === SMALL) {
    thick = (f / 2) * Math.sin((59 * Math.PI) / 180)
    width = wide / 2
    power = (((Math.PI * wide ** 2) / 4) * rate * energy(thick)) / 6e7
    force = 0.5 * energy(thick) * (wide / 2) * f
  } else {
    if (move.tool === THREAD) thick = 0.12
    else if (move.tool === GROOVE) width = wide
    else thick = f * Math.sin((95 * Math.PI) / 180)
    force = energy(thick) * thick * width
    power = (force * quick) / 6e4
  }
  const hot = ((0.4 * energy(thick)) / stock.heat) * Math.cbrt(((quick / 60) * (thick / 1000)) / (stock.spread * 1e-6))
  return { turns, feed: rate, force, power, rough: (1000 * f * f) / (32 * NOSE), wide: width, thick, hot, limit: turning ? MOST.power : MOST.toolPower }
}
