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

test("translates buttons marked translate=no but keeps icons, links and other marked text", () => {
  const document = page(`
    <button translate="no" id="deny">Alle ablehnen</button>
    <button translate="no"><span>Notwendig</span></button>
    <div role="button" translate="no">Weiter einkaufen</div>
    <button class="material-icons notranslate">close</button>
    <a translate="no" href="/marke">Marke</a>
    <button translate="no"><span translate="no">Samsung Galaxy</span></button>
    <p translate="no">UVP 2799,– €</p>
  `)
  const units = new DomTranslator().collect(document.body)
  assert.deepEqual(
    units.map((u) => u.source),
    ["Alle ablehnen", "Notwendig", "Weiter einkaufen"],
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

test("never reads what a person typed into a text field", () => {
  const document = page(`<input type="text" value="Mein Geheimnis"><input type="submit" value="Senden">`)
  const translator = new DomTranslator()
  const [text, submit] = Array.from(document.querySelectorAll("input"))
  assert.deepEqual(translator.collectAttribute(text!, "value"), [])
  assert.equal(translator.collectAttribute(submit!, "value")[0]?.source, "Senden")
})

test("restores the page's latest text, not an older original", () => {
  const document = page(`<p>Alt</p>`)
  const translator = new DomTranslator()
  const text = document.querySelector("p")!.firstChild as Text
  translator.apply(translator.collect(document.body)[0]!.id, "Old")
  text.data = "Neu"
  translator.apply(translator.collect(text)[0]!.id, "New")
  translator.restore()
  assert.equal(text.data, "Neu")
})

test("streams a plain unit in, then finishes it; rolls back when it fails", () => {
  const document = page(`<p>Ein langer Satz</p><p>Noch ein Satz</p>`)
  const translator = new DomTranslator()
  const [first, second] = translator.collect(document.body)
  const [p1, p2] = Array.from(document.querySelectorAll("p"))
  translator.applyPartial(first!.id, "A long")
  assert.equal(p1!.textContent, "A long")
  assert.equal(translator.isOwnTextChange(p1!.firstChild as Text), true)
  assert.equal(translator.apply(first!.id, "A long sentence"), true)
  assert.equal(p1!.textContent, "A long sentence")

  translator.applyPartial(second!.id, "Another")
  translator.forget(second!.id)
  assert.equal(p2!.textContent, "Noch ein Satz")
  assert.equal(translator.collect(document.body).length, 0, "a failed unit isn't queued again by the rollback")
  translator.restore()
  assert.equal(p1!.textContent, "Ein langer Satz")
})

test("hints describe interface text", () => {
  const document = page(`<button>Speichern</button><h2>Fragen</h2><input placeholder="Suchen">`)
  const units = new DomTranslator().collect(document.body)
  assert.deepEqual(units.map((u) => u.hint), ["button", "heading", "placeholder"])
})

test("numbers the page updates in place stay in place inside the translated sentence", () => {
  const document = page(`<button>Warenkorb (<!-- -->3<!-- --> Artikel)</button>`)
  const button = document.querySelector("button")!
  const translator = new DomTranslator()
  const [unit] = translator.collect(document.body)
  assert.equal(unit!.source, "Warenkorb (<g1>3</g1> Artikel)")
  const count = Array.from(button.childNodes).find((n) => n.nodeType === 3 && (n as Text).data === "3") as Text
  // The page changed the number while the translation was on its way: still applied, number kept.
  count.data = "4"
  assert.equal(translator.collect(count, false).length, 0, "a changed number doesn't make the sentence new")
  assert.equal(translator.apply(unit!.id, "Cart (<g1>3</g1> items)"), true)
  assert.equal(button.textContent, "Cart (4 items)")
  count.data = "5"
  assert.equal(button.textContent, "Cart (5 items)")
  translator.restore()
  assert.equal(button.textContent, "Warenkorb (5 Artikel)")
})

test("translated options and buttons keep submitting their original values", () => {
  const document = page(`
    <select name="anrede"><option>Herr</option><option value="f">Frau</option></select>
    <input type="submit" name="aktion" value="Speichern"><input type="submit" value="Absenden">`)
  const translator = new DomTranslator()
  const units = translator.collect(document.body)
  assert.deepEqual(units.map((u) => u.source), ["Herr", "Frau", "Absenden"], "a named button's value is what the form sends")
  for (const unit of units) translator.apply(unit.id, `[${unit.source}]`)
  const [herr, frau] = Array.from(document.querySelectorAll("option"))
  assert.equal(herr!.textContent, "[Herr]")
  assert.equal(herr!.getAttribute("value"), "Herr")
  assert.equal(frau!.getAttribute("value"), "f")
  translator.restore()
  assert.equal(herr!.getAttribute("value"), null)
})

test("a draft can be replaced by the final translation", () => {
  const document = page(`<p>Klicken Sie <a href="#">hier</a>.</p><input placeholder="Suchen">`)
  const translator = new DomTranslator()
  const [text, attribute] = translator.collect(document.body)
  const p = document.querySelector("p")!
  assert.equal(translator.apply(text!.id, "Click <g1>here</g1> (draft).", true), true)
  assert.equal(translator.apply(attribute!.id, "Search (draft)", true), true)
  assert.equal(p.textContent, "Click here (draft).")
  assert.ok(translator.unit(text!.id), "still waiting for the final translation")
  assert.equal(translator.apply(text!.id, "Click <g1>here</g1>."), true)
  assert.equal(translator.apply(attribute!.id, "Search"), true)
  assert.equal(p.innerHTML, `Click <a href="#">here</a>.`)
  assert.equal(document.querySelector("input")!.getAttribute("placeholder"), "Search")
  translator.restore()
  assert.equal(p.innerHTML, `Klicken Sie <a href="#">hier</a>.`)
  assert.equal(document.querySelector("input")!.getAttribute("placeholder"), "Suchen")
})
