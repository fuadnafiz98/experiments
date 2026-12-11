/**
 * A dense server-rendered React shop must keep working after translation: filters, sorting, the
 * cart, menus, a live countdown, "load more" and form submissions, before and after React takes
 * over the page. A translator that wraps text in <font> elements, as many do, is run as a control:
 * it breaks this page, so these checks do catch broken pages.
 *
 * Run `npm run build` first, then `npm run test:e2e`.
 */
import { after, before, test } from "node:test"
import assert from "node:assert/strict"
import type { Page } from "playwright"
import { configure, launch, startClaudeStub, type ClaudeStub, type Launched } from "./harness"
import { startPages } from "./pages/server"
import { resolve } from "node:path"

let pages: Awaited<ReturnType<typeof startPages>>
let stub: ClaudeStub
let browser: Launched

before(async () => {
  pages = await startPages()
  stub = await startClaudeStub({ firstToken: 150, charsPerSecond: 20_000, callMs: 1, charMs: 0.01 })
  browser = await launch(process.env.DIST ?? resolve(import.meta.dirname, "../dist"), stub)
})

after(async () => {
  await browser?.context.close()
  pages?.server.close()
  stub?.server.close()
})

interface Opened {
  page: Page
  errors: string[]
}

async function open(path: string): Promise<Opened> {
  const page = await browser.context.newPage()
  const errors: string[] = []
  page.on("pageerror", (error) => errors.push(error.message))
  await page.goto(pages.origin + path)
  return { page, errors }
}

const text = (page: Page, selector: string) => page.locator(selector).first().innerText()

/** Uses the shop the way a person would and checks that each step does what it should. */
async function useShop({ page, errors }: Opened, marker: string): Promise<void> {
  // Translated, and React has taken over without throwing the page away.
  await page.waitForFunction((m) => document.querySelector("h1")?.textContent?.includes(m), marker)
  await page.waitForFunction(() => (window as any).hydratedAt > 0)
  assert.deepEqual(await page.evaluate(() => (window as any).recoverableErrors), [], "React kept the server-rendered page")

  // The cart counter updates inside the translated sentence.
  await page.locator("[data-add='1']").click()
  await page.locator("[data-add='1']").click()
  await page.waitForFunction(() => document.querySelector("[data-testid=cart]")?.getAttribute("data-count") === "2")
  assert.match(await text(page, "[data-testid=cart]"), new RegExp(`^${escape(marker)}\\S.*\\(2 .*\\)$`))

  // The countdown keeps ticking in the translated sentence, without stray digits.
  const first = await text(page, ".countdown")
  await page.waitForFunction((t) => document.querySelector(".countdown")?.textContent !== t, first)
  assert.match(await text(page, ".countdown"), /\d\d:\d\d:\d\d$/)
  assert.doesNotMatch(await text(page, ".countdown"), /\d\d:\d\d:\d{3}/)

  // Filtering re-renders the grid.
  await page.locator("[data-brand='Samsung'][type=checkbox]").check()
  await page.waitForFunction(() => document.querySelectorAll(".product").length === 8)
  assert.deepEqual(new Set(await page.locator(".product").evaluateAll((els) => els.map((el) => el.getAttribute("data-brand")))), new Set(["Samsung"]))
  assert.match(await text(page, ".result-count"), /^8 /)
  await page.locator("[data-brand='Samsung'][type=checkbox]").uncheck()

  // Sorting by the second option, whose label is translated, still sorts by price.
  await page.locator(".sort select").selectOption({ index: 1 })
  await page.waitForFunction(() => {
    const prices = [...document.querySelectorAll(".product")].map((el) => Number(el.getAttribute("data-price")))
    return prices.length > 90 && prices.every((p, i) => i === 0 || prices[i - 1]! <= p)
  })
  assert.equal(await page.locator(".sort select").inputValue(), "Preis aufsteigend")

  // A menu opened later is translated.
  await page.locator("[data-menu='2']").click()
  await page.waitForFunction((m) => document.querySelector(".flyout a")?.textContent?.startsWith(m), marker)

  // "Load more" adds products, and they are translated.
  await page.locator(".more").click()
  await page.waitForFunction(() => document.querySelectorAll(".product").length === 144)
  await page.waitForFunction((m) => [...document.querySelectorAll(".product h3")].every((h) => h.textContent!.includes(m)), marker)

  // The cart dialog: open it, remove the product, see the empty message.
  await page.locator("[data-testid=cart]").click()
  await page.locator(".cart .remove").click()
  await page.waitForFunction((m) => document.querySelector(".cart .empty")?.textContent?.startsWith(m), marker)

  // The form still submits what the site expects, not the translated labels.
  await page.locator("select[name=anrede]").selectOption({ index: 1 })
  await page.locator("input[name=email]").fill("person@example.com")
  await page.locator("input[name=aktion]").click()
  const submitted = await page.waitForFunction(() => (window as any).submitted).then((h) => h.jsonValue() as Promise<string>)
  assert.match(submitted, /anrede=Herr/)
  assert.match(submitted, /aktion=Jetzt\+anmelden/)

  await page.locator(".cookies .accept").click()
  await page.locator(".cookies").waitFor({ state: "detached" })
  assert.deepEqual(errors, [])
}

const escape = (s: string) => s.replace(/[[\]]/g, "\\$&")

test("the shop keeps working when translated with Chrome's translator", async () => {
  await configure(browser.worker, { engine: "chrome", alwaysTranslate: ["localhost"] }, "")
  const opened = await open("/shop")
  await useShop(opened, "[CH] ")

  // Showing the original puts back the German text, and the page keeps working.
  const tabId = await browser.worker.evaluate(async (url) => (await chrome.tabs.query({ url }))[0]!.id!, opened.page.url())
  await browser.worker.evaluate((id) => chrome.tabs.sendMessage(id, { type: "toggle" }, { frameId: 0 }), tabId)
  await opened.page.waitForFunction(() => document.querySelector("h1")?.textContent === "Alle Produkte im Angebot")
  assert.match(await text(opened.page, "[data-testid=cart]"), /^Warenkorb \(0 Artikel\)$/)
  await opened.page.locator("[data-add='2']").click()
  await opened.page.waitForFunction(() => document.querySelector("[data-testid=cart]")?.textContent === "Warenkorb (1 Artikel)")
  assert.equal(await opened.page.locator("select[name=anrede] option").first().getAttribute("value"), null)
  assert.deepEqual(opened.errors, [])
  await opened.page.close()
})

test("the shop keeps working when translated with Claude, with a first draft from Chrome", async () => {
  await configure(browser.worker, { engine: "claude", instantPreview: true, alwaysTranslate: ["localhost"] })
  const opened = await open("/shop")
  await useShop(opened, "[EN] ")
  await opened.page.close()
})

test("control: a translator that wraps text in <font> elements breaks the same page", async () => {
  await configure(browser.worker, { alwaysTranslate: [] })
  const opened = await open("/shop")
  await opened.page.waitForFunction(() => (window as any).hydratedAt > 0)
  // What many page translators do: each text node is replaced by <font> elements holding the translation.
  await opened.page.evaluate(() => {
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT)
    const nodes: Text[] = []
    for (let n = walker.nextNode(); n; n = walker.nextNode()) if (/\p{L}|\d/u.test((n as Text).data)) nodes.push(n as Text)
    for (const node of nodes) {
      const outer = document.createElement("font")
      const inner = document.createElement("font")
      inner.textContent = node.data.replace(/\p{L}+/gu, (w) => `~${w}`)
      outer.append(inner)
      node.replaceWith(outer)
    }
  })
  await opened.page.locator("[data-add='1']").click()
  await opened.page.waitForFunction(() => document.querySelector("[data-testid=cart]")?.getAttribute("data-count") === "1")
  const cart = await text(opened.page, "[data-testid=cart]")
  await opened.page.locator("[data-brand='Samsung'][type=checkbox]").check().catch(() => undefined)
  await opened.page.waitForTimeout(300)
  const broken = !cart.includes("1") || opened.errors.length > 0
  assert.ok(broken, `expected the <font> translator to break the page; cart shows "${cart}", errors: ${opened.errors.join("; ")}`)
  await opened.page.close()
})
