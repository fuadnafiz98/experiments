import assert from "node:assert/strict"
import { readFile } from "node:fs/promises"
import { test } from "node:test"
import { growth, METALS, softening, springing } from "../src/scenes/alloys.ts"
import { BEAM, concentration, HIGH, HOLE, LONG, NOTCH, SLOT, Solid, THICK } from "../src/scenes/solid.ts"

const module = await WebAssembly.compile(await readFile(new URL("../src/engine/kernels.wasm", import.meta.url)))
const [SOFT, AGED, GLASS] = ["6061 soft", "6061 aged", "Glass"].map((name) => METALS.findIndex((metal) => metal.name === name))

function open(part, metal, size) {
  const { exports } = new WebAssembly.Instance(module, {})
  exports.__wasm_call_ctors?.()
  const solid = new Solid({
    reserve: (count) => ({ at: exports.blood_alloc(count * 4, 16) >>> 0, count }),
    floats: ({ at, count }, some = count) => new Float32Array(exports.memory.buffer, at, some),
    call: (name, ...values) => exports["blood_graphics_" + name](...values.flatMap((value) => (typeof value === "number" ? value : [value.at, value.count]))),
  })
  solid.begin(part, metal, size)
  return solid
}

function reach(solid, goal, calls = 700) {
  for (let i = 0; i < calls && Math.abs(goal - solid.travel) > solid.furthest * 2e-5; i++) solid.advance(goal, 2)
  assert.ok(Math.abs(goal - solid.travel) <= solid.furthest * 1e-4, `stopped at ${solid.travel} of ${goal}`)
}

const mises = (x, y, t) => Math.sqrt(x * x - x * y + y * y + 3 * t * t)

for (const [name, part] of [["hole", HOLE], ["slot", SLOT], ["notch", NOTCH]])
  for (const size of [0.1, 0.3, 0.5])
    test(`the stress at the edge of a ${name} of ${size * 100}% matches the handbook`, () => {
      const solid = open(part, AGED, size)
      reach(solid, solid.furthest * 0.01)
      const factor = solid.stresses[solid.section[0] * 4 + 1] / solid.nominal
      const table = concentration(part, size)
      assert.ok(Math.abs(factor / table - 1) < 0.03, `${factor} against ${table}`)
    })

for (const size of [0.1, 0.3, 0.6])
  test(`a beam of ${size * 40} mm bends as beam theory says`, () => {
    const solid = open(BEAM, AGED, size)
    reach(solid, solid.furthest * 0.05)
    const [high, stiff] = [2 * solid.cut, METALS[AGED].stiffness * 1000]
    const force = Math.abs(solid.force)
    const bend = (4 * force * LONG ** 3) / (stiff * THICK * high ** 3)
    const shear = (1.2 * force * LONG * 2 * 1.33) / (stiff * THICK * high)
    assert.ok(Math.abs(solid.travel / (bend + shear) - 1) < 0.03, `${solid.travel} against ${bend + shear}`)
  })

for (const [name, part] of [["hole", HOLE], ["slot", SLOT], ["notch", NOTCH], ["beam", BEAM]])
  test(`a ${name} yields, hardens and stays bent after the load is gone`, () => {
    const solid = open(part, SOFT, 0.4)
    const { yield: limit, peak, stretch } = METALS[SOFT]
    reach(solid, solid.furthest * 0.6)
    assert.ok(solid.strain > 0.005)
    const harden = (peak * (1 + (stretch / 100) * 0.7) - limit) / ((stretch / 100) * 0.7)
    const { stresses } = solid
    for (let i = 0; i < stresses.length; i += 4) assert.ok(mises(...stresses.subarray(i, i + 3)) < (limit + harden * solid.strain) * 1.15 + 2)
    const far = solid.travel
    for (let i = 0; i < 700 && solid.force * Math.sign(far) > 0; i++) solid.advance(0, 1)
    assert.ok(solid.travel > far * 0.2, `came back to ${solid.travel} from ${far}`)
  })

test("glass springs back and reaches its strength within the range of the machine", () => {
  for (const part of [HOLE, SLOT, NOTCH, BEAM])
    for (const size of [0.1, 0.6]) {
      const solid = open(part, GLASS, size)
      reach(solid, solid.furthest)
      let most = 0
      for (let i = 0; i < solid.stresses.length; i++) if (i % 4 < 2) most = Math.max(most, solid.stresses[i])
      assert.ok(most > METALS[GLASS].peak, `${part} ${size}: ${most}`)
      assert.equal(solid.strain, 0)
      const pull = Math.abs(solid.force)
      reach(solid, 0)
      assert.ok(Math.abs(solid.force) < pull * 0.01)
    }
})

function warm(solid, oven, calls = 900) {
  for (let i = 0; i < calls && Math.abs(oven - solid.celsius) > 0.3; i++) solid.advance(solid.travel, 2, oven)
  assert.ok(Math.abs(oven - solid.celsius) <= 0.3, `stopped at ${solid.celsius} °C`)
}

test("heat pushes on a held plate as hard as squeezing it back would", () => {
  const cold = open(HOLE, AGED, 0.3)
  reach(cold, cold.furthest * 0.01)
  const stiff = cold.force / (2 * cold.travel)
  const hot = open(HOLE, AGED, 0.3)
  warm(hot, 80)
  const wanted = -stiff * springing(METALS[AGED], 80) * growth(METALS[AGED], 80) * 2 * HIGH
  assert.ok(Math.abs(hot.force / wanted - 1) < 0.03, `${hot.force} against ${wanted}`)
})

test("heat does not load a beam that is free to grow, and makes it weaker", () => {
  const force = [20, 200].map((oven) => {
    const solid = open(BEAM, AGED, 0.4)
    warm(solid, oven)
    assert.ok(Math.abs(solid.force) < 5, String(solid.force))
    reach(solid, solid.furthest * 0.05)
    return Math.abs(solid.force)
  })
  assert.ok(Math.abs(force[1] / force[0] - springing(METALS[AGED], 200)) < 0.03, String(force))
})

test("a held plate yields when it is heated far enough and is pulled when it cools again", () => {
  const solid = open(HOLE, AGED, 0.4)
  warm(solid, 400)
  assert.ok(solid.force < 0 && solid.strain > 0.002)
  warm(solid, 20)
  assert.ok(solid.force > 0)
  assert.ok(Math.abs(solid.limit / METALS[AGED].yield - METALS[AGED].keeps) < 0.01)
})

test("strength and stiffness only fall with heat", () => {
  for (const metal of METALS)
    for (let celsius = 30; celsius <= 450; celsius += 10) {
      assert.ok(softening(metal, celsius) <= softening(metal, celsius - 10))
      assert.ok(springing(metal, celsius) <= springing(metal, celsius - 10))
    }
})

test("a stretched plate springs back in a straight line and keeps the rest", () => {
  const solid = open(HOLE, AGED, 0.4)
  reach(solid, solid.furthest * 0.01)
  const stiff = solid.force / solid.travel
  reach(solid, solid.furthest * 0.6)
  const goal = solid.travel - solid.force / stiff
  const pull = solid.force
  reach(solid, goal)
  assert.ok(Math.abs(solid.force) < pull * 0.02, `${solid.force} of ${pull}`)
  assert.ok(goal > solid.furthest * 0.1)
})
