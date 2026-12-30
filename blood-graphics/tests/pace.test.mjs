import assert from "node:assert/strict"
import { test } from "node:test"
import { Pace } from "../src/engine/pace.ts"

function play(device, seconds, start = { scale: 1, detail: 1 }) {
  const pace = new Pace(start)
  pace.enter("scene")
  const gaps = []
  let changes = 0
  for (let clock = 0; clock < seconds * 1000;) {
    const { scale, detail } = pace.level
    const simulation = device.simulation * detail
    const work = Math.max(simulation, device.picture * scale * scale * (0.6 + 0.4 * detail))
    const gap = Math.max(1, Math.ceil(work / device.refresh)) * device.refresh
    clock += gap
    gaps.push(gap)
    pace.simulate(simulation)
    if (pace.add(gap)) changes++
  }
  const late = gaps.slice(-300)
  return { pace, changes, rate: 1000 / (late.reduce((sum, gap) => sum + gap, 0) / late.length) }
}

test("a fast computer keeps full quality", () => {
  const { pace, changes, rate } = play({ refresh: 8.33, simulation: 2, picture: 5 }, 30)
  assert.equal(pace.level.scale, 1)
  assert.equal(pace.level.detail, 1)
  assert.equal(changes, 0)
  assert.ok(rate > 115)
})

test("a slow picture lowers the resolution until frames are on time", () => {
  const { pace, rate } = play({ refresh: 16.7, simulation: 2, picture: 40 }, 30)
  assert.ok(rate > 57, String(rate))
  assert.ok(pace.level.scale < 0.7 && pace.level.scale > 0.45, String(pace.level.scale))
  assert.equal(pace.level.detail, 1)
})

test("a slow simulation lowers the detail and keeps the resolution", () => {
  const { pace, rate } = play({ refresh: 16.7, simulation: 26, picture: 8 }, 30)
  assert.ok(rate > 57, String(rate))
  assert.equal(pace.level.scale, 1)
  assert.ok(pace.level.detail < 0.6)
})

test("a phone that is limited to 30 frames keeps its quality", () => {
  const { pace } = play({ refresh: 33.4, simulation: 2, picture: 8 }, 30)
  assert.equal(pace.level.scale, 1)
  assert.equal(pace.level.detail, 1)
})

test("a device that is slow for another reason lowers the detail", () => {
  const pace = new Pace()
  pace.enter("scene")
  for (let i = 0; i < 600; i++) {
    pace.simulate(1)
    pace.add(70)
  }
  assert.ok(pace.level.detail < 0.5)
})

test("a phone starts low and rises when there is room", () => {
  const { pace, rate } = play({ refresh: 16.7, simulation: 2, picture: 9 }, 60, { scale: 0.75, detail: 0.6 })
  assert.equal(pace.level.scale, 1)
  assert.ok(pace.level.detail > 0.9)
  assert.ok(rate > 57)
})

test("each scene keeps its own level", () => {
  const pace = new Pace()
  pace.enter("a")
  pace.level.scale = 0.5
  pace.enter("b")
  assert.equal(pace.level.scale, 1)
  pace.enter("a")
  assert.equal(pace.level.scale, 0.5)
})

test("a very slow start is corrected within a few frames", () => {
  const pace = new Pace()
  for (let i = 0; i < 8; i++) pace.add(16)
  for (let i = 0; i < 3; i++) pace.add(400)
  assert.ok(pace.level.scale <= 0.4)
})

test("a device that cannot keep a higher resolution is asked less and less often", () => {
  const pace = new Pace()
  const raised = []
  let before = pace.level.scaleCeiling
  for (let i = 0; i < 120_000; i++) {
    pace.add(16.7 * Math.max(1, (pace.level.scale / 0.6) ** 2 * 1.2))
    if (pace.level.scaleCeiling > before) raised.push(i)
    before = pace.level.scaleCeiling
  }
  const gaps = raised.slice(1).map((at, i) => at - raised[i])
  assert.ok(raised.length > 3 && raised.length < 15, `${raised.length} attempts`)
  assert.ok(gaps.at(-1) > gaps[0] * 2, gaps.join(" "))
})

test("a screen with 120 frames per second keeps full quality at 60", () => {
  const { pace } = play({ refresh: 8.33, simulation: 2, picture: 14 }, 60)
  assert.equal(pace.level.scale, 1)
  assert.equal(pace.level.detail, 1)
})

test("the resolution stays above the lowest scale unless nothing else helps", () => {
  assert.ok(play({ refresh: 16.7, simulation: 2, picture: 140 }, 60).pace.level.scale >= 0.35)
  assert.ok(play({ refresh: 16.7, simulation: 2, picture: 2000 }, 60).pace.level.scale < 0.3)
})

test("a slow first few seconds do not leave the picture blurred", () => {
  const pace = new Pace({ scale: 0.9, detail: 0.6 })
  pace.enter("scene")
  for (let clock = 0; clock < 5000; clock += 120) pace.add(120)
  for (let clock = 0; clock < 15000; clock += 16.7) pace.add(16.7)
  assert.ok(pace.level.scale >= 0.9, String(pace.level.scale))
})

test("the resolution stays full when a phone reaches 30 frames per second", () => {
  const { pace } = play({ refresh: 16.7, simulation: 2, picture: 85 }, 60, { scale: 0.9, detail: 0.6 })
  assert.ok(pace.level.scale >= 0.6, String(pace.level.scale))
})

test("the resolution returns when lowering it does not help", () => {
  const pace = new Pace({ scale: 0.9, detail: 0.6 })
  pace.enter("scene")
  for (let i = 0; i < 1500; i++) pace.add(i % 2 ? 40 : 52)
  assert.ok(pace.level.scale >= 0.6, String(pace.level.scale))
})

test("a scene with a busy simulation also gives up pixels when the graphics card is the limit", () => {
  const pace = new Pace({ scale: 0.9, detail: 0.6 })
  pace.enter("fluid")
  const gaps = []
  for (let i = 0; i < 1500; i++) {
    const gap = Math.max(1, Math.ceil((34 * pace.level.scale ** 2) / 16.7)) * 16.7
    pace.simulate(7, 8)
    pace.add(gap)
    gaps.push(gap)
  }
  assert.ok(gaps.slice(-300).filter((gap) => gap < 17).length > 270)
  assert.ok(pace.level.scale >= 0.6, String(pace.level.scale))
})

test("a fast screen shows every second picture when it cannot show all, and a plain screen shows all", () => {
  for (const [refresh, share] of [[8.33, 0.5], [16.7, 1]]) {
    const pace = new Pace()
    pace.enter("scene")
    let [last, drawn, late] = [0, 0, false]
    const count = Math.round(20000 / refresh)
    for (let i = 1; i <= count; i++) {
      const now = i * refresh
      if (!pace.turn(now)) continue
      const fast = refresh < 12
      late = fast && !late && now - last < 12
      if (late) i++
      pace.add(now - last)
      last = now
      if (i > count / 2) drawn++
    }
    assert.ok(Math.abs(drawn / (count / 2) - share) < 0.08, `${refresh}: ${drawn / (count / 2)}`)
  }
})
