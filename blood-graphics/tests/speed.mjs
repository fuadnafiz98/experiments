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
{
  const [state, goal, grid, next, bonds] = [4800 * 8, 4800 * 4, 24 ** 3, 4800, 44000].map(reserve)
  const count = call("atoms_lattice", goal, 0)
  const atoms = floats(goal)
  const values = floats(state)
  for (let i = count; i < 4800; i++) atoms[i * 4 + 3] = -1
  for (let i = 0; i < count; i++) values.set([...atoms.subarray(i * 4, i * 4 + 4), 0, 0, 0, 1], i * 8)
  let made = 0
  const run = (melt) => (i) => {
    if (i % (melt ? 3 : 12) === 0) made = call("atoms_bonds", state, grid, next, bonds, 3.02)
    call("atoms_step", state, goal, { at: bonds.at, count: made }, 1 / 60, i / 60, 0.4, melt)
  }
  measure("Atoms, crystal", run(0))
  measure("Atoms, liquid", run(1))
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
  const [field, cells, vertices, indices, counts] = [72 ** 3, 72 ** 3, 60000 * 3, 360000, 2].map(reserve)
  for (const count of [16, 24]) {
    const drops = reserve(count * 8)
    const values = floats(drops)
    for (let i = 0; i < count; i++) {
      const y = 1 - (2 * (i + 0.5)) / count
      const ring = Math.sqrt(1 - y * y)
      values.set([Math.cos(i * 2.4) * ring * 0.9, y * 0.9, Math.sin(i * 2.4) * ring * 0.9, 0.17 + 0.17 * ((i * 0.618) % 1), 0, 0, 0, (i * 0.37) % 1], i * 8)
    }
    measure(`Liquid metal, ${count} drops`, (i) => {
      call("liquid_step", drops, 1 / 60, i / 60, 0, 0, 0, 0)
      call("liquid_mesh", drops, field, cells, vertices, indices, counts)
    })
  }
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
