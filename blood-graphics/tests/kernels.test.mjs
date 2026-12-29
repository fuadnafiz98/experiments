import assert from "node:assert/strict"
import { readFile } from "node:fs/promises"
import { test } from "node:test"

const module = await WebAssembly.compile(await readFile(new URL("../src/engine/kernels.wasm", import.meta.url)))

function open() {
  const { exports } = new WebAssembly.Instance(module, {})
  exports.__wasm_call_ctors?.()
  const reserve = (count, Type = Float32Array) => {
    const at = exports.blood_alloc(count * 4, 16) >>> 0
    const block = { at, count, get view() { return new Type(exports.memory.buffer, at, count) } }
    block.view.fill(0)
    return block
  }
  const call = (name, ...values) =>
    exports["blood_graphics_" + name](...values.flatMap((value) => (typeof value === "number" ? value : [value.at, value.count])))
  return { reserve, call }
}

test("the module needs nothing from the host", () => {
  assert.deepEqual(WebAssembly.Module.imports(module), [])
})

for (const [structure, name, bond] of [[0, "aluminium", 2.863], [1, "magnesium", 3.197], [2, "Mg17Al12", 2.64]]) {
  test(`${name} has the measured shortest bond`, () => {
    const { reserve, call } = open()
    const out = reserve(4800 * 4)
    const count = call("atoms_lattice", out, structure)
    assert.ok(count > 3000 && count < 4800)
    const atoms = out.view
    let shortest = Infinity
    for (let i = 0; i < count; i += 3)
      for (let j = 0; j < count; j++)
        if (i !== j) shortest = Math.min(shortest, Math.hypot(atoms[i * 4] - atoms[j * 4], atoms[i * 4 + 1] - atoms[j * 4 + 1], atoms[i * 4 + 2] - atoms[j * 4 + 2]))
    assert.ok(Math.abs(shortest - bond) < 0.01, String(shortest))
  })
}

test("a crystal holds, melts and freezes again", () => {
  const { reserve, call } = open()
  const words = (count) => reserve(count, Uint32Array)
  const [state, goal, grid, next, bonds] = [reserve(4800 * 8), reserve(4800 * 4), words(24 ** 3), words(4800), words(44000)]
  const count = call("atoms_lattice", goal, 0)
  const atoms = goal.view
  for (let i = count; i < 4800; i++) atoms[i * 4 + 3] = -1
  for (let i = 0; i < count; i++) state.view.set([...atoms.subarray(i * 4, i * 4 + 4), 0, 0, 0, 1], i * 8)
  const run = (melt, frames) => {
    let made = 0
    for (let i = 0; i < frames; i++) {
      if (i % 2 === 0) made = call("atoms_bonds", state, grid, next, bonds, 3.02)
      call("atoms_step", state, goal, { at: bonds.at, count: made }, 1 / 60, i / 60, 0.2, melt)
    }
    let error = 0
    for (let i = 0; i < count; i++) error += Math.hypot(...[0, 1, 2].map((k) => state.view[i * 8 + k] - atoms[i * 4 + k]))
    return { made, error: error / count }
  }
  const solid = run(0, 60)
  assert.equal(solid.made, 25200)
  assert.ok(solid.error < 0.2)
  assert.ok(run(1, 120).error > 1)
  const frozen = run(0, 240)
  assert.equal(frozen.made, 25200)
  assert.ok(frozen.error < 0.2)
})

test("light bends by the known amounts", () => {
  const { reserve, call } = open()
  const table = reserve(512 * 257)
  const distance = 1000
  assert.ok(Math.abs(call("hole_shadow", distance) * distance - 2.598) < 0.01)
  call("hole_table", table, 512, 256, distance, 9.6)
  const ends = table.view.subarray(512 * 256)
  assert.ok(ends.subarray(0, 256).every((end) => end === -1))
  const shadow = call("hole_shadow", distance)
  const column = Math.round(256 + 256 * Math.sqrt((0.05 - shadow) / (Math.PI - shadow)) - 0.5)
  const t = (column - 256 + 0.5) / 256
  const angle = shadow + (Math.PI - shadow) * t * t
  const impact = distance * Math.sin(angle)
  const bend = ends[column] + angle - Math.PI
  assert.ok(Math.abs(bend - 2 / impact) < 0.25 * (2 / impact), `${bend} against ${2 / impact}`)
})

for (const folds of [4, 6]) {
  test(`a crystal with ${folds} arms grows and stays finite`, () => {
    const { reserve, call } = open()
    const cells = 480 * 288
    const [phase, heat, cosine, sine, born, grain] = Array.from({ length: 6 }, () => reserve(cells))
    const planes = [phase, heat, cosine, sine, born, grain]
    const image = reserve(cells * 2, Uint32Array)
    call("dendrites_clear", ...planes, 1)
    call("dendrites_seed", phase, cosine, sine, grain, 240, 144, 3, 0)
    const before = call("dendrites_image", phase, heat, born, grain, image)
    for (let i = 0; i < 900; i++) call("dendrites_step", ...planes, folds, 0.2, 0, i)
    const after = call("dendrites_image", phase, heat, born, grain, image)
    assert.ok(after > before * 20 && after < 0.6, String(after))
    for (const plane of planes) assert.ok(plane.view.every(Number.isFinite))
    const halves = new Uint16Array(image.view.buffer, image.at, cells * 4)
    const read = (half) => (half < 1024 ? half * 2 ** -24 : (1 + (half & 1023) / 1024) * 2 ** ((half >> 10) - 15))
    for (let i = 0; i < cells; i += 7)
      for (const [k, plane] of [phase, heat, born, grain].entries())
        assert.ok(Math.abs(read(halves[i * 4 + k]) - plane.view[i]) < 0.001)
    const solid = phase.view
    const reach = (angle) => {
      let r = 0
      while (r < 130 && solid[Math.round(144 + Math.sin(angle) * r) * 480 + Math.round(240 + Math.cos(angle) * r)] > 0.5) r++
      return r
    }
    assert.ok(reach(0) > reach(Math.PI / folds) * 1.1)
  })
}

for (let shape = 0; shape < 5; shape++) {
  test(`flow ${shape} keeps its particles in view`, () => {
    const { reserve, call } = open()
    const count = 4096
    const places = [0, 1, 2].map(() => reserve(count))
    const packed = [0, 1].map(() => reserve(count, Uint32Array))
    call("attractor_scatter", ...places)
    for (let i = 0; i < 1500; i++) call("attractor_step", shape, ...places, ...packed, 1 / 60)
    for (const block of places) assert.ok(block.view.every((x) => Math.abs(x) <= 1.9))
    const xs = places[0].view
    const mean = xs.reduce((sum, x) => sum + x, 0) / count
    assert.ok(xs.reduce((sum, x) => sum + (x - mean) ** 2, 0) / count > 0.01)
    const x = (packed[0].view[0] << 16) >> 16
    assert.ok(Math.abs((x / 32767) * 2 - xs[0]) < 0.001)
  })
}

test("the metal mesh is closed", () => {
  const { reserve, call } = open()
  const words = (count) => reserve(count, Uint32Array)
  const drops = reserve(3 * 8)
  drops.view.set([-0.4, 0, 0, 0.4, 0, 0, 0, 0, 0.3, 0.1, 0, 0.35, 0, 0, 0, 0, 0, 0.8, 0.2, 0.25, 0, 0, 0, 0])
  const [field, cells, vertices, indices, counts] = [reserve(72 ** 3), words(72 ** 3), reserve(120000), words(240000), words(2)]
  call("liquid_mesh", drops, field, cells, vertices, indices, counts)
  const [points, corners] = counts.view
  assert.ok(points > 1000 && corners % 3 === 0)
  const edges = new Map()
  const list = indices.view
  for (let i = 0; i < corners; i += 3)
    for (let k = 0; k < 3; k++) {
      const [a, b] = [list[i + k], list[i + ((k + 1) % 3)]]
      edges.set(a + ":" + b, (edges.get(a + ":" + b) ?? 0) + 1)
    }
  for (const [edge, uses] of edges) assert.equal(edges.get(edge.split(":").reverse().join(":")), uses)
})

test("orbitals of the same shell are orthogonal", () => {
  const { reserve, call } = open()
  const bake = (n, l, m) => {
    const block = reserve(64 ** 3 * 2)
    assert.ok(call("orbital_bake", block, 64, 0, 64, 40, n, l, m, 1) > 0)
    return block.view.slice()
  }
  const inner = (a, b) => {
    let sum = 0
    for (let i = 0; i < a.length; i++) sum += a[i] * b[i]
    return sum
  }
  const [s, p, d] = [bake(3, 0, 0), bake(3, 1, 0), bake(3, 2, 1)]
  const [s2] = [bake(2, 0, 0)]
  for (const [a, b] of [[s, p], [p, d], [s, d], [s, s2]]) assert.ok(Math.abs(inner(a, b)) < 0.01 * Math.sqrt(inner(a, a) * inner(b, b)))
})
