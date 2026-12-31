import assert from "node:assert/strict"
import { readFile } from "node:fs/promises"
import { test } from "node:test"
import { Kernel } from "../src/engine/kernel.ts"
import { CLAMP, Forming, limitAt, SHEETS, WIDTHS } from "../src/scenes/forming.ts"

const kernel = await Kernel.load(await WebAssembly.compile(await readFile(new URL("../src/engine/kernels.wasm", import.meta.url))))
const forming = new Forming(kernel)
const press = (width, to, friction = 0.05, sheet = SHEETS[0]) => {
  forming.begin(sheet, width, friction)
  while (forming.height < to - 1e-3 && !forming.onset) forming.press(to, 0.2)
}
const near = (value, goal, share, name) => assert.ok(Math.abs(value / goal - 1) <= share, `${name} is ${value}, not ${goal}`)
const area = () => {
  const nodes = kernel.floats(forming.nodes)
  const corners = kernel.words(forming.corners)
  let [flat, now] = [0, 0]
  const count = forming.columns * forming.rows * 2
  for (let t = 0; t < count; t++) {
    const [a, b, c] = [0, 1, 2].map((k) => corners[t * 3 + k])
    const at = (i) => [nodes[i * 8], nodes[i * 8 + 1], nodes[i * 8 + 2]]
    const [p, q, r] = [at(a), at(b), at(c)]
    const [u, v] = [q.map((value, k) => value - p[k]), r.map((value, k) => value - p[k])]
    now += Math.hypot(u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]) / 2
    flat += kernel.floats(forming.cells)[t * 17 + 4]
  }
  return { flat, now }
}

test("a full disc of mild steel tears like the example in Abaqus", () => {
  press(WIDTHS[0], 70)
  const { onset } = forming
  assert.ok(onset, "the disc never tore")
  near(onset.height, 53.7, 0.08, "height")
  near(onset.major, 0.441, 0.15, "strain one way")
  near(onset.minor, 0.403, 0.15, "strain the other way")
  near(onset.force, 4 * 15600, 0.2, "force")
})

test("the disc is still safe at 40 mm, as in Abaqus", () => {
  press(WIDTHS[0], 40)
  assert.equal(forming.onset, null)
  assert.ok(Math.abs(forming.near - 0.645) < 0.1, `the sheet is at ${forming.near} of its limit`)
})

test("narrow sheets are stretched one way and get narrower", () => {
  const minors = [WIDTHS[1], WIDTHS[2], WIDTHS[3], WIDTHS[4]].map((width) => {
    press(width, 70)
    assert.ok(forming.onset, `the sheet of ${width} mm never tore`)
    const { major, minor } = forming.onset
    near(major, limitAt(SHEETS[0].limit, minor), 0.08, "strain at the tear")
    return minor
  })
  assert.ok(Math.abs(minors[0]) < 0.06, `a sheet of ${WIDTHS[1]} mm changes its width by ${minors[0]}`)
  for (let i = 1; i < minors.length; i++) assert.ok(minors[i] < minors[i - 1], minors.join())
  assert.ok(minors[3] < -0.2, minors.join())
})

test("less grease moves the tear away from the middle and starts it sooner", () => {
  const far = (friction) => {
    press(WIDTHS[0], 70, friction)
    const corner = forming.corner(forming.worst)
    return { out: Math.hypot(forming.places[corner * 2], forming.places[corner * 2 + 1]), height: forming.onset.height }
  }
  const [slick, dry] = [far(0.02), far(0.3)]
  assert.ok(dry.out > slick.out + 5, `${dry.out} and ${slick.out} mm from the middle`)
  assert.ok(dry.height < slick.height)
})

test("the sheet follows the punch without swinging", () => {
  press(WIDTHS[0], 30)
  const nodes = kernel.floats(forming.nodes)
  let motion = 0
  for (let i = 0; i < forming.places.length / 2; i++) motion += 0.5 * nodes[i * 8 + 6] * (nodes[i * 8 + 3] ** 2 + nodes[i * 8 + 4] ** 2 + nodes[i * 8 + 5] ** 2)
  assert.ok(motion < forming.work * 0.03, `${motion} of ${forming.work}`)
  const { flat, now } = area()
  near(flat, Math.PI * CLAMP ** 2, 0.01, "area of the flat sheet")
  assert.ok(now > flat * 1.04 && now < flat * 1.2, `the area grew by ${now / flat}`)
})

test("a torn sheet comes to rest and stays together", () => {
  press(WIDTHS[1], 70)
  while (forming.force > forming.peak * 0.88) forming.press(70, 0.2)
  forming.calm()
  for (let i = 0; i < 96; i++) forming.rest(24)
  const picture = forming.skin()
  for (let i = 0; i < picture.length; i++) assert.ok(Number.isFinite(picture[i]))
  let highest = 0
  for (let i = 2; i < picture.length; i += 10) highest = Math.max(highest, picture[i])
  assert.ok(highest < forming.height + 4, `a piece flew to ${highest} mm over ${forming.height} mm`)
  assert.ok(forming.torn > 5 && forming.torn < 200, `${forming.torn} triangles tore`)
})
