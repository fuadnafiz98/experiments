import { readFile } from "node:fs/promises"
import { pathToFileURL } from "node:url"

const file = process.argv[2] ? pathToFileURL(process.argv[2]) : new URL("../src/engine/kernels.wasm", import.meta.url)
const slowdown = Number(process.env.SLOWDOWN ?? 4)
const { instance } = await WebAssembly.instantiate(await readFile(file), {})
const { exports } = instance
exports.__wasm_call_ctors?.()

const reserve = (count) => {
  const at = exports.blood_alloc(count * 4, 16) >>> 0
  new Uint8Array(exports.memory.buffer, at, count * 4).fill(0)
  return { at, count }
}
const floats = ({ at, count }) => new Float32Array(exports.memory.buffer, at, count)
const call = (name, ...values) =>
  exports["blood_graphics_" + name](...values.flatMap((value) => (typeof value === "number" ? value : [value.at, value.count])))

const rows = []
function measure(name, work, frames = 240, warm = 60) {
  for (let i = 0; i < warm; i++) work(i)
  const times = []
  for (let i = 0; i < frames; i++) {
    const start = performance.now()
    work(warm + i)
    times.push(performance.now() - start)
  }
  times.sort((a, b) => a - b)
  const mean = times.reduce((sum, time) => sum + time, 0) / frames
  const worst = times[Math.floor(frames * 0.95)]
  rows.push({ work: name, "mean ms": +mean.toFixed(2), "95% ms": +worst.toFixed(2), [`mean ms, ${slowdown}x slower`]: +(mean * slowdown).toFixed(1) })
}

{
  const all = [0, 1, 2].map(() => reserve(524288))
  const packed = [0, 1].map(() => reserve(524288))
  call("attractor_scatter", ...all)
  const cut = (block, count) => ({ at: block.at, count })
  for (const [shape, name] of ["Aizawa", "Thomas", "Halvorsen", "Lorenz", "Dadras"].entries())
    measure(`Flow, ${name}, 192k`, () => call("attractor_step", shape, ...[...all, ...packed].map((block) => cut(block, 196608)), 0.0133), 120, 20)
}
for (const [structure, name] of ["aluminium", "magnesium", "Mg17Al12"].entries()) {
  const [goal, grid, near, work, rest, out] = [4800 * 4, 24 ** 3, 100000, 500000, 6, 3].map(reserve)
  const count = call("atoms_lattice", goal, structure)
  const [state, force, next] = [count * 8, count * 4, count].map(reserve)
  floats(rest).set([2.8351, 3.024, 3.2134, 4.75, 4.85, 4.95])
  for (let i = 0; i < count; i++) floats(state).set([...floats(goal).subarray(i * 4, i * 4 + 4), 0, 0, 0, 1], i * 8)
  let pairs
  const list = () => { pairs = { at: near.at, count: call("atoms_bonds", state, grid, next, near, 5.75) & ~3 } }
  list()
  call("atoms_warm", state, 600, 1)
  call("atoms_forces", state, force, pairs, work, rest)
  measure(`Atoms, ${name}, one step`, (i) => {
    if (i % 10 === 0) list()
    call("atoms_step", state, force, pairs, work, rest, out, 0.004, 400, 0.01)
  })
}
{
  const { BEAM, HOLE, Solid } = await import("../src/scenes/solid.ts")
  for (const [part, name] of [[HOLE, "plate"], [BEAM, "beam"]]) {
    const solid = new Solid({ reserve, call, floats: (block, count = block.count) => floats({ at: block.at, count }) })
    solid.begin(part, 1, 0.4)
    measure(`Stress solver, ${name}, one round`, () => solid.advance(solid.furthest, 1), 150, 10)
  }
}
{
  const planes = Array.from({ length: 6 }, () => reserve(480 * 288))
  const [phase, heat, cosine, sine, born, grain] = planes
  const image = reserve(480 * 288 * 2)
  call("dendrites_clear", ...planes, 1)
  for (let i = 0; i < 8; i++) call("dendrites_seed", phase, cosine, sine, grain, 40 + ((i * 0.755) % 1) * 400, 34 + ((i * 0.57) % 1) * 220, 3, i)
  let tick = 0
  measure("Dendrites, 4 steps", () => { for (let i = 0; i < 4; i++) call("dendrites_step", ...planes, 6, 0.24, 0.1, tick++) }, 400, 100)
  measure("Dendrites, image", () => call("dendrites_image", phase, heat, born, grain, image), 120, 20)
}
{
  const [table, swing, points] = [97 * 63 * 2, 63 * 4, 97 * 192 * 6].map(reserve)
  call("liquid_table", table)
  call("liquid_push", swing, 0.6, 0.8, 0, -1, 0.3)
  measure("Liquid metal", () => {
    call("liquid_step", swing, 1 / 60, 40, 0.01)
    call("liquid_surface", table, swing, points)
  })
}
{
  const block = reserve(64 ** 3 * 2)
  measure("Orbitals, 4 slices of 64", (i) => call("orbital_bake", block, 64, (i * 4) % 64, ((i * 4) % 64) + 4, 5 * 30, 5, 3, 2, 0.55))
}
{
  const table = reserve(256 * 128 * 4)
  measure("Black hole, table", () => call("hole_table", table, 256, 128, 20, 9), 60, 10)
}
console.table(rows)
