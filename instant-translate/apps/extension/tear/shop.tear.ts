/**
 * Model test (tear) of the whole extension in Chromium: a person uses the dense React shop in a
 * random order while translation is turned on and off, with either translator.
 *
 * After every step: no page errors, React never threw the page away, the cart counter matches the
 * cart, the grid matches the brand filter and the sort order, the product counter matches the
 * grid, the form still submits German values, and once translation settles the page is fully in
 * one language: translated while on, the original German while off.
 *
 * Real browser timing varies, so a replay can take a different path; a failure still shrinks and
 * prints its steps. Run `npm run build` first:
 *   npx tear test tear/shop.tear.ts --runs 20
 */
import { resolve } from "node:path"
import type { Page } from "playwright"
import { assert, choice, expect, g, generated, host, test, type Choice } from "@anomaly/tear/mbt"
import { configure, launch, startClaudeStub, type Launched } from "../e2e/harness"
import { startPages } from "../e2e/pages/server"

type Engine = "chrome" | "claude"

type Act =
  | { op: "add"; product: number }
  | { op: "brand"; brand: number }
  | { op: "sort"; option: number }
  | { op: "more" }
  | { op: "menu"; menu: number }
  | { op: "cart" }
  | { op: "remove" }
  | { op: "scroll"; screens: number }
  | { op: "toggle" }
  | { op: "submit"; salutation: number }

const BRANDS = ["Samsung", "Sony", "LG", "Philips", "Bosch", "Siemens"]
const SORTS = ["Beliebtheit", "Preis aufsteigend", "Preis absteigend", "Beste Bewertung"]
const SALUTATIONS = ["Frau", "Herr", "Divers"]

interface Snapshot {
  errors: string[]
  recoverable: string[]
  translated: boolean
  cartCount: string
  cartText: string
  products: { brand: string; price: number; rating: string }[]
  brands: string[]
  sort: string
  resultCount: string
  germanLeft: string[]
  markedLeft: number
  submitted: string
}

let shared: Promise<{ browser: Launched; origin: string }> | null = null
function environment() {
  shared ??= (async () => {
    const pages = await startPages()
    const stub = await startClaudeStub({ firstToken: 80, charsPerSecond: 40_000, callMs: 1, charMs: 0.005 })
    const browser = await launch(process.env.DIST ?? resolve(import.meta.dirname, "../dist"), stub)
    return { browser, origin: pages.origin }
  })()
  return shared
}

class Session {
  errors: string[] = []
  translated = true
  constructor(readonly page: Page, readonly browser: Launched) {
    page.on("pageerror", (error) => this.errors.push(error.message))
  }

  async tabId(): Promise<number> {
    return this.browser.worker.evaluate(async (url) => (await chrome.tabs.query({ url }))[0]!.id!, this.page.url())
  }

  /** Waits until the page has stopped changing (translation and React both quiet). */
  async settle(): Promise<void> {
    await this.page.evaluate(
      () =>
        new Promise<void>((done) => {
          let timer = setTimeout(finish, 250)
          const observer = new MutationObserver(() => {
            clearTimeout(timer)
            timer = setTimeout(finish, 250)
          })
          const limit = setTimeout(finish, 6000)
          function finish() {
            observer.disconnect()
            clearTimeout(limit)
            done()
          }
          // The countdown ticks every second; ignore it.
          observer.observe(document.body, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ["title", "placeholder", "aria-label", "value"] })
          const countdown = document.querySelector(".countdown")
          if (countdown) observer.disconnect(), observer.observe(document.querySelector(".layout")!, { subtree: true, childList: true, characterData: true })
        }),
    )
  }

  async snapshot(): Promise<Snapshot> {
    await this.settle()
    const page = await this.page.evaluate(() => {
      const text = (s: string) => document.querySelector(s)?.textContent ?? ""
      const visibleText: string[] = []
      const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT)
      let marked = 0
      for (let n = walker.nextNode() as Text | null; n; n = walker.nextNode() as Text | null) {
        if (!/\p{L}/u.test(n.data) || n.parentElement?.closest("script,style,option,.countdown")) continue
        if (/\[(EN|CH)\] /.test(n.data)) marked++
        else visibleText.push(n.data.trim())
      }
      return {
        recoverable: ((window as any).recoverableErrors ?? []) as string[],
        cartCount: document.querySelector("[data-testid=cart]")?.getAttribute("data-count") ?? "",
        cartText: text("[data-testid=cart]"),
        products: [...document.querySelectorAll(".product")].map((p) => ({
          brand: p.getAttribute("data-brand")!,
          price: Number(p.getAttribute("data-price")),
          rating: p.querySelector(".rating")?.getAttribute("title") ?? "",
        })),
        brands: [...document.querySelectorAll<HTMLInputElement>(".filters input:checked")].map((i) => i.getAttribute("data-brand")!),
        sort: document.querySelector<HTMLSelectElement>(".sort select")?.value ?? "",
        resultCount: text(".result-count"),
        germanLeft: visibleText,
        markedLeft: marked,
        submitted: String((window as any).submitted ?? ""),
      }
    })
    return { ...page, errors: [...this.errors], translated: this.translated }
  }
}

const shop = host<Session, Act, Snapshot, Snapshot>({
  open: async (ctx) => {
    const { browser, origin } = await environment()
    const engine: Engine = Number(ctx.seed % 2n) === 0 ? "chrome" : "claude"
    await configure(browser.worker, { engine, instantPreview: true, alwaysTranslate: ["localhost"] }, engine === "claude" ? "sk-ant-test" : "")
    for (const old of browser.context.pages()) await old.close()
    const page = await browser.context.newPage()
    const session = new Session(page, browser)
    await page.goto(`${origin}/shop?script=${300 + Number(ctx.seed % 900n)}`)
    await page.waitForFunction(() => (window as any).hydratedAt > 0)
    return session
  },
  act: async (s, a) => {
    const page = s.page
    switch (a.op) {
      case "add": {
        const button = page.locator(`.product:not(:has(button[disabled])) .add`).nth(a.product)
        if (await button.count()) await button.click()
        break
      }
      case "brand":
        await page.locator(`.filters input[data-brand='${BRANDS[a.brand]}']`).click()
        break
      case "sort":
        await page.locator(".sort select").selectOption({ index: a.option })
        break
      case "more":
        await page.locator(".more").click()
        break
      case "menu":
        await page.locator(`[data-menu='${a.menu}']`).click()
        break
      case "cart":
        await page.locator("[data-testid=cart]").click()
        break
      case "remove": {
        const remove = page.locator(".cart .remove").first()
        if (await remove.count()) await remove.click()
        break
      }
      case "scroll":
        await page.mouse.wheel(0, a.screens * 700)
        break
      case "toggle":
        await s.browser.worker.evaluate((id) => chrome.tabs.sendMessage(id, { type: "toggle" }, { frameId: 0 }), await s.tabId())
        s.translated = !s.translated
        break
      case "submit":
        await page.locator("select[name=anrede]").selectOption({ index: a.salutation })
        await page.locator("input[name=aktion]").click()
        break
    }
    return s.snapshot()
  },
  observe: (s) => s.snapshot(),
  close: async (s) => {
    await s.page.close()
  },
})

export default test<Act, { salutation: number | null }, { shop: typeof shop }>({
  id: "shop-in-chromium",
  description: "a shopper uses a translated React shop while translation is turned on and off",
  maxSteps: 12,
  hosts: { shop },
  state: () => ({ salutation: null }),
  choices(): Choice<Act>[] {
    return [
      generated("add", g.object({ op: "add" as const, product: g.int(0, 5) }), 3),
      generated("brand", g.object({ op: "brand" as const, brand: g.int(0, BRANDS.length - 1) }), 2),
      generated("sort", g.object({ op: "sort" as const, option: g.int(0, 3) }), 2),
      choice<Act>({ op: "more" }, 1),
      generated("menu", g.object({ op: "menu" as const, menu: g.int(0, 5) }), 1),
      choice<Act>({ op: "cart" }, 1),
      choice<Act>({ op: "remove" }, 1),
      generated("scroll", g.object({ op: "scroll" as const, screens: g.int(-2, 4) }), 1),
      choice<Act>({ op: "toggle" }, 2),
      generated("submit", g.object({ op: "submit" as const, salutation: g.int(0, 2) }), 1),
    ] as Choice<Act>[]
  },
  act(w, a) {
    if (a.op === "submit") w.state.salutation = a.salutation
    w.hosts.shop.send(a)
  },
  check(w) {
    const s = w.snapshots.shop as Snapshot
    expect(s.errors, "no-page-errors").toEqual([])
    expect(s.recoverable, "react-kept-the-page").toEqual([])
    // The counter in the button text is the cart's count, in either language.
    assert(new RegExp(`\\(${s.cartCount} `).test(s.cartText), "cart-counter", `cart has ${s.cartCount}, button says "${s.cartText}"`)
    // The grid matches the filter and the sort.
    if (s.brands.length) assert(s.products.every((p) => s.brands.includes(p.brand)), "filter", "a product outside the chosen brands")
    expect(s.resultCount.match(/^\d+/)?.[0], "result-count").toEqual(String(s.products.length))
    expect(SORTS.includes(s.sort), "sort-value-is-german").toEqual(true)
    const prices = s.products.map((p) => p.price)
    if (s.sort === "Preis aufsteigend") assert(prices.every((p, i) => i === 0 || prices[i - 1]! <= p), "sort", "not ascending")
    if (s.sort === "Preis absteigend") assert(prices.every((p, i) => i === 0 || prices[i - 1]! >= p), "sort", "not descending")
    if (w.state.salutation !== null) assert(s.submitted.includes(`anrede=${SALUTATIONS[w.state.salutation]}`) && s.submitted.includes("aktion=Jetzt+anmelden"), "form-values", s.submitted)
    // Once quiet, the page is in one language.
    if (s.translated) expect(s.germanLeft.filter((t) => /[äöüßÄÖÜ]|\b(und|der|die|das|im|mit)\b/.test(t)).slice(0, 3), "fully-translated").toEqual([])
    else expect(s.markedLeft, "fully-restored").toEqual(0)
  },
})
