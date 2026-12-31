import assert from "node:assert/strict"
import { test } from "node:test"
import { ball, inView } from "../src/scenes/bounds.ts"

const at = (x, y, z) => [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, x, y, z, 1]
/** A camera at the origin that looks along -z and sees 45 degrees to each side. */
const camera = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, -1.02, -1, 0, 0, -0.2, 0]

test("a ball holds every corner", () => {
  const corners = Float32Array.from({ length: 900 }, (_, i) => Math.sin(i * 12.9) * 5)
  const [x, y, z, wide] = ball(corners)
  for (let i = 0; i < 900; i += 9) assert.ok(Math.hypot(corners[i] - x, corners[i + 1] - y, corners[i + 2] - z) <= wide + 1e-6)
})

test("only balls that lie fully outside the view are left out", () => {
  const one = [0, 0, 0, 1]
  assert.equal(inView(camera, at(0, 0, -10), one), true)
  assert.equal(inView(camera, at(11.3, 0, -10), one), true)
  assert.equal(inView(camera, at(11.5, 0, -10), one), false)
  assert.equal(inView(camera, at(0, -11.5, -10), one), false)
  assert.equal(inView(camera, at(0, 0, 5), one), false)
})
