import assert from "node:assert/strict"
import { readFile } from "node:fs/promises"
import { test } from "node:test"
import { Kernel } from "../src/engine/kernel.ts"
import { Aero, around, chord, FLAP_SHAPE, front, lowered, MAIN, mainOutline, flapOutline, PIVOT, PLACES, Search, SPAN } from "../src/scenes/aero.ts"
import { cover, flapModel, flat, frame, hinges, post, rods } from "../src/scenes/wingparts.ts"

const kernel = await Kernel.load(await WebAssembly.compile(await readFile(new URL("../src/engine/kernels.wasm", import.meta.url))))
const aero = new Aero(kernel)
const BAD = { angle: 14, flap: 40, twist: 2, mach: 0.72 }

function section(camber, thick) {
  const [corners, out, matrix, table] = [212, 1148, 106 * 108, 205].map((count) => kernel.reserve(count))
  kernel.floats(corners).set([...around(MAIN, camber, thick), ...around(40, ...FLAP_SHAPE)].flat())
  kernel.call("wing_solve", corners, 0, out, matrix)
  kernel.call("wing_polar", out, 0, 3e6, 0, table)
  const values = kernel.floats(table)
  return (angle) => ({ lift: values[(angle + 10) * 5], drag: values[(angle + 10) * 5 + 1], free: values[(angle + 10) * 5 + 4] })
}

test("a thin section without friction lifts as thin aerofoil theory says", () => {
  const thin = section(0, 0.02)
  const slope = ((thin(4).free - thin(-4).free) / 8) * (180 / Math.PI)
  assert.ok(Math.abs(slope / (2 * Math.PI * 1.0155) - 1) < 0.03, `${slope}`)
  assert.ok(Math.abs(section(0, 0.12)(0).free) < 0.002)
})

test("lift and drag of known sections match NeuralFoil at a Reynolds number of 3 million", () => {
  const known = [[0, 0.12, [0, 0.443, 0.894, 1.303], [0.0051, 0.0063, 0.0092, 0.0137]], [0.04, 0.12, [0.488, 0.931, 1.324, 1.63], [0.0059, 0.0059, 0.011, 0.0175]]]
  for (const [camber, thick, lifts, drags] of known) {
    const at = section(camber, thick)
    ;[0, 4, 8, 12].forEach((angle, i) => {
      assert.ok(Math.abs(at(angle).lift - lifts[i]) < 0.07, `lift ${at(angle).lift} for ${lifts[i]}`)
      assert.ok(Math.abs(at(angle).drag - drags[i]) < 0.0016, `drag ${at(angle).drag} for ${drags[i]}`)
    })
  }
})

test("a wing with an elliptical outline has the drag of lifting line theory", () => {
  const [plan, air, whole, table] = [PLACES * 6, PLACES * 7, 5, 205].map((count) => kernel.reserve(count))
  const values = kernel.floats(table)
  for (let k = 0; k < 41; k++) values.set([(k - 10) * (Math.PI / 180) * 2 * Math.PI, 0, 1, 1, 0], k * 5)
  const span = 4
  for (let i = 0; i < PLACES; i++) {
    const [low, high] = [Aero.edge(i), Aero.edge(i + 1)]
    const at = (low + high) / 2
    kernel.floats(plan).set([at * span, (high - low) * span, Math.sqrt(1 - at * at), 1, 0, 0], i * 6)
  }
  kernel.call("wing_load", table, table, plan, 5 * (Math.PI / 180), 0.05, air, whole)
  const [lift, , trailing] = kernel.floats(whole)
  const slender = (2 * span) / (Math.PI / 4)
  assert.ok(Math.abs(lift / ((2 * Math.PI * 5 * (Math.PI / 180)) / (1 + 2 / slender)) - 1) < 0.03, `${lift}`)
  assert.ok(Math.abs(trailing / (lift ** 2 / (Math.PI * slender)) - 1) < 0.06, `${trailing}`)
})

test("the search turns a badly set wing into a good one and never goes back", () => {
  for (const mach of [0.3, 0.72]) {
    const search = new Search(aero, { ...BAD, mach })
    for (const _ of search.walk());
    const ratios = search.history.filter((_, i) => i % 2)
    assert.ok(ratios.every((ratio, i) => !i || ratio >= ratios[i - 1]))
    assert.ok(ratios[ratios.length - 1] > 21 && ratios[0] < 8, `${ratios[0]} to ${ratios[ratios.length - 1]}`)
    assert.ok(aero.solve(search.design).torn < 0.12)
  }
  assert.ok(aero.solve(BAD).torn > 0.5)
})

const inside = (line, x, z) => {
  let odd = false
  for (let i = 0, j = line.length - 1; i < line.length; j = i++)
    if (line[i][1] > z !== line[j][1] > z && x < ((line[j][0] - line[i][0]) * (z - line[i][1])) / (line[j][1] - line[i][1]) + line[i][0]) odd = !odd
  return odd
}

test("lines of the wind go around the wing and not through it", () => {
  for (const design of [{ angle: 1.2, flap: 0, twist: -1, mach: 0.72 }, { angle: 8, flap: 20, twist: 0, mach: 0.3 }, BAD]) {
    aero.solve(design)
    aero.roll(design)
    let through = 0
    let all = 0
    for (let i = 0; i < 60; i++) {
      const path = aero.follow([-1.55, -0.16 + ((i + 0.5) / 60) * 3.02, [0.03, -0.07, 0.12][i % 3]], 0.042, design)
      for (let k = 0; k < path.length; k += 4) {
        const [x, y, z] = path.subarray(k, k + 3)
        assert.ok(Number.isFinite(x + y + z))
        const share = y / SPAN
        if (share < 0 || share > 0.9) continue
        const [a, t] = [design.angle * (Math.PI / 180), design.twist * share * (Math.PI / 180)]
        const [bx, bz] = [PIVOT + (x - PIVOT) * Math.cos(a) - z * Math.sin(a), (x - PIVOT) * Math.sin(a) + z * Math.cos(a)]
        const [sx, sz] = [(bx - front(share)) / chord(share) - 0.3, bz / chord(share)]
        const [px, pz] = [0.3 + sx * Math.cos(t) - sz * Math.sin(t), sx * Math.sin(t) + sz * Math.cos(t)]
        all++
        if (inside(mainOutline(), px, pz) || (share < 0.6 && inside(flapOutline().map((p) => lowered(p, design.flap)), px, pz))) through++
      }
    }
    assert.ok(through / all < 0.012, `${through} of ${all} with an angle of ${design.angle}`)
  }
})

test("a flat shape with holes keeps its area", () => {
  const ring = (x, y, r, n) => Array.from({ length: n }, (_, i) => [x + Math.cos((i / n) * Math.PI * 2) * r, y + Math.sin((i / n) * Math.PI * 2) * r])
  const cut = flat([[0, 0], [10, 0], [10, 4], [0, 4]], [ring(2, 2, 1, 64), ring(6, 2, 1.5, 64)])
  let sum = 0
  for (let i = 0; i < cut.length; i += 3) sum += ((cut[i + 1][0] - cut[i][0]) * (cut[i + 2][1] - cut[i][1]) - (cut[i + 1][1] - cut[i][1]) * (cut[i + 2][0] - cut[i][0])) / 2
  assert.ok(Math.abs(sum - (40 - Math.PI * (1 + 2.25))) < 0.03, `${sum}`)
})

test("the parts of the wing have sound corners and stay under 90,000 triangles", () => {
  let count = 0
  for (const make of [frame, cover, flapModel, hinges, rods, post]) {
    const model = make()
    assert.ok(model.length % 27 === 0 && model.every(Number.isFinite), make.name)
    count += model.length / 27
  }
  assert.ok(count < 90000, `${count}`)
})
