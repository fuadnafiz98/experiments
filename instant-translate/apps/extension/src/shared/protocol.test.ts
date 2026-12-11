import { test } from "node:test"
import assert from "node:assert/strict"
import { SegmentStreamParser, formatSegments, placeholdersMatch } from "./protocol"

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

test("hints go into the marker and are accepted back", () => {
  assert.equal(formatSegments([{ id: 1, text: "Speichern", hint: "button" }]), "⟦1|button⟧ Speichern")
  const seen: [number, string][] = []
  const parser = new SegmentStreamParser((i, t) => seen.push([i, t]))
  parser.push("⟦1|button⟧ Save\n")
  assert.deepEqual(seen, [[1, "Save"]])
})

test("reports the growing line of a streaming segment", () => {
  const partials: [number, string][] = []
  const parser = new SegmentStreamParser(() => {}, (i, t) => partials.push([i, t]))
  parser.push("⟦1⟧ A long")
  parser.push(" sentence")
  assert.deepEqual(partials, [
    [1, "A long"],
    [1, "A long sentence"],
  ])
})

test("checks that placeholders survive translation", () => {
  assert.equal(placeholdersMatch("a <g1>b</g1> <x2/>", "<x2/> x <g1>y</g1>"), true)
  assert.equal(placeholdersMatch("a <g1>b</g1>", "a b"), false)
})
