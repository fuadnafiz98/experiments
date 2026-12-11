import { test } from "node:test"
import assert from "node:assert/strict"
import { SegmentStreamParser, formatSegments } from "./protocol"

test("formats segments with batch-local markers", () => {
  assert.equal(
    formatSegments([
      { id: 40, text: "Startseite" },
      { id: 41, text: "Klicken Sie <g1>hier</g1>" },
    ]),
    "⟦1⟧ Startseite\n⟦2⟧ Klicken Sie <g1>hier</g1>",
  )
})

test("emits each segment as soon as its line is complete", () => {
  const seen: [number, string][] = []
  const parser = new SegmentStreamParser((i, t) => seen.push([i, t]))
  parser.push("⟦1⟧ Ho")
  assert.deepEqual(seen, [])
  parser.push("me\n⟦2")
  assert.deepEqual(seen, [[1, "Home"]])
  parser.push("⟧ Click <g1>here</g1>\n⟦3⟧ Last")
  assert.deepEqual(seen, [
    [1, "Home"],
    [2, "Click <g1>here</g1>"],
  ])
  parser.end()
  assert.deepEqual(seen.at(-1), [3, "Last"])
})

test("ignores text outside markers", () => {
  const seen: [number, string][] = []
  const parser = new SegmentStreamParser((i, t) => seen.push([i, t]))
  parser.push("Here is the translation:\n\n⟦1⟧ Hello\n")
  parser.end()
  assert.deepEqual(seen, [[1, "Hello"]])
})
