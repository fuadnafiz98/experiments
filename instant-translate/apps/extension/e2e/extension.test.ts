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
import type { BrowserContext, Page, Route, Worker } from "playwright"

const { chromium } = createRequire(import.meta.url)("playwright") as typeof import("playwright")

const root = resolve(import.meta.dirname, "..")
const screenshots = process.env.SCREENSHOTS

const DICTIONARY: Record<string, string> = {
  "Startseite": "Home",
  "Alle Dienstleistungen anzeigen": "Show all services",
  "Dienstleistungen": "Services",
  "Kontakt": "Contact",
  "Wohnsitz anmelden": "Register your address",
  "Wenn Sie in eine Wohnung einziehen, müssen Sie sich innerhalb von <g1>zwei Wochen</g1> beim <g2>Bürgeramt</g2> anmelden.":
    "When you move into a flat, you must register at the <g2>Bürgeramt</g2> (citizens' office) within <g1>two weeks</g1>.",
  "Bringen Sie Ihren Ausweis und die Wohnungsgeberbestätigung mit.":
    "Bring your ID and the landlord's confirmation (Wohnungsgeberbestätigung).",
  "Dienstleistung suchen": "Search services",
  "Weitere Optionen": "More options",
  "Mehr anzeigen": "Show more",
  "Termin vereinbaren": "Book an appointment",
  "Formular herunterladen": "Download the form",
  "Häufige Fragen": "Frequently asked questions",
  "Die Anmeldung ist kostenlos.": "Registration is free.",
}

const requests: string[][] = []

/** Answers a Messages API request with a server-sent event stream, one translated line at a time. */
async function mockClaude(route: Route): Promise<void> {
  // The extension warms the connection with a HEAD request.
  if (route.request().method() !== "POST") return route.fulfill({ status: 200 })
  const body = JSON.parse(route.request().postData() ?? "{}") as { messages: { content: string }[] }
  const prompt = body.messages[0]?.content ?? ""
  const lines = prompt.split("\n").filter((line) => line.startsWith("⟦"))
  requests.push(lines)
  const output = lines
    .map((line) => {
      const [, index, text] = /^⟦(\d+)(?:\|[^⟧]*)?⟧ (.*)$/.exec(line) ?? []
      return `⟦${index}⟧ ${DICTIONARY[text ?? ""] ?? `[EN] ${text}`}`
    })
    .join("\n")

  const events: [string, unknown][] = [
    ["message_start", { type: "message_start", message: { id: "msg_test", type: "message", role: "assistant", model: "claude-opus-5-5", content: [], stop_reason: null, stop_sequence: null, usage: { input_tokens: 10, output_tokens: 0 } } }],
    ["content_block_start", { type: "content_block_start", index: 0, content_block: { type: "text", text: "" } }],
    // Split mid-line so the client has to join partial lines.
    ...output.match(/[\s\S]{1,17}/g)!.map((chunk): [string, unknown] => ["content_block_delta", { type: "content_block_delta", index: 0, delta: { type: "text_delta", text: chunk } }]),
    ["content_block_stop", { type: "content_block_stop", index: 0 }],
    ["message_delta", { type: "message_delta", delta: { stop_reason: "end_turn", stop_sequence: null }, usage: { output_tokens: 50 } }],
    ["message_stop", { type: "message_stop" }],
  ]
  await route.fulfill({
    status: 200,
    headers: { "content-type": "text/event-stream", "access-control-allow-origin": "*" },
    body: events.map(([event, data]) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`).join(""),
  })
}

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
    await chrome.storage.sync.set({ alwaysTranslate: ["localhost"] })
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

test("a burst of new content goes through the ordered lane in bounded batches", async () => {
  const page = await context.newPage()
  await page.goto(pageUrl)
  await page.getByText("Registration is free.").waitFor()
  const before = requests.length
  await page.locator("#load-more").click()
  await page.getByText("[EN] Eintrag Nummer 120").waitFor()
  await page.getByText("[EN] Eintrag Nummer 1", { exact: true }).waitFor()
  const burst = requests.slice(before)
  assert.ok(burst.length >= 3, `spread over several requests (${burst.length})`)
  assert.ok(burst.every((lines) => lines.length <= 50), "no batch is larger than the normal limit")
  assert.ok(burst[0]!.some((line) => line.includes("Eintrag Nummer 1")), "the nearest items go first")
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
