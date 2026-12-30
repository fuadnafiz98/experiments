import assert from "node:assert/strict"
import { readFile } from "node:fs/promises"
import { test } from "node:test"
import { Kernel } from "../src/engine/kernel.ts"
import { Carving, NX, NY, PLANS } from "../src/scenes/carving.ts"
import { BUMPERS, crash, STEEL } from "../src/scenes/crash.ts"
import { readMesh, Tetra } from "../src/scenes/tetra.ts"

const file = (path) => readFile(new URL(path, import.meta.url))
const module = await WebAssembly.compile(await file("../src/engine/kernels.wasm"))
const near = (value, wanted, share, name) => assert.ok(Math.abs(value / wanted - 1) < share, `${name}: ${value} instead of ${wanted}`)

async function solved(path, poisson) {
  const tetra = new Tetra(await Kernel.load(module))
  const bytes = await file(path)
  for (const _ of tetra.solve(readMesh(bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.length)), poisson));
  return tetra
}

test("a beam bends, weighs and swings as beam theory says", async () => {
  const beam = await solved("beam.bin", 0.33)
  near(beam.weight, 120 * 20 * 20, 1e-4, "volume in mm3")
  const [force, stiff, long, thick] = [1000, 69000, 120, 20]
  const bending = (force * long ** 3) / (3 * stiff * (thick ** 4 / 12))
  const sliding = (force * long) / ((5 / 6) * (stiff / 2.66) * thick ** 2)
  const shares = beam.steady([0, -force / stiff, 0])
  const moved = shares.reduce((all, q, m) => all - q * beam.drives[m][1], 0)
  near(moved, bending + sliding, 0.02, "movement in mm")
  const first = Math.sqrt((beam.squares[0] * stiff) / 2.7e-9) / (2 * Math.PI)
  near(first, ((1.875 ** 2 / (2 * Math.PI)) * Math.sqrt((stiff * thick ** 2) / 12 / 2.7e-9)) / long ** 2, 0.03, "first swing in Hz")
})

for (const name of ["girder", "wrench", "bracket", "wheel", "stop"])
  test(`the ${name} answers twice the force with twice the stress`, async () => {
    const part = await solved(`../src/meshes/${name}.bin`, 0.3)
    const one = part.bend(part.steady([0, -1, 0]))
    assert.ok(one > 0 && Number.isFinite(one))
    near(part.bend(part.steady([0, -2, 0])), 2 * one, 1e-4, "stress")
  })

test("the blow on the stop gives back the momentum of the parcel", async () => {
  const stop = await solved("../src/meshes/stop.bin", STEEL.poisson)
  const blows = BUMPERS.map((_, i) => crash(stop, 20, 10, i))
  for (const blow of blows) {
    const push = blow.force.reduce((all, force) => all + force, 0) * 1e-5
    const last = blow.parcel.length - 1
    const away = ((blow.parcel[last - 20] - blow.parcel[last]) / (20 * 1e-5)) / 1000
    near(push, 10 * (20 / 60 + away), 0.02, "push in Ns")
    assert.ok(away > 0 && away <= 20 / 60 + 1e-6, "the parcel leaves more slowly than it came")
  }
  assert.ok(blows[1].most < blows[0].most * 0.6, "urethane softens the blow")
  assert.ok(blows[1].end > blows[0].end, "and makes it longer")
})

for (const plan of PLANS)
  test(`${plan.name} settles as one connected part with the wanted metal`, async () => {
    const kernel = await Kernel.load(module)
    const carving = new Carving(kernel)
    carving.begin(plan, plan.holes.flatMap((hole) => (hole.pull ? [hole.pull] : [])))
    while (!carving.settled && carving.round < 200) for (const _ of carving.advance(0.4));
    assert.ok(carving.settled && carving.round < 150, `${carving.round} rounds`)
    near(carving.share, 0.4, 0.015, "share")
    assert.ok(carving.work > carving.history[0], "less metal is softer")
    const wide = NX + 1
    const picture = kernel.floats(carving.picture)
    const full = (n) => picture[n * 4] > 0.5
    const seen = new Set()
    const all = [...Array(wide * (NY + 1)).keys()].filter(full)
    const next = [all[0]]
    while (next.length) {
      const n = next.pop()
      if (n < 0 || n >= wide * (NY + 1) || seen.has(n) || !full(n)) continue
      seen.add(n)
      next.push(n - 1, n + 1, n - wide, n + wide)
    }
    assert.ok(seen.size > all.length * 0.995, `${all.length - seen.size} of ${all.length} places are loose`)
  })
