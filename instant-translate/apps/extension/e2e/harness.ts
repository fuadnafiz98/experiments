/**
 * Launches Chromium with a built copy of the extension and stand-ins for both translators, timed
 * like the real ones, so speed can be measured on dense pages:
 * - Claude: a local HTTPS server streams each translated line like the Messages API, after a
 *   first-token delay and at a fixed output speed per request.
 * - Chrome's on-device translator: a stand-in `Translator` that runs one call at a time, with a
 *   fixed cost per call plus a cost per character.
 * Translated text is marked "[EN] " (Claude) or "[CH] " (Chrome) so the page can be measured.
 */
import { createSecureServer, type Http2SecureServer } from "node:http2"
import { execFileSync } from "node:child_process"
import { cp, mkdtemp, readFile, writeFile } from "node:fs/promises"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { createRequire } from "node:module"
import type { BrowserContext, Worker } from "playwright"

const { chromium } = createRequire(import.meta.url)("playwright") as typeof import("playwright")

export interface Timing {
  /** Claude: time to the first output token, in ms (each request gets ±20%). */
  firstToken: number
  /** Claude: output characters per second, per request. */
  charsPerSecond: number
  /** Chrome translator: cost of one call, and per character, in ms. */
  callMs: number
  charMs: number
}

export const REALISTIC: Timing = { firstToken: 900, charsPerSecond: 320, callMs: 15, charMs: 0.15 }

export interface ClaudeStub {
  server: Http2SecureServer
  origin: string
  requests: string[][]
  timing: Timing
}

/** Marks every piece of text between placeholders, so each text node it lands in can be seen. */
const translateLine = (marker: string, text: string) =>
  text.split(/(<\/?g\d+>|<x\d+\s*\/?>)/).map((part) => (/^</.test(part) || !/\p{L}/u.test(part) ? part : part.replace(/^(\s*)/, `$1${marker}`))).join("")

export async function startClaudeStub(timing: Timing): Promise<ClaudeStub> {
  const dir = await mkdtemp(join(tmpdir(), "stub-"))
  execFileSync("openssl", ["req", "-x509", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN=localhost", "-days", "2",
    "-keyout", join(dir, "key.pem"), "-out", join(dir, "cert.pem")], { stdio: "ignore" })
  const requests: string[][] = []
  const stub: ClaudeStub = { server: null!, origin: "", requests, timing }
  // HTTP/2 like the real API, so Chrome isn't held to six connections per host.
  stub.server = createSecureServer({ allowHTTP1: true, key: await readFile(join(dir, "key.pem")), cert: await readFile(join(dir, "cert.pem")) }, async (req, res) => {
    if (req.method !== "POST") return void res.writeHead(200, { "access-control-allow-origin": "*" }).end()
    const body = JSON.parse(await readBody(req)) as { messages: { content: string }[] }
    const lines = (body.messages[0]?.content ?? "").split("\n").filter((line) => line.startsWith("⟦"))
    requests.push(lines)
    const output = lines.map((line) => {
      const [, index, text] = /^⟦(\d+)(?:\|[^⟧]*)?⟧ (.*)$/.exec(line) ?? []
      return `⟦${index}⟧ ${translateLine("[EN] ", text ?? "")}`
    }).join("\n")
    res.writeHead(200, { "content-type": "text/event-stream", "access-control-allow-origin": "*" })
    const event = (name: string, data: unknown) => res.write(`event: ${name}\ndata: ${JSON.stringify(data)}\n\n`)
    event("message_start", { type: "message_start", message: { id: "msg_stub", type: "message", role: "assistant", model: "claude-opus-5-5", content: [], stop_reason: null, stop_sequence: null, usage: { input_tokens: 10, output_tokens: 0 } } })
    await sleep(stub.timing.firstToken * (0.8 + Math.random() * 0.4))
    event("content_block_start", { type: "content_block_start", index: 0, content_block: { type: "text", text: "" } })
    const chunk = 24
    for (let i = 0; i < output.length; i += chunk) {
      if (res.stream?.destroyed ?? res.destroyed) return
      event("content_block_delta", { type: "content_block_delta", index: 0, delta: { type: "text_delta", text: output.slice(i, i + chunk) } })
      await sleep((chunk / stub.timing.charsPerSecond) * 1000)
    }
    event("content_block_stop", { type: "content_block_stop", index: 0 })
    event("message_delta", { type: "message_delta", delta: { stop_reason: "end_turn", stop_sequence: null }, usage: { output_tokens: Math.ceil(output.length / 4) } })
    event("message_stop", { type: "message_stop" })
    res.end()
  })
  await new Promise<void>((done) => stub.server.listen(0, "127.0.0.1", done))
  const address = stub.server.address()
  stub.origin = `https://localhost:${typeof address === "object" && address ? address.port : 0}`
  return stub
}

/** Source of a stand-in for Chrome's Translator API, put in front of the content script. */
export function translatorStandIn(timing: Timing): string {
  return `(() => {
  let queue = Promise.resolve()
  const sleep = (ms) => new Promise((done) => setTimeout(done, ms))
  globalThis.__translatorCalls = 0
  class StandIn {
    async translate(text) {
      globalThis.__translatorCalls++
      const cost = ${timing.callMs} + text.length * ${timing.charMs}
      const run = queue.then(() => sleep(cost))
      globalThis.__busy = (globalThis.__busy ?? 0) + cost
      globalThis.__chars = (globalThis.__chars ?? 0) + text.length
      document.documentElement.setAttribute("data-translator-busy", Math.round(globalThis.__busy) + "ms, " + globalThis.__translatorCalls + " calls, " + globalThis.__chars + " chars")
      queue = run
      await run
      // Like Chrome's translator, line numbers such as "[1] " stay in front of the translated words.
      return text.split("\\n").map((line) => line.split(/(<\\/?g\\d+>|<x\\d+\\s*\\/?>)/).map((part) => (/^</.test(part) || !/\\p{L}/u.test(part) ? part : part.replace(/^(\\s*(?:\\[\\d+\\]\\s*)?)/, "$1[CH] "))).join("")).join("\\n")
    }
    destroy() {}
  }
  globalThis.Translator = { availability: async () => "available", create: async () => new StandIn() }
})();\n`
}

export interface Launched {
  context: BrowserContext
  worker: Worker
  extensionId: string
}

/** Copies `dist` (adding the translator stand-in) and launches Chromium with it. */
export async function launch(dist: string, stub: ClaudeStub, viewport = { width: 1280, height: 800 }): Promise<Launched> {
  const copy = await mkdtemp(join(tmpdir(), "ext-"))
  await cp(dist, copy, { recursive: true })
  const content = join(copy, "content.js")
  await writeFile(content, translatorStandIn(stub.timing) + (await readFile(content, "utf8")))
  const context = await chromium.launchPersistentContext("", {
    channel: "chromium",
    // CHROMIUM_PATH runs the tests on a Chromium already on this computer instead of Playwright's own.
    executablePath: process.env.CHROMIUM_PATH || undefined,
    viewport,
    ignoreHTTPSErrors: true,
    args: [`--disable-extensions-except=${copy}`, `--load-extension=${copy}`, "--ignore-certificate-errors"],
  })
  await context.route("https://api.anthropic.com/**", (route) => {
    const url = new URL(route.request().url())
    return route.continue({ url: stub.origin + url.pathname + url.search })
  })
  const worker = context.serviceWorkers()[0] ?? (await context.waitForEvent("serviceworker"))
  for (const page of context.pages()) if (page.url().includes("options.html")) await page.close()
  return { context, worker, extensionId: new URL(worker.url()).host }
}

export async function configure(worker: Worker, settings: Record<string, unknown>, apiKey = "sk-ant-test"): Promise<void> {
  await worker.evaluate(async ([settings, apiKey]) => {
    await chrome.storage.local.set({ apiKey })
    await chrome.storage.sync.set(settings)
  }, [settings, apiKey] as const)
}

/** Records, in the page's own world, when each text node first shows a translation, and long tasks. */
export const RECORDER = `(() => {
  const first = new WeakMap()
  const final = new WeakMap()
  const all = []
  const opening = new WeakSet()
  window.__recorder = { first, final, all, finals: 0, longTasks: [], opening }
  // The first screen: text on screen when the page first renders, before anything is translated.
  const markOpening = () => {
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT)
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      if (!/\\p{L}/u.test(node.data)) continue
      const range = document.createRange()
      range.selectNodeContents(node)
      const r = range.getBoundingClientRect()
      if ((r.width || r.height) && r.bottom > 0 && r.top < innerHeight && r.right > 0 && r.left < innerWidth) opening.add(node)
    }
  }
  document.addEventListener("DOMContentLoaded", () => requestAnimationFrame(markOpening))
  new PerformanceObserver((list) => {
    for (const entry of list.getEntries()) window.__recorder.longTasks.push([entry.startTime, entry.duration])
  }).observe({ type: "longtask", buffered: true })
  new MutationObserver((records) => {
    const now = performance.now()
    for (const record of records) {
      const node = record.target
      if (record.type !== "characterData" || !/\\[(EN|CH)\\] /.test(node.data)) continue
      if (!first.has(node)) { first.set(node, now); all.push(node) }
      if (node.data.includes("[EN] ") && !final.has(node)) { final.set(node, now); window.__recorder.finals++ }
    }
  }).observe(document, { subtree: true, characterData: true })
})()`

export interface Measurement {
  /** When the page itself first painted text, translated or not. */
  pagePaint: number
  firstOnScreen: number
  screenDone: number
  screenMissing: number
  screenFinal: number
  allDone: number
  coverage: number
  units: number
  blocking: number
  longest: number
}

/** Reads what the recorder saw: times in ms since navigation start. */
export function measure(): Measurement {
  const recorder = (window as unknown as { __recorder: { first: WeakMap<Text, number>; final: WeakMap<Text, number>; longTasks: [number, number][] } }).__recorder
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT)
  let firstOnScreen = Infinity, screenDone = 0, screenFinal = 0, screenMissing = 0, allDone = 0, translated = 0, total = 0
  for (let node = walker.nextNode() as Text | null; node; node = walker.nextNode() as Text | null) {
    if (!/\p{L}/u.test(node.data) || node.parentElement?.closest("script,style")) continue
    const range = document.createRange()
    range.selectNodeContents(node)
    const rect = range.getBoundingClientRect()
    if (rect.width === 0 && rect.height === 0) continue
    total++
    const at = recorder.first.get(node)
    const onScreen = (recorder as any).opening.has(node)
    if (at === undefined) {
      if (onScreen) screenMissing++
      continue
    }
    translated++
    allDone = Math.max(allDone, at)
    if (onScreen) {
      firstOnScreen = Math.min(firstOnScreen, at)
      screenDone = Math.max(screenDone, at)
      const final = recorder.final.get(node) ?? at
      if (final > screenFinal) (window as any).__slowest = `${Math.round(final)}ms ${node.parentElement?.tagName} ${node.data.slice(0, 60)}`
      screenFinal = Math.max(screenFinal, final)
    }
  }
  const blocking = recorder.longTasks.reduce((sum, [, d]) => sum + Math.max(0, d - 50), 0)
  const longest = recorder.longTasks.reduce((max, [, d]) => Math.max(max, d), 0)
  const pagePaint = performance.getEntriesByName("first-contentful-paint")[0]?.startTime ?? NaN
  return { pagePaint, firstOnScreen, screenDone, screenMissing, screenFinal, allDone, coverage: total ? translated / total : 0, units: total, blocking, longest }
}

async function readBody(req: AsyncIterable<Buffer | string>): Promise<string> {
  let data = ""
  for await (const chunk of req) data += chunk
  return data
}

export const sleep = (ms: number) => new Promise((done) => setTimeout(done, ms))
