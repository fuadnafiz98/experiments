/**
 * Property tests (tear): however the network splits Claude's streamed answer into pieces, the
 * parser reports the same lines, in order, once each.
 */
import assert from "node:assert/strict"
import { gen, property } from "@anomaly/tear/pbt"
import { propTest } from "@anomaly/tear/pbt/node"
import { SegmentStreamParser, formatSegments } from "./protocol"

const line = gen.array(gen.constantFrom("Home", "Click", "<g1>", "</g1>", "<x2/>", "über", " ", "⟧", "€ 3,50"), { minLength: 1, maxLength: 6 })
  .map((parts) => parts.join("").trim())
  .filter((text) => text.length > 0)

propTest(
  "any split of the stream gives the same segments",
  property(gen.array(line, { minLength: 1, maxLength: 8 }), gen.array(gen.int({ min: 1, max: 12 }), { minLength: 1, maxLength: 20 }), gen.bool(), (lines, cuts, trailingNewline) => {
    const stream = formatSegments(lines.map((text, i) => ({ id: i, text }))) + (trailingNewline ? "\n" : "")
    const whole: [number, string][] = []
    const once = new SegmentStreamParser((i, t) => whole.push([i, t]))
    once.push(stream)
    once.end()

    const pieces: [number, string][] = []
    const partials: [number, string][] = []
    const split = new SegmentStreamParser((i, t) => pieces.push([i, t]), (i, t) => partials.push([i, t]))
    let at = 0
    for (let k = 0; at < stream.length; k++) {
      const size = cuts[k % cuts.length]!
      split.push(stream.slice(at, at + size))
      at += size
    }
    split.end()

    assert.deepEqual(pieces, whole, "the same segments whatever the split")
    assert.deepEqual(whole.map(([i]) => i), lines.map((_, i) => i + 1), "every line once, in order")
    for (const [i, partial] of partials) {
      const final = whole.find(([j]) => j === i)?.[1] ?? ""
      assert.ok(final.startsWith(partial.trim()) || partial.trim() === "", `a partial line is the start of its final text (${i})`)
    }
  }),
)
