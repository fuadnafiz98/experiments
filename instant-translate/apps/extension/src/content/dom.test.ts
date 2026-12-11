import { test } from "node:test"
import assert from "node:assert/strict"
import { parseHTML } from "linkedom"

const { window } = parseHTML("<!doctype html><html><body></body></html>")
Object.assign(globalThis, { Node: window.Node, HTMLInputElement: window.HTMLInputElement })

const { DomTranslator, parseTranslation } = await import("./dom")

function page(html: string) {
  const { document } = parseHTML(`<!doctype html><html><body>${html}</body></html>`)
  return document
}

test("reads paragraphs, list items and attributes in document order", () => {
  const document = page(`
    <h1>Willkommen</h1>
    <nav><ul><li><a href="/"><span>Startseite</span></a></li><li><a href="/k" title="Kontakt aufnehmen">Kontakt</a></li></ul></nav>
    <p>Klicken Sie <a href="/x">hier</a>, um <b>fortzufahren</b>.</p>
    <input placeholder="Suchen" type="text">
    <script>var x = "nicht übersetzen"</script>
    <p class="notranslate">Firmenname GmbH</p>
    <p>12 345</p>
  `)
  const translator = new DomTranslator()
  const units = translator.collect(document.body)
  assert.deepEqual(
    units.map((u) => u.source),
    [
      "Willkommen",
      "Startseite",
      "Kontakt aufnehmen",
      "Kontakt",
      "Klicken Sie <g1>hier</g1>, um <g2>fortzufahren</g2>.",
      "Suchen",
    ],
  )
})

test("writes translations into existing text nodes and keeps elements", () => {
  const document = page(`<p>Klicken Sie <a href="/x">hier</a>, um <b>fortzufahren</b>.</p>`)
  const link = document.querySelector("a")
  const translator = new DomTranslator()
  const [unit] = translator.collect(document.body)
  assert.ok(unit)
  assert.equal(translator.apply(unit.id, "Click <g1>here</g1> to <g2>continue</g2>."), true)
  assert.equal(document.querySelector("p")!.innerHTML, `Click <a href="/x">here</a> to <b>continue</b>.`)
  assert.equal(document.querySelector("a"), link)

  translator.restore()
  assert.equal(
    document.querySelector("p")!.innerHTML,
    `Klicken Sie <a href="/x">hier</a>, um <b>fortzufahren</b>.`,
  )
})

test("translates attributes and restores them", () => {
  const document = page(`<button title="Schließen">×</button><input type="submit" value="Absenden">`)
  const translator = new DomTranslator()
  const units = translator.collect(document.body)
  assert.deepEqual(units.map((u) => u.source), ["Schließen", "Absenden"])
  translator.apply(units[0]!.id, "Close")
  translator.apply(units[1]!.id, "Send")
  assert.equal(document.querySelector("button")!.getAttribute("title"), "Close")
  assert.equal(document.querySelector("input")!.getAttribute("value"), "Send")
  translator.restore()
  assert.equal(document.querySelector("button")!.getAttribute("title"), "Schließen")
})

test("skips text that is already translated or waiting for a translation", () => {
  const document = page(`<p>Hallo Welt</p>`)
  const translator = new DomTranslator()
  const [unit] = translator.collect(document.body)
  assert.equal(translator.collect(document.body).length, 0, "pending text is not read twice")
  translator.apply(unit!.id, "Hello world")
  assert.equal(translator.collect(document.body).length, 0, "translated text is not read again")
  const text = document.querySelector("p")!.firstChild as Text
  assert.equal(translator.isOwnTextChange(text), true)
})

test("re-reads text a page changes after translation, from the new value", () => {
  const document = page(`<p>Hallo</p>`)
  const translator = new DomTranslator()
  const [unit] = translator.collect(document.body)
  translator.apply(unit!.id, "Hello")
  const text = document.querySelector("p")!.firstChild as Text
  text.data = "Tschüss"
  assert.equal(translator.isOwnTextChange(text), false)
  const [again] = translator.collect(text)
  assert.equal(again?.source, "Tschüss")
})

test("drops a translation when the page changed the text in the meantime", () => {
  const document = page(`<p>Hallo</p>`)
  const translator = new DomTranslator()
  const [unit] = translator.collect(document.body)
  ;(document.querySelector("p")!.firstChild as Text).data = "Neu"
  assert.equal(translator.apply(unit!.id, "Hello"), false)
  assert.equal(document.querySelector("p")!.textContent, "Neu")
})

test("keeps inline code in place", () => {
  const document = page(`<p>Führen Sie <code>npm install</code> aus.</p>`)
  const translator = new DomTranslator()
  const [unit] = translator.collect(document.body)
  assert.equal(unit?.source, "Führen Sie <x1/> aus.")
  translator.apply(unit!.id, "Run <x1/>.")
  assert.equal(document.querySelector("p")!.innerHTML, "Run <code>npm install</code>.")
})

test("splits mixed block content into separate runs", () => {
  const document = page(`<div>Oben<div>Mitte</div>Unten</div>`)
  const units = new DomTranslator().collect(document.body)
  assert.deepEqual(units.map((u) => u.source), ["Oben", "Mitte", "Unten"])
})

test("moves inline elements when the translation changes word order, and moves them back", () => {
  const document = page(`<p>Sie müssen sich innerhalb von <b>zwei Wochen</b> beim <a href="#">Amt</a> anmelden.</p>`)
  const translator = new DomTranslator()
  const [unit] = translator.collect(document.body)
  assert.equal(unit?.source, "Sie müssen sich innerhalb von <g1>zwei Wochen</g1> beim <g2>Amt</g2> anmelden.")
  translator.apply(unit!.id, "You must register at the <g2>office</g2> within <g1>two weeks</g1>.")
  const p = document.querySelector("p")!
  assert.equal(p.innerHTML, `You must register at the <a href="#">office</a> within <b>two weeks</b>.`)
  translator.restore()
  assert.equal(p.innerHTML, `Sie müssen sich innerhalb von <b>zwei Wochen</b> beim <a href="#">Amt</a> anmelden.`)
})

test("parseTranslation tolerates moved, missing and unknown placeholders", () => {
  assert.deepEqual(parseTranslation("<g2>B</g2> und <g1>A</g1>", 3), [
    [{ child: 2 }, { text: " und " }, { child: 1 }],
    [{ text: "A" }],
    [{ text: "B" }],
  ])
  assert.deepEqual(parseTranslation("only text", 2), [[{ text: "only text" }], undefined])
  assert.deepEqual(parseTranslation("a <g9>b</g9> c", 2), [[{ text: "a " }, { text: "b" }, { text: " c" }], undefined])
  assert.deepEqual(parseTranslation("Run <x1/>.", 2), [[{ text: "Run " }, { child: 1 }, { text: "." }], undefined])
})
