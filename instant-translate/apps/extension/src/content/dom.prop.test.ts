/**
 * Property tests (tear): for any generated page and any shape of translation, good or broken,
 * writing translations never creates, removes or re-parents elements, never changes numbers the
 * page owns or values a form submits, and "Show original" gives back the exact original HTML.
 */
import assert from "node:assert/strict"
import { parseHTML } from "linkedom"
import { gen, property } from "@anomaly/tear/pbt"
import { propTest } from "@anomaly/tear/pbt/node"
import { mangleGen, pageGen, renderPage, translate } from "../testing/pages"

const { window } = parseHTML("<!doctype html><html><body></body></html>")
Object.assign(globalThis, { Node: window.Node, HTMLInputElement: window.HTMLInputElement })
const { DomTranslator } = await import("./dom")

function load(html: string) {
  const { document } = parseHTML(`<!doctype html><html><body>${html}</body></html>`)
  return document
}

/** What must not change while a page is translated. */
function structure(body: Element) {
  const elements = Array.from(body.querySelectorAll("*"))
  return {
    elements,
    parents: elements.map((el) => el.parentNode),
    numbers: textNodes(body).filter((t) => !/\p{L}/u.test(t.data) && t.data.trim()).map((t) => [t, t.data] as const),
    submitted: formValues(body),
  }
}

function textNodes(root: Node): Text[] {
  const out: Text[] = []
  const walk = (node: Node) => {
    if (node.nodeType === 3) out.push(node as Text)
    for (const child of Array.from(node.childNodes)) walk(child)
  }
  walk(root)
  return out
}

/** What a form would send: option values and named button values. */
function formValues(body: Element): string[] {
  return [
    ...Array.from(body.querySelectorAll("option")).map((o) => o.getAttribute("value") ?? (o.textContent ?? "").replace(/\s+/g, " ").trim()),
    ...Array.from(body.querySelectorAll("input[name]")).map((i) => i.getAttribute("value") ?? ""),
  ]
}

propTest(
  "translating keeps elements, numbers and form values; restoring gives back the exact page",
  property(pageGen, gen.array(mangleGen, { minLength: 1, maxLength: 12 }), gen.bool(), (blocks, mangles, withDraft, cx) => {
    const document = load(renderPage(blocks))
    const body = document.body
    const original = body.innerHTML
    const before = structure(body)
    const translator = new DomTranslator()
    const units = translator.collect(body)
    cx.collect(units.length > 4 ? "many units" : "few units")
    const kept: string[] = []
    units.forEach((unit, i) => {
      const mangle = mangles[i % mangles.length]!
      if (withDraft) translator.apply(unit.id, translate(unit.source, "drop tags"), true)
      if (!translator.apply(unit.id, translate(unit.source, mangle))) kept.push(unit.source)
    })

    const after = structure(body)
    assert.equal(after.elements.length, before.elements.length, "no element created or removed")
    // Word order may move inline elements among their siblings, but never to another parent.
    assert.ok(before.elements.every((el, i) => el.isConnected && el.parentNode === before.parents[i]), "every element stays under its parent")
    const changed = before.numbers.filter(([node, value]) => node.isConnected && node.data !== value).map(([n, v]) => `${v} -> ${n.data}`)
    assert.deepEqual(changed, [], "numbers the page owns are never written")
    assert.deepEqual(after.submitted, before.submitted, "a form sends the same values")
    // Only text whose translation was turned down (an empty answer) is read again.
    const again = translator.collect(body).map((u) => u.source).filter((source) => !kept.includes(source))
    assert.deepEqual(again, [], "nothing is queued again by the extension's own writes")

    translator.restore()
    assert.equal(body.innerHTML, original, "Show original restores the exact page")
  }),
)
