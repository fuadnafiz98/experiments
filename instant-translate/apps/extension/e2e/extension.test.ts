/**
 * Loads the built extension (dist/) in Chromium, opens a German test page and checks that it is
 * translated, that text added later is translated, and that the original comes back.
 * Claude API calls are answered by a mock that streams translations line by line.
 *
 * Run `npm run build` first, then `npm run test:e2e`. Set SCREENSHOTS=dir to save screenshots.
 */
import { after, before, test } from "node:test"
import assert from "node:assert/strict"
import { createServer, type Server } from "node:http"
import { readFile } from "node:fs/promises"
import { createRequire } from "node:module"
import { resolve } from "node:path"
import type { BrowserContext, Page, Worker } from "playwright"
import { mockClaude, requests } from "./mock-claude"

const { chromium } = createRequire(import.meta.url)("playwright") as typeof import("playwright")

const root = resolve(import.meta.dirname, "..")
const screenshots = process.env.SCREENSHOTS

let server: Server
let pageUrl: string
let context: BrowserContext
let worker: Worker
let extensionId: string

before(async () => {
  const fixture = await readFile(resolve(import.meta.dirname, "fixture.html"))
  server = createServer((_req, res) => res.writeHead(200, { "content-type": "text/html; charset=utf-8" }).end(fixture))
  await new Promise<void>((done) => server.listen(0, "127.0.0.1", done))
  const address = server.address()
  pageUrl = `http://localhost:${typeof address === "object" && address ? address.port : 0}/`

  context = await chromium.launchPersistentContext("", {
    channel: "chromium",
    executablePath: process.env.CHROMIUM_PATH || undefined,
    viewport: { width: 1000, height: 760 },
    deviceScaleFactor: screenshots ? 2 : 1,
    args: [`--disable-extensions-except=${resolve(root, "dist")}`, `--load-extension=${resolve(root, "dist")}`],
  })
  await context.route("https://api.anthropic.com/**", mockClaude)
  worker = context.serviceWorkers()[0] ?? (await context.waitForEvent("serviceworker"))
  extensionId = new URL(worker.url()).host
  // Close the settings tab the extension opens on first install.
  for (const page of context.pages()) if (page.url().includes("options.html")) await page.close()
  await worker.evaluate(async () => {
    await chrome.storage.local.set({ apiKey: "sk-ant-test" })
    await chrome.storage.sync.set({ engine: "claude", alwaysTranslate: ["localhost"] })
  })
})

after(async () => {
  await context?.close()
  server?.close()
})

async function tabIdOf(page: Page): Promise<number> {
  return worker.evaluate(async (url) => (await chrome.tabs.query({ url }))[0]!.id!, page.url())
}

test("translates the page, new content and attributes, and restores the original", async () => {
  const page = await context.newPage()
  await page.goto(pageUrl)

  await page.getByRole("heading", { name: "Register your address" }).waitFor()
  await page.getByText("Registration is free.").waitFor()

  // Inline markup survives: the same link and bold elements, in translated word order.
  assert.equal(
    await page.locator("p").first().innerHTML(),
    `When you move into a flat, you must register at the <a href="#">Bürgeramt</a> (citizens' office) within <strong>two weeks</strong>.`,
  )
  assert.equal(await page.getByRole("searchbox").getAttribute("placeholder"), "Search services")
  assert.equal(await page.locator("#open-menu").getAttribute("title"), "More options")

  // The first request holds the top of the page.
  assert.ok(requests[0]?.some((line) => line.includes("Startseite")))
  assert.ok(!requests[0]?.some((line) => line.includes("Häufige Fragen")), "text far below the fold comes later")

  // A menu added after translation is translated as it appears.
  await page.locator("#open-menu").click()
  await page.getByText("Book an appointment").waitFor()
  await page.getByText("Download the form").waitFor()

  if (screenshots) {
    await page.screenshot({ path: resolve(screenshots, "page.png") })
    const popup = await context.newPage()
    await popup.setViewportSize({ width: 320, height: 330 })
    await popup.goto(`chrome-extension://${extensionId}/popup.html?tab=${await tabIdOf(page)}`)
    await popup.getByText("Translated into English").waitFor()
    await popup.screenshot({ path: resolve(screenshots, "popup.png") })
    await popup.close()
  }

  // The keyboard shortcut path: toggling restores the German original.
  const tabId = await tabIdOf(page)
  await worker.evaluate((id) => chrome.tabs.sendMessage(id, { type: "toggle" }, { frameId: 0 }), tabId)
  await page.getByRole("heading", { name: "Wohnsitz anmelden" }).waitFor()
  assert.equal(await page.getByRole("searchbox").getAttribute("placeholder"), "Dienstleistung suchen")
  assert.match(await page.locator("p").first().innerHTML(), /^Wenn Sie in eine Wohnung einziehen/)

  // Translating again is served from the cache without new API calls.
  const before = requests.length
  await worker.evaluate((id) => chrome.tabs.sendMessage(id, { type: "translate" }, { frameId: 0 }), tabId)
  await page.getByRole("heading", { name: "Register your address" }).waitFor()
  await page.getByText("Registration is free.").waitFor()
  assert.equal(requests.length, before)
  await page.close()
})

test("a burst of new content that differs only in numbers is translated once", async () => {
  const page = await context.newPage()
  await page.goto(pageUrl)
  await page.getByText("Registration is free.").waitFor()
  const before = requests.length
  await page.locator("#load-more").click()
  await page.getByText("Entry number 120").waitFor()
  await page.getByText("Entry number 1", { exact: true }).waitFor()
  await page.getByText("Entry number 57", { exact: true }).waitFor()
  const burst = requests.slice(before).flat()
  const entries = burst.filter((line) => line.includes("Eintrag Nummer"))
  assert.equal(entries.length, 1, `one request line for all 120 entries (${entries.length})`)
  await page.close()
})

test("the default engine is Chrome's on-device translator, with a clear message where it's missing", async (t) => {
  await worker.evaluate(async () => {
    await chrome.storage.local.set({ apiKey: "" })
    await chrome.storage.sync.set({ engine: "chrome", alwaysTranslate: [] })
  })
  const page = await context.newPage()
  t.after(() =>
    worker.evaluate(async () => {
      await chrome.storage.local.set({ apiKey: "sk-ant-test" })
      await chrome.storage.sync.set({ engine: "claude", alwaysTranslate: ["localhost"] })
    }),
  )
  await page.goto(pageUrl)
  const hasTranslator = await page.evaluate(() => "Translator" in self)
  const before = requests.length
  const state = await worker.evaluate(
    (id) => chrome.tabs.sendMessage(id, { type: "translate" }, { frameId: 0 }),
    await tabIdOf(page),
  )
  if (hasTranslator) {
    // Translates, or waits for the click on the page that lets Chrome set up its translator.
    assert.notEqual(state.status, "error")
  } else {
    assert.equal(state.status, "error")
    assert.match(state.message, /Chrome's built-in translator can't translate German into English/)
  }
  assert.equal(requests.length, before, "no Claude requests without a key")
  await page.close()
})

test("settings page renders", async () => {
  const page = await context.newPage()
  await page.setViewportSize({ width: 760, height: 1300 })
  await page.goto(`chrome-extension://${extensionId}/options.html`)
  await page.getByText("Claude API key").waitFor()
  await page.getByText("Claude Opus 5.5", { exact: true }).waitFor()
  if (screenshots) await page.screenshot({ path: resolve(screenshots, "settings.png"), fullPage: true })
  await page.close()
})

test("Chrome's Google Translate is kept away while translating, and wins if it translates anyway", async () => {
  const page = await context.newPage()
  await page.goto(pageUrl)
  await page.getByText("Registration is free.").waitFor()
  // The page root tells Chrome's translator to stay away, without stopping this extension.
  assert.equal(await page.evaluate(() => document.documentElement.getAttribute("translate")), "no")
  assert.equal(await page.evaluate(() => document.querySelectorAll('meta[name="google"][content="notranslate"]').length), 1)
  // Chrome's translator marks the root once it has translated anyway: this extension steps back.
  await page.evaluate(() => document.documentElement.classList.add("translated-ltr"))
  await page.waitForFunction(() => !document.documentElement.hasAttribute("translate"))
  assert.equal(await page.evaluate(() => document.querySelectorAll('meta[name="google"]').length), 0)
  const state = await worker.evaluate((id) => chrome.tabs.sendMessage(id, { type: "getState" }, { frameId: 0 }), await tabIdOf(page))
  assert.equal(state.status, "error")
  assert.match(state.message, /Google Translate/)
  // Translating again while the page is in Google's hands is refused with the same advice.
  const again = await worker.evaluate((id) => chrome.tabs.sendMessage(id, { type: "translate" }, { frameId: 0 }), await tabIdOf(page))
  assert.match(again.message, /Google Translate/)
  await page.close()
})

test("Chrome's translation is kept off sites translated automatically from the start, and only those", async (t) => {
  // The page as it is once loaded, which is when Chrome's translator looks at it. The early script
  // waits for the settings first, so this is checked after that, not at DOMContentLoaded.
  const atLoad = () =>
    new Promise<{ translate: string | null; meta: number }>((done) =>
      window.addEventListener("load", () =>
        done({ translate: document.documentElement.getAttribute("translate"), meta: document.querySelectorAll('meta[name="google"]').length }),
      ),
    )
  const visit = async () => {
    const page = await context.newPage()
    await page.addInitScript(`window.__atLoad = (${atLoad.toString()})()`)
    await page.goto(pageUrl)
    const seen = await page.evaluate(() => (window as unknown as { __atLoad: Promise<unknown> }).__atLoad)
    await page.close()
    return seen
  }
  t.after(() => worker.evaluate(() => chrome.storage.sync.set({ keepChromeTranslateOff: true, alwaysTranslate: ["localhost"] })))
  assert.deepEqual(await visit(), { translate: "no", meta: 1 })
  await worker.evaluate(() => chrome.storage.sync.set({ keepChromeTranslateOff: false }))
  assert.deepEqual(await visit(), { translate: null, meta: 0 })
  await worker.evaluate(() => chrome.storage.sync.set({ keepChromeTranslateOff: true, alwaysTranslate: [] }))
  assert.deepEqual(await visit(), { translate: null, meta: 0 })
})
