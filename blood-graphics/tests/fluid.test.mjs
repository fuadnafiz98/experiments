import assert from "node:assert/strict"
import { readFile } from "node:fs/promises"
import { test } from "node:test"
import { film } from "../src/scenes/film.ts"

const { instance } = await WebAssembly.instantiate(await readFile(new URL("../src/engine/kernels.wasm", import.meta.url)))
const wasm = instance.exports
wasm.__wasm_call_ctors?.()
const CELLS = 192
const plane = () => {
  const at = wasm.blood_alloc(CELLS * CELLS * 4, 16) >>> 0
  const block = { at, count: CELLS * CELLS, get values() { return new Float32Array(wasm.memory.buffer, at, CELLS * CELLS) } }
  block.values.fill(0)
  return block
}
const call = (name, ...values) => wasm["blood_graphics_" + name](...values.flatMap((value) => (typeof value === "number" ? [value] : [value.at, value.count])))
const run = (seconds, { heat, grade, lift, swirl = 0 }) => {
  const [u, v, a, b, p] = Array.from({ length: 5 }, plane)
  for (let i = 0; i < seconds * 60; i++) {
    call("ink_warm", heat, a, u, v, 1 / 60, 1, grade, lift)
    call("ink_step", u, v, a, b, p, 1 / 60, swirl, 1, 0, 0, 0)
  }
  return { u, v }
}
const height = (heat) => {
  let sum = 0
  let all = 0
  heat.values.forEach((value, i) => { sum += value * Math.floor(i / CELLS); all += value })
  return sum / all
}

test("warm fluid rises and heavy fluid sinks", () => {
  for (const [lift, way] of [[80, 1], [-80, -1]]) {
    const heat = plane()
    call("ink_pour", heat, 96, 96, 8, 1)
    const before = height(heat)
    run(1, { heat, grade: 0, lift })
    assert.ok((height(heat) - before) * way > 5, `${before} to ${height(heat)}`)
  }
})

test("a pan heated from below stirs itself and a layered film comes to rest", () => {
  const energy = (grade, lift) => {
    const heat = plane()
    call("ink_pour", heat, 96, 96, 8, 0.2)
    const { u, v } = run(4, { heat, grade, lift })
    return u.values.reduce((sum, value, i) => sum + value ** 2 + v.values[i] ** 2, 0)
  }
  assert.ok(energy(0.02, 80) > 5 * energy(0.02, -80))
})

test("strong swirl leaves no jagged pattern of single cells", () => {
  const [u, v, a, b, p] = Array.from({ length: 5 }, plane)
  for (let i = 0; i < 180; i++) {
    call("ink_stir", u, v, 96 + 40 * Math.sin(i / 20), 96 + 40 * Math.cos(i / 17), 90 * Math.cos(i / 20), -90 * Math.sin(i / 17), 7)
    call("ink_step", u, v, a, b, p, 1 / 60, 42, 0.996, 0, 0, 0)
  }
  const speeds = u.values
  let rough = 0
  let all = 0
  for (let j = 8; j < CELLS - 8; j++)
    for (let i = 8; i < CELLS - 8; i++) {
      const at = j * CELLS + i
      rough += (speeds[at] - (speeds[at - 1] + speeds[at + 1] + speeds[at - CELLS] + speeds[at + CELLS]) / 4) ** 2
      all += speeds[at] ** 2
    }
  assert.ok(rough / all < 0.15, `${rough / all}`)
})

test("a soap film is black when it vanishes, then white, then coloured", () => {
  assert.ok(Math.max(...film(5)) < 0.02)
  const white = film(100)
  assert.ok(Math.min(...white) > 0.8, `${white}`)
  const [red, green, blue] = film(200)
  assert.ok(blue > 2 * green && blue > red, `${[red, green, blue]}`)
  const thick = film(6000)
  assert.ok(Math.max(...thick) - Math.min(...thick) < 0.2, `${thick}`)
})

test("eddies break off behind a cylinder on one side and then the other", () => {
  const [u, v, a, b, p] = Array.from({ length: 5 }, plane)
  const solid = plane()
  const fast = plane()
  const rows = { at: fast.at, count: CELLS }
  fast.values.fill(60)
  solid.values.forEach((_, i, all) => { all[i] = Math.hypot((i % CELLS) - 58, Math.floor(i / CELLS) - 96) < 10 ? 1 : 0 })
  call("ink_blow", u, rows, 1, 1, CELLS - 1)
  let last = 0
  let turns = 0
  for (let i = 0; i < 1500; i++) {
    call("ink_blow", u, rows, 1, 1, 10)
    call("ink_blow", u, rows, 0.002, 1, CELLS - 1)
    if (i < 30) call("ink_stir", u, v, 78, 96, 60, 24, 4)
    for (const speed of [u, v]) call("ink_block", speed, solid)
    call("ink_step", u, v, a, b, p, 1 / 60, 9 * 0.42, 0.9997, 0, 0, 0)
    for (const speed of [u, v]) call("ink_block", speed, solid)
    const side = v.values[96 * CELLS + 100]
    if (i > 500 && Math.abs(side) > 6 && Math.sign(side) !== last) { last = Math.sign(side); turns++ }
  }
  assert.ok(turns >= 6, `${turns}`)
  assert.ok(Math.abs(u.values[96 * CELLS + 58]) < 0.001)
})
