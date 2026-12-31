import assert from "node:assert/strict"
import { test } from "node:test"
import { anvil, ball, bed, BRIGHT, hammer, lowerGrip, lowerPlate, ram, turned, plateFoot, plateTop, pusher, upperGrip, upperPlate, wall } from "../src/scenes/parts.ts"

import * as maker from "../src/scenes/turnparts.ts"
import * as press from "../src/scenes/pressparts.ts"
import * as frames from "../src/scenes/frames.ts"
import { TOOLS } from "../src/scenes/turnplan.ts"

const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]
const less = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]]

/** Looks at a model along parallel rays and counts the places where the inside of a wall comes first. A few rays meet the seams of a large model. */
function holes(model, turn, rise, low, high) {
  const towards = [-Math.cos(rise) * Math.cos(turn), -Math.sin(rise), -Math.cos(rise) * Math.sin(turn)]
  const side = [-Math.sin(turn), 0, Math.cos(turn)]
  const up = cross(side, towards)
  const step = 0.19
  const nearest = new Map()
  for (let i = 0; i < model.length; i += 27) {
    const [a, b, c] = [0, 9, 18].map((k) => model.slice(i + k, i + k + 3))
    const flat = [a, b, c].map((p) => [dot(p, side) / step, dot(p, up) / step, dot(p, towards)])
    const area = (flat[1][0] - flat[0][0]) * (flat[2][1] - flat[0][1]) - (flat[2][0] - flat[0][0]) * (flat[1][1] - flat[0][1])
    if (Math.abs(area) < 1e-7) continue
    const way = [0, 9, 18].reduce((sum, k) => sum + dot(model.slice(i + k + 3, i + k + 6), towards), 0) / 3
    const range = [0, 1].map((k) => [Math.ceil(Math.min(...flat.map((p) => p[k])) - 0.37), Math.floor(Math.max(...flat.map((p) => p[k])) - 0.37)])
    for (let x = range[0][0]; x <= range[0][1]; x++)
      for (let y = range[1][0]; y <= range[1][1]; y++) {
        const [p, q] = [x + 0.37, y + 0.37]
        const s = ((p - flat[0][0]) * (flat[2][1] - flat[0][1]) - (flat[2][0] - flat[0][0]) * (q - flat[0][1])) / area
        const t = ((flat[1][0] - flat[0][0]) * (q - flat[0][1]) - (p - flat[0][0]) * (flat[1][1] - flat[0][1])) / area
        if (s < 0 || t < 0 || s + t > 1) continue
        const far = flat[0][2] + s * (flat[1][2] - flat[0][2]) + t * (flat[2][2] - flat[0][2])
        const key = x * 100003 + y
        const height = a[1] + s * (b[1] - a[1]) + t * (c[1] - a[1])
        if (!nearest.has(key) || nearest.get(key)[0] > far) nearest.set(key, [far, way, height])
      }
  }
  return [...nearest.values()].filter(([, way, height]) => way > 0.12 && height > low && height < high)
}

const specimen = turned([[0, 21], [5.4, 21], [5.4, -21], [0, -21]], BRIGHT, 48)
const machines = {
  "upper grip": [[...upperGrip(), ...specimen], -0.6],
  "lower grip": [[...lowerGrip(), ...specimen], 0.05],
  hammer: [hammer(), -0.9],
  ram: [ram(), -0.9],
  "upper plate": [upperPlate(), -0.9],
  "ball holder": [ball(5), -0.9],
  "lower plate": [lowerPlate(11), 0.05],
  "crush support": [lowerPlate(13), 0.05],
  "bend support": [anvil(2, 6), 0.05],
  "impact support": [anvil(1.7, 6), 0.05],
  bed: [bed(0, 23), 0.05],
  "upper plate clamp": [plateTop(), -0.9],
  "lower plate clamp": [plateFoot(), 0.05],
  "beam wall": [wall(), 0.05],
  "beam pusher": [pusher(), -0.9],
  "milling stand": [frames.stand(), 0.05],
  "milling beam": [frames.beam(), -0.9],
  "milling carriage": [frames.carriage(), -0.9],
  "milling arm": [frames.arm(), -0.9],
  "milling holder": [frames.holder(), -0.9],
  "milling vise": [frames.vise(), 0.05],
  "sheet press": [press.frame(), 0.05],
  "sheet press punch": [press.punch(), -0.9],
  "sheet press sleeve": [press.sleeve(), -0.9],
  "crash stop plate": [frames.plate(), 0.05],
  "crash stop rollers": [frames.conveyor(), 0.05],
  "part maker, base": [maker.base(), 0.05],
  "part maker, column": [maker.column(), 0.05],
  "part maker, saddle": [maker.saddle(), -0.9],
  "part maker, ram": [maker.ram(), -0.9],
  "part maker, head": [[...maker.head(), ...maker.nose()], -0.9],
  "part maker, right side": [maker.right(), 0.05],
  "part maker, tool wheel": [maker.disc(), -0.9],
  "part maker, large jaw": [maker.jaw(38)(), 0.05],
  "part maker, small jaw": [maker.jaw(34)(), 0.05],
  ...Object.fromEntries(TOOLS.map(({ name }, kind) => [`part maker, ${name}`, [maker.tool(kind), -0.6]])),
}

for (const [name, [model, lowest]] of Object.entries(machines))
  test(`the ${name} has no open side`, () => {
    for (let rise = lowest; rise < 1.55; rise += 0.29)
      for (const turn of [0.1, 0.9, 2.3]) {
        const seen = holes(model, turn, rise, -30, 55)
        assert.ok(seen.length < Math.max(3, model.length / 27 / 2500), `${seen.length} open places near height ${seen[0]?.[2].toFixed(1)} from ${rise.toFixed(2)}`)
      }
  })
