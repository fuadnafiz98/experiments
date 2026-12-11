/**
 * Model test (tear): a page and the extension take turns, in every order tear can find.
 *
 * The page does what frameworks do: rewrites text, updates numbers in place, adds and removes
 * blocks, changes tooltips. The extension reads the page, shows drafts, streams partial lines,
 * writes translations (well formed or broken), gives up on some, and shows the original.
 *
 * A twin copy of the page gets only the page's own changes. After every step the translated page
 * must have the same elements under the same parents, the same numbers and the same form values
 * as the twin; after "Show original" it must be identical to the twin, byte for byte.
 *
 *   npx tear test tear/page.tear.ts --runs 500
 */
import { parseHTML } from "linkedom"
import { assert, choice, expect, g, generated, host, test, type Choice } from "@anomaly/tear/mbt"
import { renderBlock, translate, type Block, type Mangle } from "../src/testing/pages"

const { window } = parseHTML("<!doctype html><html><body></body></html>")
Object.assign(globalThis, { Node: window.Node, HTMLInputElement: window.HTMLInputElement })
const { DomTranslator } = await import("../src/content/dom")

/** The planted bug for `--plant-bug`: "Show original" forgets text the page changed meanwhile. */
const BUG = "restore_overwrites_page_text"

const BLOCKS: Block[] = [
  { kind: "text", tag: "p", parts: [{ kind: "words", words: ["Lieferung", "morgen"] }, { kind: "element", tag: "a", words: ["Hilfe"], title: "Hilfe anzeigen" }, { kind: "words", words: ["kostenlos"] }] },
  { kind: "text", tag: "button", parts: [{ kind: "words", words: ["Warenkorb", "("] }, { kind: "number", value: 3 }, { kind: "words", words: ["Artikel)"] }] },
  { kind: "text", tag: "li", parts: [{ kind: "element", tag: "b", words: ["Angebot"] }, { kind: "number", value: 12 }, { kind: "br" }, { kind: "words", words: ["Größe"] }] },
  { kind: "select", options: [{ label: "Herr" }, { label: "Frau", value: "f" }] },
  { kind: "submit", name: "aktion", value: "Jetzt anmelden" },
  { kind: "input", placeholder: "Wonach suchen Sie?" },
  { kind: "text", tag: "h2", parts: [{ kind: "words", words: ["Konto"] }, { kind: "code", text: "npm" }, { kind: "element", tag: "em", words: ["über", "Straße"] }] },
]
const WORDS = ["Neu", "Lieferung heute", "Angebot endet", "Konto öffnen", "3 Tage"]

type Act =
  | { op: "addBlock"; block: number }
  | { op: "removeBlock"; pick: number }
  | { op: "setText"; pick: number; word: number }
  | { op: "setNumber"; pick: number; value: number }
  | { op: "setTitle"; pick: number; word: number }
  | { op: "read" }
  | { op: "draft"; pick: number }
  | { op: "partial"; pick: number }
  | { op: "translate"; pick: number; mangle: Mangle }
  | { op: "giveUp"; pick: number }
  | { op: "showOriginal" }

/** One page in two copies: `page` is translated, `twin` only ever gets the page's own changes. */
class Twins {
  readonly page = parseHTML("<!doctype html><html><body></body></html>").document
  readonly twin = parseHTML("<!doctype html><html><body></body></html>").document
  readonly translator = new DomTranslator()
  /** Every node of the page and its twin, paired when they were created. */
  readonly pairs = new Map<Node, Node>()
  readonly blocks: [Element, Element][] = []
  pending: number[] = []

  /** Each text node's value when the extension first read it (used by the planted bug). */
  readonly firstRead = new Map<Text, string>()

  constructor(readonly buggy: boolean) {
    this.pairs.set(this.page.body, this.twin.body)
  }

  add(block: number): void {
    const html = `<div class="block">${renderBlock(BLOCKS[block]!)}</div>`
    const a = this.page.createElement("div")
    const b = this.twin.createElement("div")
    a.innerHTML = html
    b.innerHTML = html
    const [blockA, blockB] = [a.firstElementChild!, b.firstElementChild!]
    this.pair(blockA, blockB)
    this.page.body.append(blockA)
    this.twin.body.append(blockB)
    this.blocks.push([blockA, blockB])
  }

  private pair(a: Node, b: Node): void {
    this.pairs.set(a, b)
    const ca = Array.from(a.childNodes)
    const cb = Array.from(b.childNodes)
    ca.forEach((child, i) => this.pair(child, cb[i]!))
  }

  /** Text nodes still on the page, with letters or numbers, in a stable order. */
  texts(numbers: boolean): [Text, Text][] {
    const out: [Text, Text][] = []
    for (const [a, b] of this.pairs) {
      if (a.nodeType !== 3 || !a.isConnected) continue
      const data = (b as Text).data
      if (numbers ? /^\d+$/.test(data) : /\p{L}/u.test(data)) out.push([a as Text, b as Text])
    }
    return out
  }

  titled(): [Element, Element][] {
    return [...this.pairs].filter(([a]) => a.nodeType === 1 && a.isConnected && (a as Element).hasAttribute("title")) as [Element, Element][]
  }

  /** What the extension's watcher reads after the page changed: everything new or changed. */
  read(): void {
    for (const [a] of this.texts(false)) if (!this.firstRead.has(a)) this.firstRead.set(a, a.data)
    for (const unit of this.translator.collect(this.page.body)) this.pending.push(unit.id)
    this.pending = this.pending.filter((id) => this.translator.unit(id))
  }

  unit(pick: number) {
    this.pending = this.pending.filter((id) => this.translator.unit(id))
    if (!this.pending.length) return undefined
    return this.translator.unit(this.pending[pick % this.pending.length]!)
  }

  showOriginal(): void {
    if (this.buggy) {
      // Planted: put back the text as first read, ignoring what the page wrote since.
      this.translator.restore()
      for (const [a, value] of this.firstRead) if (a.isConnected) a.data = value
      this.pending = []
      return
    }
    this.translator.restore()
    this.pending = []
  }
}

const app = host<Twins, Act, string, { blocks: number; pending: number }>({
  open: (ctx) => {
    const twins = new Twins(ctx.bug === BUG)
    twins.add(0)
    twins.add(1)
    return twins
  },
  act: (t, a) => {
    const result = perform(t, a)
    // The extension's watcher runs after every change the page makes, before anything else can.
    if (["addBlock", "removeBlock", "setText", "setNumber", "setTitle"].includes(a.op)) t.read()
    return result
  },
  observe: (t) => ({ blocks: t.blocks.length, pending: t.pending.length }),
})

function perform(t: Twins, a: Act): string {
    switch (a.op) {
      case "addBlock":
        t.add(a.block)
        return "added"
      case "removeBlock": {
        if (!t.blocks.length) return "none"
        const [[blockA, blockB]] = t.blocks.splice(a.pick % t.blocks.length, 1)
        blockA!.remove()
        blockB!.remove()
        return "removed"
      }
      case "setText": {
        const texts = t.texts(false)
        if (!texts.length) return "none"
        const [na, nb] = texts[a.pick % texts.length]!
        na.data = nb.data = WORDS[a.word % WORDS.length]!
        return "text"
      }
      case "setNumber": {
        const numbers = t.texts(true)
        if (!numbers.length) return "none"
        const [na, nb] = numbers[a.pick % numbers.length]!
        na.data = nb.data = String(a.value)
        return "number"
      }
      case "setTitle": {
        const titled = t.titled()
        if (!titled.length) return "none"
        const [ea, eb] = titled[a.pick % titled.length]!
        const value = WORDS[a.word % WORDS.length]!
        ea.setAttribute("title", value)
        eb.setAttribute("title", value)
        return "title"
      }
      case "read":
        t.read()
        return `pending ${t.pending.length}`
      case "draft": {
        const unit = t.unit(a.pick)
        if (!unit) return "none"
        return String(t.translator.apply(unit.id, translate(unit.source, "drop tags"), true))
      }
      case "partial": {
        const unit = t.unit(a.pick)
        if (!unit) return "none"
        t.translator.applyPartial(unit.id, "EN " + unit.source.split(" ")[0])
        return "partial"
      }
      case "translate": {
        const unit = t.unit(a.pick)
        if (!unit) return "none"
        return String(t.translator.apply(unit.id, translate(unit.source, a.mangle)))
      }
      case "giveUp": {
        const unit = t.unit(a.pick)
        if (!unit) return "none"
        t.translator.forget(unit.id)
        return "forgot"
      }
      case "showOriginal":
        t.showOriginal()
        return "restored"
    }
}

const pick = g.int(0, 7)

export default test<Act, { restored: boolean }, { app: typeof app }>({
  id: "page-and-extension",
  description: "a changing page, translated and restored in any order",
  maxSteps: 30,
  bug: BUG,
  hosts: { app },
  state: () => ({ restored: false }),
  choices(): Choice<Act>[] {
    return [
      choice<Act>({ op: "read" }, 4),
      generated("translate", g.object({ op: "translate" as const, pick, mangle: g.frequency([6, g.constant("mark")], [2, g.constant("reverse")], [1, g.element(["drop tags", "unknown tag", "empty", "unbalanced", "extra text"])]) }), 5),
      generated("draft", g.object({ op: "draft" as const, pick }), 2),
      generated("partial", g.object({ op: "partial" as const, pick }), 1),
      generated("giveUp", g.object({ op: "giveUp" as const, pick }), 1),
      generated("setText", g.object({ op: "setText" as const, pick, word: g.int(0, 4) }), 2),
      generated("setNumber", g.object({ op: "setNumber" as const, pick, value: g.int(0, 120) }), 2),
      generated("setTitle", g.object({ op: "setTitle" as const, pick, word: g.int(0, 4) }), 1),
      generated("addBlock", g.object({ op: "addBlock" as const, block: g.int(0, BLOCKS.length - 1) }), 1),
      generated("removeBlock", g.object({ op: "removeBlock" as const, pick }), 1),
      choice<Act>({ op: "showOriginal" }, 1),
    ] as Choice<Act>[]
  },
  act(w, a) {
    w.state.restored = a.op === "showOriginal"
    w.hosts.app.send(a)
  },
  check(w) {
    const t = w.apps.app as Twins
    // Same elements under the same parents as the twin (inline elements may change places among siblings).
    for (const [a, b] of t.pairs) {
      if (a.nodeType !== 1 || a === t.page.body) continue
      expect(a.isConnected, "element-presence").toEqual(b.isConnected)
      if (a.isConnected) assert(t.pairs.get(a.parentNode!) === b.parentNode, "element-parent", `${(a as Element).tagName} moved from ${(b.parentNode as Element)?.tagName} to ${(a.parentNode as Element)?.tagName}`)
    }
    // Numbers the page owns always show the page's value.
    for (const [a, b] of t.texts(true)) expect(a.data, "page-numbers").toEqual(b.data)
    // A form sends what it would without the extension.
    const values = (d: Document) => [
      ...Array.from(d.querySelectorAll("option")).map((o) => o.getAttribute("value") ?? o.textContent!.trim()),
      ...Array.from(d.querySelectorAll("input[name]")).map((i) => i.getAttribute("value")),
    ]
    expect(values(t.page), "form-values").toEqual(values(t.twin))
    // "Show original" gives back exactly the page as the page itself left it.
    if (w.state.restored) expect(t.page.body.innerHTML, "show-original").toEqual(t.twin.body.innerHTML)
  },
})
