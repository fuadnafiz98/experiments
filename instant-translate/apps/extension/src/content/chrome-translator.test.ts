import { test } from "node:test"
import assert from "node:assert/strict"

const upper = (text: string) => text.split(/(<[^>]+>)/).map((part) => (part.startsWith("<") ? part : part.toUpperCase())).join("")

/** A stand-in for Chrome's translator that records each call; `mode` decides how it misbehaves. */
const calls: string[] = []
let mode: "good" | "merge" | "dropTags" | "capitalTags" | "failShared" = "good"
Object.assign(globalThis, {
  Translator: {
    availability: async () => "available",
    create: async () => ({
      async translate(text: string) {
        calls.push(text)
        if (mode === "failShared" && text.includes("\n")) throw new Error("translator failed")
        await new Promise((done) => setTimeout(done, 5))
        const lines = text.split("\n").map((line) => upper(mode === "dropTags" ? line.replace(/<[^>]+>/g, "") : line))
        const out = mode === "merge" && lines.length > 1 ? lines.join(" ") : lines.join("\n")
        return mode === "capitalTags" ? out.replace(/<(\/?)g/g, "<$1G") : out
      },
      destroy() {},
    }),
  },
})

const { translateWithChrome } = await import("./chrome-translator")

const seg = (id: number, text: string) => ({ id, text })
/** Each text sent, without the "[n] " number a shared call puts in front of it. */
const sentTexts = () => calls.flatMap((call) => call.split("\n").map((line) => line.replace(/^\[\d+\] /, "")))

async function run(segments: { id: number; text: string }[], priority = 1, signal = new AbortController().signal) {
  const out = new Map<number, string>()
  await translateWithChrome(segments, "de", "en", signal, (s, t) => out.set(s.id, t), priority)
  return out
}

test("segments from separate batches share one call, text on screen first", async () => {
  calls.length = 0
  mode = "good"
  const [a, b, c] = await Promise.all([
    run([seg(1, "eins"), seg(2, "zwei")]),
    run([seg(3, "drei <g1>vier</g1>")]),
    run([seg(4, "oben")], 0),
  ])
  assert.deepEqual([...a], [[1, "EINS"], [2, "ZWEI"]])
  assert.deepEqual([...b], [[3, "DREI <g1>VIER</g1>"]])
  assert.deepEqual([...c], [[4, "OBEN"]])
  // The first call starts at once with what was there; the rest is gathered into one call.
  assert.ok(calls.length <= 3, `calls: ${JSON.stringify(calls)}`)
  assert.ok(calls.some((call) => call.split("\n").length >= 2))
})

test("lines the translator merges into one are split at their numbers, in one call", async () => {
  calls.length = 0
  mode = "merge"
  const out = await run([seg(1, "eins"), seg(2, "zwei"), seg(3, "drei")])
  assert.equal(out.size, 3)
  assert.equal(out.get(2), "ZWEI")
  assert.equal(calls.length, 1)
})

test("a call whose numbers don't come back is translated text by text", async () => {
  calls.length = 0
  mode = "good"
  const out = await run([seg(1, "eins"), seg(2, "Fußnote [2] hier"), seg(3, "drei")])
  assert.equal(out.get(2), "FUSSNOTE [2] HIER")
  assert.equal(out.size, 3)
})

test("a shared call that fails is redone text by text", async () => {
  calls.length = 0
  mode = "failShared"
  const out = await run([seg(1, "eins"), seg(2, "zwei")])
  assert.deepEqual([...out].sort(), [[1, "EINS"], [2, "ZWEI"]])
})

test("placeholders written in capitals are read as the originals", async () => {
  calls.length = 0
  mode = "capitalTags"
  const out = await run([seg(1, "Klicken Sie <g1>hier</g1>"), seg(2, "Text")])
  assert.equal(out.get(1), "KLICKEN SIE <g1>HIER</g1>")
  assert.equal(calls.length, 1)
})

test("placeholders the translator drops are kept by translating around them", async () => {
  mode = "dropTags"
  const out = await run([seg(1, "Hallo <g1>Welt</g1>!"), seg(2, "Text")])
  assert.equal(out.get(1), "HALLO <g1>WELT</g1>!")
  assert.equal(out.get(2), "TEXT")
})

test("aborted work reports nothing", async () => {
  mode = "good"
  const controller = new AbortController()
  const pending = run([seg(1, "eins"), seg(2, "zwei")], 1, controller.signal)
  controller.abort()
  assert.equal((await pending).size, 0)
})

test("a sentence repeated across paragraphs is translated once", async () => {
  calls.length = 0
  mode = "good"
  const repeated = "Der Bahnhof wurde mehrfach erweitert und modernisiert."
  const out = await run([
    seg(1, `${repeated} Die Stadt liegt am Fluss und ist sehr alt, sagen viele Leute.`),
    seg(2, `Das Museum ist neu und zieht jedes Jahr Besucher aus dem ganzen Land an. ${repeated}`),
  ])
  assert.equal(out.get(1), `${repeated.toUpperCase()} DIE STADT LIEGT AM FLUSS UND IST SEHR ALT, SAGEN VIELE LEUTE.`)
  assert.equal(out.get(2), `DAS MUSEUM IST NEU UND ZIEHT JEDES JAHR BESUCHER AUS DEM GANZEN LAND AN. ${repeated.toUpperCase()}`)
  const sent = sentTexts()
  assert.equal(sent.filter((line) => line === repeated).length, 1)
})

test("sentences are split only outside placeholders", async () => {
  mode = "good"
  const out = await run([
    seg(1, "Die Stadt wurde im Mittelalter gegründet. Weitere Angaben unter <g1>Geschichte. Mehr dazu</g1>. Der Stadtrat tagt heute im Rathaus."),
  ])
  assert.equal(out.get(1), "DIE STADT WURDE IM MITTELALTER GEGRÜNDET. WEITERE ANGABEN UNTER <g1>GESCHICHTE. MEHR DAZU</g1>. DER STADTRAT TAGT HEUTE IM RATHAUS.")
  const sent = sentTexts()
  assert.ok(sent.includes("Der Stadtrat tagt heute im Rathaus."))
  assert.ok(sent.includes("Weitere Angaben unter <g1>Geschichte. Mehr dazu</g1>."))
})
