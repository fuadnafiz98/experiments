import assert from "node:assert/strict"
import { readFile } from "node:fs/promises"
import { test } from "node:test"
import { age, METALS, softening } from "../src/scenes/alloys.ts"
import { bending } from "../src/scenes/modes.ts"
import { ELEMENTS, pitch, speed } from "../src/scenes/elements.ts"
import { STATIONS } from "../src/scenes/body.ts"
import { BEND, CRUSH, DENT, FATIGUE, FLOOR, IMPACT, PULL, Rig, TESTS, TWIST } from "../src/scenes/rig.ts"

const module = await WebAssembly.compile(await readFile(new URL("../src/engine/kernels.wasm", import.meta.url)))

function machine() {
  const { exports } = new WebAssembly.Instance(module, {})
  exports.__wasm_call_ctors?.()
  const view = (Type) => (block, count = block.count) => new Type(exports.memory.buffer, block.at, count)
  return {
    reserve(count, bytes = 4) {
      const at = exports.blood_alloc(count * bytes, 16) >>> 0
      new Uint8Array(exports.memory.buffer, at, count * bytes).fill(0)
      return { at, count }
    },
    call: (name, ...values) => exports["blood_graphics_" + name](...values.flatMap((value) => (typeof value === "number" ? value : [value.at, value.count]))),
    floats: view(Float32Array),
    words: view(Uint32Array),
  }
}

const run = (kind, metal, celsius = 20, most = 1500, steps = 8) => {
  const rig = new Rig(machine())
  rig.begin(kind, metal)
  for (let i = 0; i < most && !rig.finished; i++) rig.step(steps, celsius, null)
  assert.ok(rig.points.every((value) => Math.abs(value) < 1000), "a point escaped")
  return rig
}

for (const [i, metal] of METALS.slice(0, 6).entries())
  test(`${metal.name} breaks near its handbook strength and stretch`, () => {
    const rig = run(PULL, i)
    assert.ok(rig.failed)
    assert.ok(Math.abs(rig.peak / metal.peak - 1) < 0.15, `peak ${rig.peak.toFixed(0)} for ${metal.peak} MPa`)
    assert.ok(Math.abs(rig.gave / metal.stretch - 1) < 0.35, `stretch ${rig.gave.toFixed(1)} for ${metal.stretch}%`)
  })

test("a pulled bar gets thinner as it gets longer and necks before it breaks", () => {
  const rig = new Rig(machine())
  rig.begin(PULL, 0)
  const width = (low, high) => {
    let [sum, count] = [0, 0]
    for (let i = 0; i < rig.count; i++) {
      const [x, y, z] = rig.points.subarray(i * 8, i * 8 + 3)
      if (y > low && y < high) [sum, count] = [sum + x * x + z * z, count + 1]
    }
    return Math.sqrt((2 * sum) / count)
  }
  const first = width(-6, 6)
  while (rig.reach < 12) rig.step(8, 20, null)
  const share = (width(-6, 6) / first) ** 2
  assert.ok(Math.abs(share - 1 / 1.12) < 0.05, `area ${share}`)
  let thinnest = 9
  while (!rig.failed) {
    rig.step(8, 20, null)
    if (!rig.failed) for (let y = -9; y <= 9; y += 3) thinnest = Math.min(thinnest, width(y - 1.5 + rig.travel / 2, y + 1.5 + rig.travel / 2))
  }
  assert.ok(thinnest < first * 0.85, `${thinnest} of ${first}`)
})

test("a crushed cylinder gets wider", () => {
  const rig = new Rig(machine())
  rig.begin(CRUSH, 0)
  const width = () => {
    let sum = 0
    for (let i = 0; i < rig.count; i++) sum += rig.points[i * 8] ** 2 + rig.points[i * 8 + 2] ** 2
    return sum / rig.count
  }
  const first = width()
  while (rig.reach < 18) rig.step(8, 20, null)
  assert.ok(width() / first > 1.1 && width() / first < 1.35, String(width() / first))
})

test("glass shatters almost without stretching", () => {
  const rig = run(PULL, 6)
  assert.ok(rig.failed && rig.gave < 3, String(rig.gave))
})

test("hot metal is weaker", () => {
  assert.ok(run(PULL, 1, 300).peak < run(PULL, 1).peak * 0.35)
  assert.equal(softening(METALS[1], 20), 1)
})

for (const [metal, celsius] of [[1, 150], [1, 200], [3, 150], [4, 200], [5, 150]])
  test(`${METALS[metal].name} at ${celsius} °C loses the handbook share of its strength`, () => {
    const share = run(PULL, metal, celsius).peak / run(PULL, metal).peak
    const wanted = softening(METALS[metal], celsius)
    assert.ok(Math.abs(share / wanted - 1) < 0.2, `${share} against ${wanted}`)
  })

test("aged metal that was overheated stays weak after it cools", () => {
  const rig = new Rig(machine())
  rig.begin(PULL, 1)
  rig.step(8, 400, 0)
  for (let i = 0; i < 1500 && !rig.finished; i++) rig.step(8, 20, null)
  assert.ok(rig.peak < METALS[1].peak * 0.35, String(rig.peak))
})

test("soft metal bends where glass breaks", () => {
  assert.ok(!run(BEND, 0).failed)
  assert.ok(run(BEND, 6).failed)
})

test("an impact takes more energy from metal than from glass", () => {
  const [metal, glass] = [run(IMPACT, 1, 20, 1500, 1), run(IMPACT, 6, 20, 1500, 1)]
  assert.ok(metal.energy > glass.energy, `${metal.energy} and ${glass.energy}`)
})

test("repeated loading breaks a bar after some cycles", () => {
  const rig = run(FATIGUE, 1, 20, 2600)
  assert.ok(rig.failed && rig.cycles >= 2 && rig.cycles < 40, String(rig.cycles))
})

test("every test runs to its end", () => {
  for (let kind = 0; kind < TESTS.length - 1; kind++) assert.ok(run(kind, 1, 20, 2600).finished, TESTS[kind])
})

test("6061 is strongest near 8 hours at 175 °C", () => {
  const at = (hours) => age(1, 0.6, 175, hours).strength
  assert.ok(Math.abs(at(8) - 276) < 3)
  assert.ok(at(1) < at(8) && at(48) < at(8))
  assert.ok(age(0.7, 0.4, 175, 8).strength < at(8))
})

test("needles hold a line until the push is high enough", () => {
  const cross = (stress) => {
    const { reserve, call, floats } = machine()
    const [lines, spare, needles, passed] = [256, 256, 16, 4].map((count) => reserve(count))
    floats(lines).fill(-2)
    for (let i = 0; i < 4; i++) floats(needles).set([0, 32 + i * 64, 4, 0], i * 4)
    for (let i = 0; i < 900; i++) call("slip_step", lines, spare, needles, passed, 256, stress, 1.8, 8.8, 1 / 60)
    return Math.min(...floats(lines))
  }
  assert.ok(cross(0.6) < 0.1)
  assert.ok(cross(1.6) > 2)
})

test("a bar rings at the pitch of its element and lead dies first", () => {
  const { reserve, call, floats } = machine()
  const out = reserve(44100)
  const level = (values, hertz) => {
    let [re, im] = [0, 0]
    values.forEach((value, i) => {
      re += value * Math.cos((2 * Math.PI * hertz * i) / 44100)
      im += value * Math.sin((2 * Math.PI * hertz * i) / 44100)
    })
    return Math.hypot(re, im)
  }
  const rest = (element) => {
    const tone = pitch(element.stiffness, element.density, 180, 10)
    call("sound_ring", out, 44100, tone, element.loss, 0.12, 9000)
    const values = floats(out).slice()
    assert.ok(values.every((value) => Math.abs(value) <= 0.91))
    assert.ok(level(values, tone) > 5 * level(values, tone * 1.3), element.name)
    return Math.hypot(...values.slice(11025, 22050)) / Math.hypot(...values.slice(0, 11025))
  }
  const kept = Object.fromEntries(ELEMENTS.map((element) => [element.symbol, rest(element)]))
  assert.ok(kept.Pb < 0.02 && kept.Al > 0.5, JSON.stringify(kept))
  assert.ok(Math.abs(speed(70, 2.7) - 5092) < 5)
})

test("the ink solver keeps the flow finite and nearly free of sources", () => {
  const { reserve, call, floats } = machine()
  const size = 192
  const [u, v, a, b, p] = Array.from({ length: 5 }, () => reserve(size * size))
  for (let i = 0; i < 120; i++) {
    call("ink_stir", u, v, 96, 96, 300, 80, 8)
    call("ink_step", u, v, a, b, p, 1 / 60, 30, 1, 0, 0, 0)
  }
  const [x, y] = [floats(u), floats(v)]
  let [source, total] = [0, 0]
  for (let j = 20; j < size - 20; j++)
    for (let i = 20; i < size - 20; i++) {
      const at = j * size + i
      source += Math.abs(x[at + 1] - x[at - 1] + y[at + size] - y[at - size])
      total += Math.abs(x[at]) + Math.abs(y[at])
    }
  assert.ok(total > 1000 && source < total * 0.25, `${source} of ${total}`)
})

test("galaxies spin without flying apart", () => {
  const { reserve, call, floats } = machine()
  const [x, y, z, u, v, w, xy, zs] = Array.from({ length: 8 }, () => reserve(4096))
  const core = reserve(32)
  floats(core).set([0, 0, 0, 1])
  call("galaxy_spawn", x, y, z, u, v, w, 0, 0, 0, 0, 0, 0, 0.1, 0.995, 0, 1, 1, 0)
  for (let i = 0; i < 600; i++) call("galaxy_step", x, y, z, u, v, w, core, xy, zs, 1 / 60)
  const far = floats(x).reduce((most, value, i) => Math.max(most, Math.hypot(value, floats(z)[i])), 0)
  assert.ok(far > 0.7 && far < 1.4, String(far))
})

test("colliding galaxies keep their centre and merge", () => {
  const { reserve, call, floats } = machine()
  const core = reserve(32)
  floats(core).set([-1.25, 0.12, -0.55, 1, 0.36, 0, 0.2, 0, 1.5, -0.12, 0.65, 0.82, -0.44, 0, -0.24, 0])
  const middle = () => [0, 1, 2].map((k) => (floats(core)[k] + 0.82 * floats(core)[8 + k]) / 1.82)
  const first = middle()
  for (let i = 0; i < 1800; i++) call("galaxy_cores", core, 1 / 60)
  assert.ok(Math.hypot(...middle().map((value, k) => value - first[k])) < 0.15, String(middle()))
  assert.ok(Math.hypot(...[0, 1, 2].map((k) => floats(core)[k] - floats(core)[8 + k])) < 0.2)
})

test("a bar bends in shapes that suit its ends", () => {
  for (const mode of [0, 1, 2]) {
    assert.ok(Math.abs(Math.abs(bending(1, mode)) - bending(0, mode)) < 0.01, `mode ${mode}`)
    let area = 0
    for (let i = 0; i <= 200; i++) area += bending(i / 200, mode) / 200
    assert.ok(Math.abs(area) < 0.01, `mode ${mode} moves the bar by ${area}`)
  }
  assert.ok(Math.abs(bending(0.2242, 0)) < 0.01)
})

const station = (body, k, row) => Array.from(body.stations.subarray((row * STATIONS + k) * 4, (row * STATIONS + k) * 4 + 3))
const size = (values) => Math.hypot(...values)

test("the smooth shape of an untouched specimen matches its points", () => {
  for (const kind of [PULL, BEND, TWIST, IMPACT, FATIGUE]) {
    const rig = new Rig(machine())
    rig.begin(kind, 0)
    const { long, bar } = rig.body.shape
    for (let k = 6; k < STATIONS - 6; k++) {
      const at = ((k / (STATIONS - 1)) * 2 - 1) * long
      const [centre, u, v] = [0, 1, 2].map((row) => station(rig.body, k, row))
      const wanted = bar ? [at, 0, 0] : [0, at, 0]
      assert.ok(size(centre.map((value, i) => value - wanted[i])) < 0.4, `${TESTS[kind]} is off its axis at ${at}`)
      assert.ok(Math.abs(size(u) - 1) < 0.05 && Math.abs(size(v) - 1) < 0.05, `${TESTS[kind]} has the wrong width at ${at}`)
    }
  }
})

test("a pulled bar keeps its volume in the picture", () => {
  const rig = new Rig(machine())
  rig.begin(PULL, 0)
  const volume = () => {
    let sum = 0
    for (let k = 20; k < 107; k++) {
      const [a, b] = [station(rig.body, k, 0), station(rig.body, k + 1, 0)]
      sum += size(a.map((value, i) => value - b[i])) * size(station(rig.body, k, 1)) * size(station(rig.body, k, 2))
    }
    return sum
  }
  const first = volume()
  while (rig.reach < 8) rig.step(8, 20, null)
  rig.wrap()
  assert.ok(Math.abs(volume() / first - 1) < 0.06, String(volume() / first))
})

test("a bent metal bar cracks on the stretched side and stays in one piece", () => {
  const rig = run(BEND, 1, 20, 2600, 5)
  for (let i = 0; i < 60; i++) rig.step(5, 20, null)
  assert.ok(rig.failed && rig.body.cracked)
  assert.equal(rig.pieces, 0)
  assert.ok(rig.body.open > 0.4 && rig.body.open < 0.6, String(rig.body.open))
})

test("the hammer rests on the bar and does not sink into it", () => {
  const rig = new Rig(machine())
  rig.begin(IMPACT, 1)
  let met = 0
  while (!rig.pieces && !rig.finished) {
    rig.step(1, 20, null)
    rig.wrap()
    const tip = rig.shown[2] - rig.shown[4]
    if (rig.pieces || tip > 3.3) continue
    const [centre, up] = [0, 1].map((row) => station(rig.body, STATIONS / 2, row))
    const [x, y] = [0, 1].map((i) => centre[i] + up[i] * 3.6)
    const m = rig.body.halves[1]
    const top = m[1] * x + m[5] * y + m[13]
    assert.ok(top - tip < 0.5 && top - tip > -1.2, `the bar is ${top - tip} above the tip`)
    met++
  }
  assert.ok(met > 20, String(met))
})

test("a splitting bar does not jump", () => {
  for (const [kind, metal] of [[PULL, 1], [TWIST, 1], [IMPACT, 1]]) {
    const rig = new Rig(machine())
    rig.begin(kind, metal)
    let [before, first] = [[], []]
    const ends = () => rig.body.halves.map((m, which) => {
      const place = station(rig.body, which ? STATIONS - 9 : 8, 0)
      return [0, 1, 2].map((k) => m[k] * place[0] + m[4 + k] * place[1] + m[8 + k] * place[2] + m[12 + k])
    })
    while (!rig.pieces) {
      before = first
      rig.step(kind === IMPACT ? 1 : 5, 20, null)
      rig.wrap()
      first = ends()
    }
    first.forEach((place, i) => assert.ok(size(place.map((value, k) => value - before[i][k])) < 0.6, `${TESTS[kind]} jumps by ${size(place.map((value, k) => value - before[i][k]))}`))
  }
})

for (const [kind, metal] of [[PULL, 1], [BEND, 6], [TWIST, 1], [FATIGUE, 1], [IMPACT, 1]])
  test(`${TESTS[kind]} breaks the ${METALS[metal].name} specimen into two pieces that come to rest on the floor`, () => {
    const rig = run(kind, metal, 20, 2600, kind === IMPACT ? 1 : 5)
    for (let i = 0; i < 60 && !rig.pieces; i++) rig.step(kind === IMPACT ? 1 : 5, 20, null)
    assert.equal(rig.pieces, 2)
    for (let i = 0; i < 500; i++) rig.step(kind === IMPACT ? 1 : 5, 20, null)
    const before = rig.points.slice(0, rig.count * 8)
    for (let i = 0; i < 30; i++) rig.step(kind === IMPACT ? 1 : 5, 20, null)
    const after = rig.points
    for (let i = 0; i < rig.count; i++) {
      assert.ok(after[i * 8 + 1] > FLOOR[kind] - 0.7, `a point is at ${after[i * 8 + 1]}`)
      assert.ok(Math.hypot(...[0, 1, 2].map((k) => after[i * 8 + k] - before[i * 8 + k])) < 0.25, "a piece still moves")
    }
  })
