import type { OffscreenRequest, OffscreenResponse, Segment } from "../shared/messages"
import { sentences } from "./sentences"

/**
 * Chrome's built-in translator runs on this computer: no key, no cost, no network round trip.
 * It translates each segment on its own, without the page context Claude gets.
 */

const TAG = /(<\/?g\d+>|<x\d+\s*\/?>)/

export function chromeTranslatorSupported(): boolean {
  return typeof Translator !== "undefined"
}

/** "available" when the language model is on this computer; "downloadable" needs a click to download first. */
export async function chromeTranslatorAvailability(source: string, target: string): Promise<AIAvailability> {
  if (typeof Translator === "undefined" || !source || source === target) return "unavailable"
  try {
    return await Translator.availability({ sourceLanguage: source, targetLanguage: target })
  } catch {
    return "unavailable"
  }
}

const translators = new Map<string, Promise<ChromeTranslator>>()

/** Starts loading the language model ahead of the first text. */
export function prepareChromeTranslator(source: string, target: string): void {
  translatorFor(source, target).catch(() => undefined)
}

async function askExtension(request: OffscreenRequest): Promise<OffscreenResponse> {
  try {
    return ((await chrome.runtime.sendMessage({ type: "extensionTranslator", request })) as OffscreenResponse | undefined) ?? { availability: "unavailable" }
  } catch (error) {
    return { error: error instanceof Error ? error.message : String(error), name: "Error" }
  }
}

/**
 * Whether the translator in the extension's hidden page can translate this pair. It serves every
 * site, so once it is set up no site needs a click of its own.
 */
export async function extensionTranslatorAvailability(source: string, target: string): Promise<AIAvailability> {
  if (!source || source === target) return "unavailable"
  const response = await askExtension({ type: "availability", source, target })
  return "availability" in response ? response.availability : "unavailable"
}

/** Sends this page's text for the pair to the extension's hidden page instead of creating a translator here. */
export function useExtensionTranslator(source: string, target: string): void {
  const remote: ChromeTranslator = {
    async translate(text) {
      const response = await askExtension({ type: "translate", source, target, text })
      if ("text" in response) return response.text
      if ("error" in response) throw new DOMException(response.error, response.name)
      throw new Error("Chrome's translator isn't available")
    },
    destroy() {},
  }
  translators.set(`${source}>${target}`, Promise.resolve(remote))
}

function translatorFor(source: string, target: string): Promise<ChromeTranslator> {
  const key = `${source}>${target}`
  let translator = translators.get(key)
  if (!translator) {
    translator = Translator!.create({ sourceLanguage: source, targetLanguage: target })
    translator.catch(() => translators.delete(key))
    translators.set(key, translator)
  }
  return translator
}

/**
 * Makes Chrome's translator usable on this site. Chrome answers "downloadable" for every site that
 * hasn't used it yet, even when the language pack is installed, and only creates a translator
 * during a click or key press on that site. Call this from such an event: a click in the toolbar
 * popup doesn't count for the page.
 */
export function unlockChromeTranslator(source: string, target: string, onProgress: (percent: number) => void): Promise<ChromeTranslator> {
  const key = `${source}>${target}`
  const translator = Translator!.create({
    sourceLanguage: source,
    targetLanguage: target,
    monitor: (monitor) => monitor.addEventListener("downloadprogress", (event) => onProgress(Math.round(event.loaded * 100))),
  })
  translator.catch(() => translators.delete(key))
  translators.set(key, translator)
  return translator
}

/**
 * Every text waiting for Chrome's translator goes into one pool. Each call takes the most urgent
 * texts, text on screen (priority 0) before the rest of the page (priority 1), from whichever
 * batch they came, and sends them together, one per line, so the translator's per-call cost is paid
 * once for many texts. Two calls run at once to hide the hand-over cost.
 *
 * Plain paragraphs go in sentence by sentence, and a sentence already translated or on its way is
 * not translated again: pages repeat sentences, and this translator has no page context to lose.
 */
const CONCURRENCY = 2
/** How much one call takes: smaller for text on screen, so the first lines come back sooner. */
const FIRST_CHUNK = { lines: 3, chars: 200 }
let warm = false
const CHUNK = [
  { lines: 24, chars: 900 },
  // Calls for text off screen stay short too, so text on screen never waits long for a free slot.
  { lines: 24, chars: 1200 },
]
/** Sentences translated on this page, by language pair. */
const DONE_LIMIT = 5000
const done = new Map<string, string>()

interface Waiter {
  signal: AbortSignal
  finish: (text: string | undefined, error?: unknown) => void
}

interface Pending {
  key: string
  text: string
  translator: Promise<ChromeTranslator>
  priority: number
  seq: number
  waiters: Waiter[]
  /** Goes in a call of its own: it has a line break or a "[n]", or a shared call lost it. */
  alone: boolean
}

/** A call that takes longer than this is given up, so one stuck call can't hold up the page. */
const CALL_TIMEOUT_MS = 30_000
const NUMBER = /\[\d+\]/

const pool: Pending[] = []
/** Texts in the pool or being translated, so the same text joins instead of going twice. */
const open = new Map<string, Pending>()
let running = 0
let seq = 0
let sorted = true

const abandoned = (item: Pending) => item.waiters.every((waiter) => waiter.signal.aborted)

function settle(item: Pending, text: string | undefined, error?: unknown): void {
  open.delete(item.key)
  if (text !== undefined) {
    done.set(item.key, text)
    if (done.size > DONE_LIMIT) done.delete(done.keys().next().value!)
  }
  for (const waiter of item.waiters) waiter.finish(text, error)
}

function request(pair: string, translator: Promise<ChromeTranslator>, text: string, priority: number, signal: AbortSignal): Promise<string | undefined> {
  const key = `${pair}\u0000${text}`
  const known = done.get(key)
  if (known !== undefined) return Promise.resolve(known)
  return new Promise((resolve, reject) => {
    const waiter: Waiter = { signal, finish: (result, error) => (error !== undefined ? reject(error) : resolve(signal.aborted ? undefined : result)) }
    const joined = open.get(key)
    if (joined) {
      joined.waiters.push(waiter)
      if (priority < joined.priority) {
        joined.priority = priority
        sorted = false
      }
      return
    }
    const item: Pending = { key, text, translator, priority, seq: seq++, waiters: [waiter], alone: text.includes("\n") || NUMBER.test(text) }
    open.set(key, item)
    pool.push(item)
    sorted = false
  })
}

function pump(): void {
  while (running < CONCURRENCY && pool.length) {
    if (!sorted) {
      pool.sort((a, b) => a.priority - b.priority || a.seq - b.seq)
      sorted = true
    }
    const first = pool.shift()!
    if (abandoned(first)) {
      settle(first, undefined)
      continue
    }
    // The very first call for text on screen is small, so the top of the screen changes at once.
    const limit = first.priority === 0 && running === 0 && !warm ? FIRST_CHUNK : CHUNK[Math.min(first.priority, CHUNK.length - 1)]!
    warm = true
    const take = [first]
    let chars = first.text.length
    if (!first.alone) {
      for (let i = 0; i < pool.length && take.length < limit.lines; ) {
        const item = pool[i]!
        if (abandoned(item)) {
          pool.splice(i, 1)
          settle(item, undefined)
          continue
        }
        if (item.translator !== first.translator || item.alone) {
          i++
          continue
        }
        if (chars + item.text.length > limit.chars) break
        take.push(item)
        chars += item.text.length
        pool.splice(i, 1)
      }
    }
    running++
    void run(take).then(() => {
      running--
      pump()
    })
  }
}

async function run(take: Pending[]): Promise<void> {
  try {
    const translator = await take[0]!.translator
    if (take.length === 1) {
      settle(take[0]!, await translateSegment(translator, take[0]!.text))
      return
    }
    let parts: string[] | null = null
    try {
      const result = normalizeTags(await translate(translator, take.map((item, i) => `[${i + 1}] ${item.text}`).join("\n")))
      parts = numbered(result, take.length)
    } catch {
      // The shared call failed: each text gets a call of its own below.
    }
    // Texts the shared call lost go back into the pool on their own, so they don't hold this slot
    // and text on screen can still go first.
    take.forEach((item, i) => {
      const part = parts?.[i] ?? ""
      if (part && sameTags(item.text, part)) return settle(item, part)
      item.alone = true
      pool.push(item)
      sorted = false
    })
  } catch (error) {
    for (const item of take) if (open.get(item.key) === item) settle(item, undefined, error)
  }
}

/** Chrome's translate call, given up after CALL_TIMEOUT_MS. */
function translate(translator: ChromeTranslator, text: string): Promise<string> {
  let timer: ReturnType<typeof setTimeout> | undefined
  const timeout = new Promise<never>((_, reject) => {
    timer = setTimeout(() => reject(new Error("Chrome's translator took too long")), CALL_TIMEOUT_MS)
  })
  return Promise.race([translator.translate(text), timeout]).finally(() => clearTimeout(timer))
}

/**
 * Translates segments, reporting each as soon as it is done. Texts are sent several at a time, one
 * per line, and one by one when the translator doesn't keep the lines or their placeholders apart.
 * A segment with inline placeholders is translated piece by piece when the translator drops them.
 */
export async function translateWithChrome(
  segments: Segment[],
  source: string,
  target: string,
  signal: AbortSignal,
  onSegment: (segment: Segment, text: string) => void,
  priority = 1,
): Promise<void> {
  const pair = `${source}>${target}`
  const translator = translatorFor(source, target)
  await translator
  const work = segments.map(async (segment) => {
    const parts = sentences(segment.text)
    const translated = await Promise.all(
      parts.map(async (part) => {
        if (!/\p{L}/u.test(part)) return part
        const lead = /^\s*/.exec(part)![0]
        const trail = /\s*$/.exec(part)![0]
        const text = await request(pair, translator, part.trim(), priority, signal)
        return text === undefined ? undefined : lead + text + trail
      }),
    )
    if (signal.aborted || translated.some((text) => text === undefined)) return
    onSegment(segment, translated.join("").trim())
  })
  pump()
  const results = await Promise.allSettled(work)
  const failed = results.find((result) => result.status === "rejected")
  if (failed) throw (failed as PromiseRejectedResult).reason
}

/**
 * Chrome's translator joins lines into one, so each text in a call is numbered "[1] ", "[2] " and
 * the answer is split at the numbers. Returns null unless every number comes back once, in order.
 */
function numbered(result: string, count: number): string[] | null {
  const pieces = result.split(/\s*\[(\d+)\]\s*/)
  if (pieces.shift()!.trim() !== "" || pieces.length !== count * 2) return null
  const parts: string[] = []
  for (let i = 0; i < count; i++) {
    if (Number(pieces[i * 2]) !== i + 1) return null
    parts.push(pieces[i * 2 + 1]!.trim())
  }
  return parts
}

/** Chrome's translator sometimes writes placeholders in capitals or with spaces: <G1>, < /g1>. */
function normalizeTags(text: string): string {
  return text.replace(/<\s*(\/?)\s*([gx])\s*(\d+)\s*(\/?)\s*>/gi, (_, close, letter, n, self) => `<${close}${letter.toLowerCase()}${n}${self}>`)
}

async function translateSegment(translator: ChromeTranslator, text: string): Promise<string> {
  if (!TAG.test(text)) return translate(translator, text)
  const whole = normalizeTags(await translate(translator, text))
  if (sameTags(text, whole)) return whole
  // Keep the structure: translate the text between placeholders separately.
  const parts = text.split(TAG)
  const translated = await Promise.all(
    parts.map(async (part) => {
      if (TAG.test(part) || !/\p{L}/u.test(part)) return part
      const lead = /^\s*/.exec(part)![0]
      const trail = /\s*$/.exec(part)![0]
      return lead + (await translate(translator, part.trim())) + trail
    }),
  )
  return translated.join("")
}

function sameTags(a: string, b: string): boolean {
  const tags = (s: string) => (s.match(new RegExp(TAG.source, "g")) ?? []).map((t) => t.replace(/\s+/g, "")).sort().join()
  return tags(a) === tags(b)
}

/** Detects the page language on this computer when the page doesn't declare one. */
export async function detectWithChrome(sample: string): Promise<string> {
  if (typeof LanguageDetector === "undefined" || !sample.trim()) return ""
  try {
    if ((await LanguageDetector.availability()) !== "available") return ""
    const [best] = await (await LanguageDetector.create()).detect(sample)
    return best && best.confidence > 0.6 ? best.detectedLanguage : ""
  } catch {
    return ""
  }
}
