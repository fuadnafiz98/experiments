import assert from "node:assert/strict"
import { readFile } from "node:fs/promises"
import { test } from "node:test"
import { Kernel } from "../src/engine/kernel.ts"
import { BLOCK, corners, HASTE, pace, plan, STOCKS, TOOLS } from "../src/scenes/toolpath.ts"
import { BEND, DISC_MASS, HEAVY, LONG, Rotating } from "../src/scenes/rotating.ts"

const kernel = await Kernel.load(await WebAssembly.compile(await readFile(new URL("../src/engine/kernels.wasm", import.meta.url))))
const CELLS = 240

test("milling takes away the metal that the tool passes through", () => {
  const block = kernel.reserve(CELLS * CELLS)
  const volume = kernel.call("mill_sweep", block, -10, 60, -4, 130, 60, -4, 5, 0)
  assert.ok(Math.abs(volume / (BLOCK * (10 + 4 / 12) * 4) - 1) < 0.02, `${volume}`)
  assert.equal(kernel.call("mill_sweep", block, -10, 60, -4, 130, 60, -4, 5, 0), 0)
})

test("the planned path stays within 1 mm of every steep wall and never goes deeper", () => {
  for (const kind of [0, 1, 2]) {
    const shape = kernel.reserve(CELLS * CELLS)
    const block = kernel.reserve(CELLS * CELLS)
    kernel.call("mill_shape", kind, shape)
    const moves = plan((x, y, tool) => kernel.call("mill_drop", shape, x, y, tool.width / 2, tool.ball))
    for (let i = 4; i < moves.length; i += 4) {
      if (moves[i + 3] !== moves[i - 1]) continue
      const tool = TOOLS[moves[i + 3]]
      kernel.call("mill_sweep", block, ...moves.slice(i - 4, i - 1), ...moves.slice(i, i + 3), tool.width / 2, tool.ball)
    }
    const [want, got] = [kernel.floats(shape), kernel.floats(block)]
    let deep = 0
    let near = 0
    for (let i = 0; i < want.length; i++) {
      const [x, y] = [i % CELLS, Math.floor(i / CELLS)]
      let low = 0
      for (let b = Math.max(0, y - 2); b <= Math.min(CELLS - 1, y + 2); b++)
        for (let a = Math.max(0, x - 2); a <= Math.min(CELLS - 1, x + 2); a++) low = Math.min(low, want[b * CELLS + a])
      if (got[i] < low - 0.1) deep++
      if (Math.abs(got[i] - want[i]) < 0.3) near++
    }
    assert.equal(deep, 0, `shape ${kind}: ${deep} cells too deep`)
    assert.ok(near / want.length > 0.7, `shape ${kind}: ${near / want.length} right`)
  }
})

test("the finished rim of the turbine is round", () => {
  const shape = kernel.reserve(CELLS * CELLS)
  const block = kernel.reserve(CELLS * CELLS)
  kernel.call("mill_shape", 0, shape)
  const moves = plan((x, y, tool) => kernel.call("mill_drop", shape, x, y, tool.width / 2, tool.ball))
  for (let i = 4; i < moves.length; i += 4) {
    if (moves[i + 3] !== moves[i - 1]) continue
    const tool = TOOLS[moves[i + 3]]
    kernel.call("mill_sweep", block, ...moves.slice(i - 4, i - 1), ...moves.slice(i, i + 3), tool.width / 2, tool.ball)
  }
  const got = kernel.floats(block)
  const high = (r, angle) => {
    const [x, y] = [(60 + Math.cos(angle) * r) * 2 - 0.5, (60 + Math.sin(angle) * r) * 2 - 0.5]
    const [i, j] = [Math.floor(x), Math.floor(y)]
    const row = (k) => got[k * CELLS + i] * (1 - x + i) + got[k * CELLS + i + 1] * (x - i)
    return row(j) * (1 - y + j) + row(j + 1) * (y - j)
  }
  for (let n = 0; n < 360; n++) {
    const angle = (n * Math.PI) / 180
    let r = 57
    while (high(r, angle) > -13 && r < 59.7) r += 0.01
    assert.ok(Math.abs(r - 58.83) < 0.1, `${r.toFixed(2)} mm at ${n} degrees`)
  }
})

test("cutting speeds give the turns of the tool", () => {
  const { turns, feed } = pace(STOCKS[0], TOOLS[0])
  const other = pace(STOCKS[0], TOOLS[0], 1.5, 0.5)
  assert.ok(Math.abs(other.turns / turns - 1.5) < 1e-9 && Math.abs(other.feed / feed - 0.75) < 1e-9)
  assert.ok(Math.abs(turns - 12732) < 2)
  assert.ok(Math.abs(feed - 38.2) < 0.1)
})

const peak = (shaft, from, to, step) => {
  let best = [0, 0]
  for (let rpm = from; rpm < to; rpm += step) {
    const wide = shaft.widest(rpm)
    if (wide > best[1]) best = [rpm, wide]
  }
  return best[0]
}

test("a plain shaft shakes most at the speed from beam theory", () => {
  const shaft = new Rotating(kernel)
  shaft.load({ discs: [], weights: [], stiff: 1e12, damping: 0, held: [0, 16] })
  const parts = kernel.floats(shaft.parts)
  parts[8 * 6 + 4] = 1e-5
  const theory = (Math.PI ** 2 * Math.sqrt(BEND / (HEAVY * LONG ** 4)) * 30) / Math.PI
  const found = peak(shaft, theory * 0.9, theory * 1.1, 2)
  assert.ok(Math.abs(found / theory - 1) < 0.01, `${found} against ${theory}`)
})

test("above the critical speed a disc turns around its centre of mass", () => {
  const shaft = new Rotating(kernel)
  const weight = 2e-4
  shaft.load({ discs: [8], weights: [[weight, 0]], stiff: 5e7, damping: 2000 })
  const critical = peak(shaft, 1000, 6000, 10)
  const below = shaft.at(critical * 0.4)[8 * 4]
  assert.ok(below > 0)
  const real = shaft.at(critical * 2.2)[8 * 4]
  assert.ok(real < 0 && -real > (weight / DISC_MASS) * 0.5 && -real < (weight / DISC_MASS) * 1.5, `${real} against ${weight / DISC_MASS}`)
})

test("a drop on the bay keeps the amount of water and sends out waves at the right speed", () => {
  const SIDE = 384
  const [high, rise, solid] = [0, 0, 0].map(() => kernel.reserve(SIDE * SIDE))
  kernel.call("bay_dip", high, 192, 192, 3, 0.1)
  const level = kernel.floats(high)
  const sum = level.reduce((total, value) => total + value, 0)
  const moved = level.reduce((total, value) => total + Math.abs(value), 0)
  assert.ok(Math.abs(sum) < moved * 0.01, `${sum} of ${moved}`)
  for (let i = 0; i < 100; i++) kernel.call("bay_wave", high, rise, solid, 0.25, 1)
  let front = 0
  for (let i = 0; i < 90; i++) if (Math.abs(level[192 * SIDE + 192 + i]) > 0.0015) front = i
  assert.ok(front > 42 && front < 62, `front at ${front}`)
  assert.ok(level.every((value) => Math.abs(value) < 0.1))
})

test("water sounds are clean and their loops have no seam", () => {
  const loops = [["sound_sea", 16000, 12, [16000, 5]], ["sound_water", 22050, 8, [22050, 90, 260, 1500, 8, 1, 11]], ["sound_water", 22050, 6, [22050, 1500, 420, 4200, 6, 1, 77]]]
  for (const [name, rate, seconds, rest] of loops) {
    const out = kernel.reserve(rate * seconds)
    kernel.call(name, out, ...rest)
    const samples = kernel.floats(out)
    let largest = 0
    for (let i = 1; i < samples.length; i++) largest = Math.max(largest, Math.abs(samples[i] - samples[i - 1]))
    assert.ok(samples.every((value) => Math.abs(value) <= 0.901))
    assert.ok(Math.abs(samples[0] - samples[samples.length - 1]) <= largest, name)
  }
})

test("the milling machine has time to slow down before every corner", () => {
  const path = plan(() => -5)
  const most = corners(path)
  let slow = 0
  for (let i = 1; i < most.length; i++) {
    const far = Math.hypot(...[0, 1, 2].map((k) => path[i * 4 + k] - path[i * 4 - 4 + k]))
    assert.ok(most[i - 1] ** 2 <= most[i] ** 2 + 2 * HASTE * far * 1.001 + 1, `place ${i}`)
    if (path[i * 4 + 3] !== path[i * 4 - 1]) assert.ok(most[i - 1] <= 30, "the machine stands before a tool change")
    if (most[i] <= 200) slow++
  }
  assert.ok(slow > 100, "it slows down at the end of every row")
})
