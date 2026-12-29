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
    assert.ok(count > 1500 && count < 4800)
    const atoms = out.view
    let shortest = Infinity
    for (let i = 0; i < count; i += 3)
      for (let j = 0; j < count; j++)
        if (i !== j) shortest = Math.min(shortest, Math.hypot(atoms[i * 4] - atoms[j * 4], atoms[i * 4 + 1] - atoms[j * 4 + 1], atoms[i * 4 + 2] - atoms[j * 4 + 2]))
    assert.ok(Math.abs(shortest - bond) < 0.01, String(shortest))
  })
}

const REST = [2.8351, 3.024, 3.2134, 4.75, 4.85, 4.95]

function crystal(structure, kelvin) {
  const { reserve, call } = open()
  const words = (count) => reserve(count, Uint32Array)
  const goal = reserve(4800 * 4)
  const count = call("atoms_lattice", goal, structure)
  const state = reserve(count * 8)
  const force = reserve(count * 4)
  const [grid, next, near] = [words(24 ** 3), words(count), words(100000)]
  const [work, rest, out] = [reserve(500000), reserve(6), reserve(3)]
  rest.view.set(REST)
  for (let i = 0; i < count; i++) state.view.set([...goal.view.subarray(i * 4, i * 4 + 4), 0, 0, 0, 1], i * 8)
  let pairs
  let slack
  const list = () => {
    const made = call("atoms_bonds", state, grid, next, near, REST[5] + 0.8)
    const full = Math.ceil(made / 4) * 4
    near.view.fill(0, made, full)
    pairs = { at: near.at, count: full }
    slack = 0
  }
  list()
  call("atoms_warm", state, kelvin * 2, 5)
  call("atoms_forces", state, force, pairs, work, rest)
  const run = (steps, rate) => {
    let heat = 0
    for (let i = 0; i < steps; i++) {
      if (slack > 0.36) list()
      call("atoms_step", state, force, pairs, work, rest, out, 0.004, kelvin, rate)
      slack += out.view[2] * 0.004
      heat += out.view[0] / steps
    }
    return { heat, energy: out.view[1] }
  }
  const moved = (from, far) => {
    let sum = 0
    let inner = 0
    for (let i = 0; i < count; i++) {
      if (Math.hypot(...from.subarray(i * 8, i * 8 + 3)) > 14) continue
      inner++
      if (Math.hypot(...[0, 1, 2].map((k) => state.view[i * 8 + k] - from[i * 8 + k])) > far) sum++
    }
    return sum / inner
  }
  return { count, state, force, pairs, work, rest, call, run, moved }
}

test("the forces between atoms are the slope of their energy", () => {
  for (const structure of [0, 1, 2]) {
    const { state, force, pairs, work, rest, call } = crystal(structure, 300)
    const energy = () => call("atoms_forces", state, force, pairs, work, rest)
    for (const atom of [0, 700]) {
      const place = state.view[atom * 8]
      state.view[atom * 8] = place + 0.1
      energy()
      const pull = force.view[atom * 4]
      const step = 0.04
      state.view[atom * 8] = place + 0.1 + step
      const high = energy()
      state.view[atom * 8] = place + 0.1 - step
      const low = energy()
      state.view[atom * 8] = place
      const slope = (low - high) / (2 * step)
      assert.ok(Math.abs(pull - slope) < 0.05 + Math.abs(slope) * 0.05, `${pull} and ${slope}`)
    }
  }
})

test("atoms left alone keep their energy", () => {
  const { run } = crystal(0, 300)
  const start = run(200, 0).energy
  const end = run(1200, 0).energy
  assert.ok(Math.abs(end - start) < 0.003, `${start} to ${end} eV`)
})

for (const [structure, name, cold, hot, far] of [[0, "aluminium", 450, 950, 1.7], [1, "magnesium", 320, 700, 1.9], [2, "Mg17Al12", 280, 700, 1.7]])
  test(`${name} stays a crystal when cold and flows when hot`, () => {
    const change = (kelvin) => {
      const { state, run, moved } = crystal(structure, kelvin)
      run(1500, 0.02)
      const before = state.view.slice()
      const { heat } = run(1000, 0.02)
      assert.ok(Math.abs(heat / kelvin - 1) < 0.1, `${heat} K for ${kelvin} K`)
      return moved(before, far)
    }
    const [solid, liquid] = [change(cold), change(hot)]
    assert.ok(solid < 0.03 && liquid > 0.35, `${solid} and ${liquid}`)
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

test("a drop swings at the rate of Rayleigh and keeps its volume", () => {
  const { reserve, call } = open()
  const [table, swing, points] = [reserve(97 * 63 * 2), reserve(63 * 4), reserve(97 * 192 * 6)]
  call("liquid_table", table)
  const pole = (degree) => {
    swing.view.fill(0)
    swing.view[(degree - 2) * 4] = 0.05
    const rate = 40
    const wanted = Math.sqrt((rate * degree * (degree - 1) * (degree + 2)) / 8)
    let crossings = 0
    let before = 1
    const frames = 4000
    for (let i = 0; i < frames; i++) {
      call("liquid_step", swing, 1 / 240, rate, 0.01)
      const now = swing.view[(degree - 2) * 4]
      if (now * before < 0) crossings++
      before = now
    }
    const seen = (crossings * Math.PI) / (frames / 240)
    assert.ok(Math.abs(seen / wanted - 1) < 0.02, `degree ${degree}: ${seen} and ${wanted}`)
  }
  for (const degree of [2, 3, 6]) pole(degree)
  swing.view.fill(0)
  call("liquid_push", swing, 0.6, 0.8, 0, -1, 0.3)
  for (let i = 0; i < 4; i++) call("liquid_step", swing, 1 / 60, 40, 0.01)
  call("liquid_surface", table, swing, points)
  const v = points.view
  let volume = 0
  let deepest = [9]
  for (let j = 0; j < 97; j++)
    for (let i = 0; i < 192; i++) {
      const p = v.subarray((j * 192 + i) * 6, (j * 192 + i) * 6 + 3)
      const r = Math.hypot(...p)
      if (r < deepest[0]) deepest = [r, p[0] / r, p[1] / r]
      volume += ((r ** 3 / 3) * Math.sin((j / 96) * Math.PI) * Math.PI * 2 * Math.PI) / 96 / 192
    }
  assert.ok(Math.hypot(deepest[1] - 0.6, deepest[2] - 0.8) < 0.05, String(deepest))
  assert.ok(Math.abs(volume / ((4 / 3) * Math.PI) - 1) < 0.03, String(volume))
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
