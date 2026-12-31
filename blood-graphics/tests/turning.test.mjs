import assert from "node:assert/strict"
import { readFile } from "node:fs/promises"
import { test } from "node:test"
import { across, along, BAR, compensated, DISC, FACE, FAR, GAUGE, glide, HEAD, LIMIT, LOOSE, LOW, NEAR, plan, POCKET, SHORT, starts, STEPS, THREAD, tipOf, TOOLS, TRAVEL } from "../src/scenes/turnplan.ts"

const { instance } = await WebAssembly.instantiate(await readFile(new URL("../src/engine/kernels.wasm", import.meta.url)), {})
const { exports } = instance
exports.__wasm_call_ctors?.()
const reserve = (count) => ({ at: exports.blood_alloc(count * 4, 16) >>> 0, count })
const floats = ({ at, count }) => new Float32Array(exports.memory.buffer, at, count)
const call = (name, ...values) => exports["blood_graphics_turning_" + name](...values.flatMap((value) => (typeof value === "number" ? value : [value.at, value.count])))
const bar = reserve(8192)
const rings = reserve(768)
const fresh = () => call("fresh", bar, BAR.radius, BAR.front, BAR.back)
const radius = (s) => floats(bar)[Math.round((s + 5) / 0.05)]

const moves = plan()

test("a move keeps its limits on speed, acceleration and jerk", () => {
  for (const far of [1, 10, 50, 300]) {
    const { time, at } = glide(far, LIMIT.x)
    const step = 0.0005
    const places = Array.from({ length: Math.ceil(time / step) + 1 }, (_, i) => at(i * step) * far)
    const rate = (list) => list.slice(1).map((value, i) => (value - list[i]) / step)
    const [speed, push] = [rate(places), rate(rate(places))]
    const jerk = rate(push)
    assert.ok(Math.max(...speed.map(Math.abs)) <= LIMIT.x.v * 1.001)
    assert.ok(Math.max(...push.map(Math.abs)) <= LIMIT.x.a * 1.02, `${Math.max(...push.map(Math.abs))}`)
    assert.ok(Math.max(...jerk.map(Math.abs)) <= LIMIT.x.j * 1.1, `${far} mm: ${Math.max(...jerk.map(Math.abs))}`)
    assert.ok(Math.abs(at(time) - 1) < 1e-9 && at(time * 0.5) > 0.49 && at(time * 0.5) < 0.51)
  }
})

test("the machine never jumps, leaves its travel or moves too fast", () => {
  let before = null
  const step = 1 / 250
  for (const [n, move] of moves.entries()) {
    for (let t = 0; t <= move.time; t += step) {
      const { pivot, tilt } = move.pose(t)
      const now = [...pivot, tilt, move.right(t)]
      Object.values(TRAVEL).forEach(([low, high], k) => assert.ok(now[k] >= low - 1e-6 && now[k] <= high + 1e-6, `move ${n}, axis ${k} at ${now[k]}`))
      const most = [LIMIT.x.v, LIMIT.y.v, LIMIT.z.v, LIMIT.tilt.v, LIMIT.right.v]
      if (before) now.forEach((value, k) => assert.ok(Math.abs(value - before[k]) <= most[k] * step * 1.05 + 1e-6, `move ${n}, step ${move.step}, axis ${k} goes ${(Math.abs(value - before[k]) / step).toFixed(0)} a second`))
      before = now
    }
  }
})

test("all eight steps take between 70 and 110 seconds to watch", () => {
  const times = STEPS.map((_, n) => moves.filter((move) => move.step === n).reduce((sum, move) => sum + move.time / move.rate, 0))
  const all = times.reduce((sum, time) => sum + time, 0)
  assert.ok(all > 70 && all < 110, `${all}`)
  assert.ok(Math.max(...times) < 26, times.map((time) => time.toFixed(1)).join())
  assert.deepEqual(starts(moves).map((at) => at >= 0), STEPS.map(() => true))
})

/** Runs the turning cuts of a move. */
function carve(move, split = 0) {
  if (move.work?.kind !== "turn") return 0
  const { tool, finish } = move.work
  const count = Math.ceil(move.time * 13)
  let gone = 0
  let last = null
  for (let i = 0; i <= count; i++) {
    const { pivot, tilt } = move.pose((move.time * i) / count)
    const [x, y] = tipOf(pivot, tilt, TOOLS[move.tool])
    const s = (move.step === 7 ? FAR - NEAR + FACE : FACE) - x
    if (last) gone += call("sweep", bar, tool, ...last, s, y, finish)
    last = [s, y]
  }
  return gone + split
}

test("nothing runs into anything", () => {
  fresh()
  const problems = new Set()
  let parted = false
  for (const [n, move] of moves.entries()) {
    const cutting = !!move.work
    const count = Math.max(4, Math.ceil(move.time / 0.012))
    const width = (s) => call("widest", bar, s - 0.3, s + 0.3)
    for (let i = 0; i <= count; i++) {
      const t = (move.time * i) / count
      const { pivot: p, tilt } = move.pose(t)
      const w = move.right(t)
      const [d, e] = [along(tilt), across(tilt)]
      const meets = (q, m) => {
        const r = Math.hypot(q[1], q[2])
        const within = (a, b) => q.every((value, k) => value > a[k] && value < b[k])
        if (q[0] < m && q[0] > -40 && r < 62 + m) return "left chuck"
        if (within([-160, -75, -85 - m], [-40 + m, 95 + m, 85 + m])) return "left headstock"
        if (q[0] > w - m && q[0] < w + 40 && r < 54 + m) return "right chuck"
        if (within([w + 40 - m, -75, -80 - m], [w + 160, 85 + m, 80 + m])) return "right headstock"
        if (q[1] < -72 + m) return "bed"
        if (q[0] > 0 && q[0] < FACE + 5 && (!parted || q[0] < FACE - 74) && r < width(FACE - q[0]) + m) return "bar"
        if (parted && q[0] > w - 29 - m && q[0] < w && r < 21 + m) return "part"
        if (q[0] > -55 - m && q[0] < -45 + m && Math.hypot(q[1] - DISC.y, q[2] - DISC.z) < 125 + m) return "tool disc"
        if (within([-165 - m, 95, -110 - m], [-135 + m, 320, -60 + m])) return "post"
        return ""
      }
      for (let u = -HEAD.rear; u <= GAUGE; u += 13)
        for (let v = -HEAD.half; v <= HEAD.half; v += 22)
          for (let z = -HEAD.half; z <= HEAD.half; z += 22) {
            if (u > 52 && Math.max(Math.abs(v), Math.abs(z)) > 33) continue
            const hit = meets([p[0] + d[0] * u + e[0] * v, p[1] + d[1] * u + e[1] * v, p[2] + z], 4)
            if (hit) problems.add(`move ${n} (${STEPS[move.step].name}): the head meets the ${hit} at x ${(FACE - (p[0] + d[0] * u + e[0] * c)).toFixed(1)}, y ${(p[1] + d[1] * u + e[1] * c).toFixed(1)}, from the tip ${(GAUGE + tool.long - u).toFixed(1)}`)
          }
      const tool = TOOLS[move.tool]
      for (let u = GAUGE; u <= GAUGE + tool.long - 0.6; u += 1) {
        const slim = tool.slim && u > GAUGE + tool.long - tool.slim
        const pointed = slim && move.tool === THREAD
        const wide = u < GAUGE + 28 ? 22 : pointed ? Math.min(3, (GAUGE + tool.long - u) * 0.57) : slim ? 1.4 : tool.radius
        const off = slim && tool.side ? (pointed ? 0 : 2.6) - tool.side : 0
        for (let k = 0; k < 8; k++) {
          const [c, z] = [Math.cos((k * Math.PI) / 4) * wide + off, Math.sin((k * Math.PI) / 4) * wide]
          const hit = meets([p[0] + d[0] * u + e[0] * c, p[1] + d[1] * u + e[1] * c, p[2] + z], 0.4)
          if (!hit || (hit === "tool disc" && tilt > 89.9 && p[0] <= POCKET.x + GAUGE + POCKET.pull + 1)) continue
          if ((cutting || [1, 2, 3].some((k) => moves[n - k]?.work)) && u >= GAUGE + 28 && (hit === "bar" || hit === "part")) continue
          problems.add(`move ${n} (${STEPS[move.step].name}, ${tool.name}): ${u < GAUGE + 28 ? "holder" : "tool"} meets the ${hit} at x ${(FACE - (p[0] + d[0] * u + e[0] * c)).toFixed(1)}, y ${(p[1] + d[1] * u + e[1] * c).toFixed(1)}, from the tip ${(GAUGE + tool.long - u).toFixed(1)}`)
        }
      }
    }
    carve(move)
    if (move.parted) parted = true
  }
  assert.deepEqual([...problems], [])
})

test("the cut bar has the wanted sizes, and no metal is lost", () => {
  fresh()
  const volume = () => floats(bar).subarray(0, 4096).reduce((sum, r) => sum + Math.PI * r * r * 0.05, 0)
  const start = volume()
  const gone = moves.reduce((sum, move) => sum + carve(move), 0)
  for (const [s, want] of [[10, 12], [22, 10], [24.5, 15.5], [35, 16], [46.5, 18.5], [55, 21], [66.5, 18.5], [70, 21], [72.5, 0], [74.5, 0], [90, 22]]) assert.ok(Math.abs(radius(s) - want) < 0.06, `${radius(s)} at ${s}, wanted ${want}`)
  assert.ok(Math.abs(start - volume() - gone) / start < 1e-4)
})

test("a few rings draw the bar closely", () => {
  const count = call("rings", bar, rings, -9, -9)
  const list = floats(rings)
  assert.ok(count < 250, `${count}`)
  let worst = 0
  for (let n = 1; n < count; n++) {
    const [s0, r0, s1, r1] = list.subarray(n * 2 - 2, n * 2 + 2)
    for (let s = s0 + 0.05; s < s1 - 0.01; s += 0.05) worst = Math.max(worst, Math.abs(radius(s) - (r0 + ((r1 - r0) * (s - s0)) / (s1 - s0))))
  }
  assert.ok(worst < 0.02, `${worst}`)
  assert.ok(call("rings", bar, rings, 0.5, 21) < 384)
})

test("a tool path without its nose radius would cut wrong", () => {
  const path = compensated([[0, 16], [10, 16], [15, 21], [30, 21]])
  assert.ok(Math.abs(path[1][0] - 10) > 0.2 || Math.abs(path[1][1] - 16) < 1e-6)
})

test("each planted mistake ends in one crash", () => {
  for (const [mistake, step] of [[LOW, 0], [SHORT, 3], [LOOSE, 6]]) {
    const wrong = plan(mistake)
    assert.equal(wrong.filter((move) => move.crash).length, 1)
    assert.equal(wrong.at(-1).step, step)
    assert.ok(wrong.at(-1).crash > 0 && wrong.at(-1).crash < 1)
  }
})
