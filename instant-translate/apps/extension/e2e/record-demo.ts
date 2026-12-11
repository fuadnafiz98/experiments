/**
 * Records a demo video of the built extension on the German test page, with Claude's answers
 * simulated (fixed translations, 0.3–0.9 s delay per request).
 *
 *   npm run build && node --import tsx e2e/record-demo.ts <output.mp4>
 */
import { mkdtemp, readFile, rm } from "node:fs/promises"
import { createServer } from "node:http"
import { createRequire } from "node:module"
import { tmpdir } from "node:os"
import { join, resolve } from "node:path"
import { execFileSync } from "node:child_process"
import type { Page } from "playwright"
import { latency, mockClaude } from "./mock-claude"

const { chromium } = createRequire(import.meta.url)("playwright") as typeof import("playwright")
const root = resolve(import.meta.dirname, "..")
const output = resolve(process.argv[2] ?? "demo.mp4")
const size = { width: 1280, height: 800 }
latency.min = 300
latency.max = 900

const fixture = await readFile(resolve(import.meta.dirname, "fixture.html"))
const server = createServer((_req, res) => res.writeHead(200, { "content-type": "text/html; charset=utf-8" }).end(fixture))
await new Promise<void>((done) => server.listen(0, "127.0.0.1", done))
const address = server.address()
const pageUrl = `http://localhost:${typeof address === "object" && address ? address.port : 0}/`

const videos = await mkdtemp(join(tmpdir(), "demo-"))
const context = await chromium.launchPersistentContext("", {
  channel: "chromium",
  viewport: size,
  recordVideo: { dir: videos, size },
  args: [`--disable-extensions-except=${resolve(root, "dist")}`, `--load-extension=${resolve(root, "dist")}`],
})
await context.route("https://api.anthropic.com/**", mockClaude)
const worker = context.serviceWorkers()[0] ?? (await context.waitForEvent("serviceworker"))
const extensionId = new URL(worker.url()).host
await worker.evaluate(async () => {
  await chrome.storage.local.set({ apiKey: "sk-ant-demo" })
  await chrome.storage.sync.set({ engine: "claude", alwaysTranslate: [] })
})
for (const open of context.pages()) await open.close()

const pause = (ms: number) => new Promise((done) => setTimeout(done, ms))

/** Shows a caption at the bottom of the page; translate="no" keeps the extension away from it. */
async function caption(page: Page, text: string) {
  await page.evaluate((value) => {
    let el = document.getElementById("demo-caption")
    if (!el) {
      el = document.createElement("div")
      el.id = "demo-caption"
      el.setAttribute("translate", "no")
      el.style.cssText =
        "position:fixed;left:50%;bottom:28px;transform:translateX(-50%);background:#1a1a1a;color:#fafafa;" +
        "font:600 18px/1.4 system-ui,sans-serif;padding:10px 18px;border-radius:12px;z-index:2147483647;" +
        "box-shadow:0 8px 24px rgba(0,0,0,.2);max-width:90%;text-align:center"
      document.body.append(el)
    }
    el.textContent = value
  }, text)
}

async function smoothScroll(page: Page, distance: number, steps = 30) {
  for (let i = 0; i < steps; i++) {
    await page.mouse.wheel(0, distance / steps)
    await pause(25)
  }
}

const page = await context.newPage()
const pageStart = Date.now()
const tabId = await (async () => {
  await page.goto(pageUrl)
  return worker.evaluate(async (url) => (await chrome.tabs.query({ url }))[0]!.id!, page.url())
})()
const toggle = () => worker.evaluate((id) => chrome.tabs.sendMessage(id, { type: "toggle" }, { frameId: 0 }), tabId)

await caption(page, "Demo with simulated Claude answers · a German page")
await pause(2500)
await caption(page, "Alt+T · the text on screen is translated first")
await pause(900)
await toggle()
await page.getByText("Registration is free.").waitFor({ state: "attached" })
await pause(2200)

await caption(page, "The rest of the page is ready before you scroll to it")
await smoothScroll(page, 1900)
await pause(1800)
await smoothScroll(page, -1900)
await pause(600)

await caption(page, "Menus and popups are translated as they open")
await page.locator("#open-menu").hover()
await pause(500)
await page.locator("#open-menu").click()
await page.getByText("Book an appointment").waitFor()
await pause(2200)

await caption(page, "Content added later (infinite scroll) is translated too")
await smoothScroll(page, 1900)
await page.locator("#load-more").click()
await pause(600)
await smoothScroll(page, 900)
await page.getByText("Entry number 30", { exact: true }).waitFor()
await pause(2000)
await smoothScroll(page, -2800)
await pause(400)

// The toolbar popup, shown while the page is translated. Its stretch is cut from the page clip below.
const popupFrom = (Date.now() - pageStart) / 1000
const popup = await context.newPage()
await popup.goto(`chrome-extension://${extensionId}/popup.html?tab=${tabId}`)
await popup.getByText("Translated into English with Claude").waitFor()
// Drawn at twice the size so it stays sharp in the 1280×800 video.
await popup.evaluate(() => (document.documentElement.style.zoom = "2"))
await pause(3000)
await popup.close()
const popupTo = (Date.now() - pageStart) / 1000
const popupVideo = await popup.video()!.path()
await page.bringToFront()

await caption(page, "Alt+T again · back to the original")
await pause(900)
await toggle()
await pause(2500)
const pageVideo = await page.video()!.path()
await page.close()

await context.close()
server.close()

// Page until the popup opened, the popup centred on a light background, then the rest of the page.
execFileSync("ffmpeg", [
  "-y", "-loglevel", "error",
  "-i", pageVideo,
  "-i", popupVideo,
  "-filter_complex",
  `[0:v]split[a][b];[a]trim=0:${popupFrom},setpts=PTS-STARTPTS[before];` +
    `[b]trim=start=${popupTo},setpts=PTS-STARTPTS[after];` +
    `[1:v]trim=start=0.4,setpts=PTS-STARTPTS,crop=640:700:0:0,pad=${size.width}:${size.height}:(ow-iw)/2:(oh-ih)/2:color=0xf3f3f3[p];` +
    `[before][p][after]concat=n=3:v=1[out]`,
  "-map", "[out]", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-movflags", "+faststart", output,
])
await rm(videos, { recursive: true, force: true })
console.log(output)
