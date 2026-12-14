/**
 * Measures translation speed on dense pages, for one or more builds of the extension:
 *   node --import tsx e2e/bench.ts dist [other-dist ...]
 * Translators are stand-ins timed like the real ones (see harness.ts), so numbers compare builds;
 * they are not the speed of the real services.
 */
import { resolve } from "node:path"
import type { BrowserContext } from "playwright"
import { configure, launch, measure, RECORDER, REALISTIC, sleep, startClaudeStub, type Measurement } from "./harness"
import { startPages } from "./pages/server"

const dists = process.argv.slice(2).map((d) => resolve(d))
if (!dists.length) dists.push(resolve(import.meta.dirname, "../dist"))
const only = process.env.ONLY?.split(";")

const pages = await startPages()
const stub = await startClaudeStub(REALISTIC)

interface Row extends Measurement {
  build: string
  scenario: string
  requests: number
  errors: number
}
const rows: Row[] = []

async function run(context: BrowserContext, build: string, scenario: string, url: string, reuse?: boolean) {
  if (only && !only.some((o) => scenario.includes(o))) return
  const page = await context.newPage()
  const errors: string[] = []
  page.on("pageerror", (error) => errors.push(error.message))
  const before = stub.requests.length
  await page.goto(url)
  let last = -1
  let stable = 0
  const started = Date.now()
  while (Date.now() - started < 180_000) {
    await sleep(500)
    const count = await page.evaluate(() => ((window as any).__recorder.all.length + (window as any).__recorder.finals) as number)
    stable = count === last ? stable + 1 : 0
    last = count
    if (stable >= (reuse ? 6 : 10)) break
  }
  const result = await page.evaluate(measure)
  if (process.env.DEBUG) {
    console.error("translator busy ms:", await page.evaluate(() => document.documentElement.getAttribute("data-translator-busy")))
    const slowest = await page.evaluate(() => (window as any).__slowest as string)
    console.error("slowest on screen:", slowest)
    const needle = "⟧ " + (slowest?.split("[EN] ")[1] ?? "~")
    stub.requests.slice(before).forEach((lines, i) => {
      if (i < 30 || lines.some((l) => l.endsWith(needle))) console.error(i, lines.length, lines.join("").length, lines.some((l) => l.endsWith(needle)) ? "<== " : "", lines[0]?.slice(0, 50))
    })
  }
  const recoverable = await page.evaluate(() => ((window as any).recoverableErrors ?? []).length as number)
  rows.push({ build, scenario, ...result, requests: stub.requests.length - before, errors: errors.length + recoverable })
  console.error(build, scenario, JSON.stringify(rows.at(-1)))
  await page.close()
}

for (const dist of dists) {
  const build = dist.split("/").slice(-2).join("/")
  const { context, worker } = await launch(dist, stub)
  await context.addInitScript(RECORDER)
  const base = { alwaysTranslate: ["localhost"], targetLanguage: "en", quickModel: false, fastMode: false }

  await configure(worker, { ...base, engine: "chrome" }, "")
  await run(context, build, "article · Chrome", `${pages.origin}/article`)
  await run(context, build, "article · Chrome, repeat visit", `${pages.origin}/article`, true)
  await run(context, build, "shop · Chrome", `${pages.origin}/shop`)

  await configure(worker, { ...base, engine: "claude" })
  await run(context, build, "article · Claude, first visit", `${pages.origin}/article`)
  await run(context, build, "article · Claude, repeat visit", `${pages.origin}/article`, true)
  await run(context, build, "shop · Claude, first visit", `${pages.origin}/shop`)
  await context.close()
}

const ms = (n: number) => (Number.isFinite(n) && n > 0 ? `${(n / 1000).toFixed(2)}s` : "–")
console.log("\n| Build | Scenario | Page first paint | First text on screen | Screen done | Screen final | All done | Covered | Main thread blocked | Requests | Page errors |")
console.log("|---|---|---|---|---|---|---|---|---|---|---|")
for (const r of rows) {
  console.log(`| ${r.build} | ${r.scenario} | ${ms(r.pagePaint)} | ${ms(r.firstOnScreen)} | ${ms(r.screenDone)}${r.screenMissing ? ` (${r.screenMissing} missed)` : ""} | ${ms(r.screenFinal)} | ${ms(r.allDone)} | ${(r.coverage * 100).toFixed(0)}% of ${r.units} | ${Math.round(r.blocking)}ms (longest ${Math.round(r.longest)}ms) | ${r.requests} | ${r.errors} |`)
}
pages.server.close()
stub.server.close()
process.exit(0)
