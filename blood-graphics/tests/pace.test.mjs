import assert from "node:assert/strict"
import { test } from "node:test"
import { Pace } from "../src/engine/pace.ts"

/** A device with a screen, a processor and a graphics card, which work side by side. `picture` is the time of the card at full scale. */
function play({ refresh = 16.7, simulation = 2, picture, timed = true, fixed = 0 }, seconds, start) {
  const pace = new Pace(start)
  pace.enter("scene")
  const [gaps, steps, scales] = [[], [], []]
  let [last, free, changes, busy] = [0, 0, 0, 0]
  for (let k = 1; k * refresh < seconds * 1000; k++) {
    const now = k * refresh
    if (now < free) continue
    if (!pace.turn(now)) continue
    const { scale, detail } = pace.level
    const cost = fixed + picture * scale * scale
    const work = simulation * detail
    const gap = now - last
    last = now
    free = now + Math.max(work, cost) - 0.5
    gaps.push(gap)
    steps.push(pace.step(gap))
    scales.push(scale)
    pace.simulate(work)
    if (timed) pace.measure(cost)
    if (pace.add(gap)) changes++
    busy = cost
  }
  const recent = gaps.slice(-300)
  const mean = recent.reduce((sum, gap) => sum + gap, 0) / recent.length
  return { pace, changes, steps, scales, busy: busy / mean, rate: 1000 / mean, even: recent.filter((gap) => Math.abs(gap - mean) < 2).length / recent.length }
}

test("a fast computer rises to full quality and stays there", () => {
  const { pace, rate } = play({ picture: 5 }, 30)
  assert.equal(pace.level.scale, 1)
  assert.equal(pace.level.detail, 1)
  assert.ok(rate > 59)
})

test("fast screens still show about 60 pictures a second, evenly", () => {
  for (const refresh of [1000 / 120, 1000 / 144, 1000 / 240]) {
    const { rate, even } = play({ refresh, picture: 3 }, 20)
    assert.ok(rate > 57 && rate < 75, `${refresh}: ${rate}`)
    assert.ok(even > 0.99)
  }
})

test("the graphics card is never kept busy all the time, although frames are on time", () => {
  for (const picture of [14, 20, 30]) {
    const { busy, rate, pace } = play({ picture }, 30)
    assert.ok(busy < 0.68, `${picture}: ${busy}`)
    assert.ok(rate > 59, String(rate))
    assert.ok(pace.level.scale >= 0.5, String(pace.level.scale))
  }
})

test("a slow card is found without a clock for the card", () => {
  const { rate, pace } = play({ picture: 32, timed: false }, 40)
  assert.ok(rate > 57, String(rate))
  assert.ok(pace.level.scale >= 0.55, String(pace.level.scale))
})

test("a slow simulation lowers the detail and keeps the sharpness", () => {
  const { pace, rate } = play({ simulation: 26, picture: 5 }, 40)
  assert.ok(rate > 57, String(rate))
  assert.ok(pace.level.scale >= 0.75, String(pace.level.scale))
  assert.ok(pace.level.detail < 0.65)
})

test("a scene with a busy simulation also gives up pixels when the card is the limit", () => {
  const { pace, busy } = play({ simulation: 7, picture: 34 }, 30, { scale: 0.9, detail: 0.6 })
  assert.ok(busy < 0.68, String(busy))
  assert.ok(pace.level.scale < 0.6)
})

test("a phone that only shows 30 frames keeps its quality", () => {
  const pace = new Pace()
  pace.enter("scene")
  for (let i = 1; i < 1200; i++) {
    if (!pace.turn(i * 33.4)) continue
    pace.simulate(2)
    pace.measure(4)
    pace.add(33.4)
  }
  assert.ok(pace.level.scale >= 0.75)
  assert.equal(pace.level.detail >= 0.25, true)
})

test("a device far too slow for 60 frames settles on an even 30", () => {
  const { even, rate } = play({ picture: 60, fixed: 17 }, 60)
  assert.ok(rate > 27 && rate < 32, String(rate))
  assert.ok(even > 0.95, String(even))
})

test("the picture hardly changes size once it has settled", () => {
  for (const picture of [8, 12, 18, 26]) for (const timed of [true, false]) {
    const { scales } = play({ picture, timed }, 120)
    const late = scales.slice(scales.length / 2)
    const changes = late.filter((scale, i) => i && scale !== late[i - 1]).length
    assert.ok(changes <= 8, `${picture} ${timed}: ${changes}`)
  }
})

test("a slow start does not leave the picture blurred", () => {
  const pace = new Pace({ scale: 0.75, detail: 0.6 })
  pace.enter("scene")
  for (let clock = 0; clock < 4000; clock += 120) pace.add(120)
  for (let clock = 0; clock < 15000; clock += 16.7) {
    pace.measure(4)
    pace.add(16.7)
  }
  assert.ok(pace.level.scale >= 0.9, String(pace.level.scale))
})

test("the scene moves by whole refreshes and does not lose time", () => {
  const pace = new Pace()
  let [real, moved] = [0, 0]
  for (let i = 0; i < 600; i++) {
    const gap = 1000 / 60 + (i % 3) - 1 + (i % 50 === 0 ? 1000 / 60 : 0)
    real += gap
    const step = pace.step(gap)
    moved += step
    assert.ok(Math.abs(step / (1000 / 60) - Math.round(step / (1000 / 60))) < 1e-6)
  }
  assert.ok(Math.abs(real - moved) < 34)
})

test("each scene keeps its own level", () => {
  const pace = new Pace()
  pace.enter("a")
  pace.level.scale = 0.5
  pace.enter("b")
  assert.equal(pace.level.scale, 0.75)
  pace.enter("a")
  assert.equal(pace.level.scale, 0.5)
})

/** Runs a scene whose simulation takes `simulation` milliseconds at full detail, with the given times between pictures. */
function run(pace, frames, gap, simulation, picture = 5) {
  for (let i = 0; i < frames; i++) {
    pace.simulate(simulation * pace.level.detail)
    pace.measure(picture)
    pace.add(gap)
  }
}

test("late pictures do not lower the detail of a simulation that is quick", () => {
  const pace = new Pace()
  pace.enter("scene")
  run(pace, 600, 16.7, 3.1)
  run(pace, 300, 25, 3.1)
  assert.equal(pace.level.detail, 1)
})

test("detail comes back after a busy moment", () => {
  const pace = new Pace()
  pace.enter("scene")
  run(pace, 300, 30, 14)
  assert.ok(pace.level.detail < 0.8, String(pace.level.detail))
  run(pace, 2400, 16.7, 3)
  assert.equal(pace.level.detail, 1)
})
