import type { Segment } from "../shared/messages"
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
  { lines: 8, chars: 600 },
  { lines: 32, chars: 2400 },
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
}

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
    const item: Pending = { key, text, translator, priority, seq: seq++, waiters: [waiter] }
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
    // Text with a line break of its own can't share a call.
    if (!first.text.includes("\n")) {
      for (let i = 0; i < pool.length && take.length < limit.lines; ) {
        const item = pool[i]!
        if (abandoned(item)) {
          pool.splice(i, 1)
          settle(item, undefined)
          continue
        }
        if (item.translator !== first.translator || item.text.includes("\n")) {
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
    const result = await translator.translate(take.map((item) => item.text).join("\n"))
    const parts = result.replace(/\n+$/, "").split("\n")
    const kept = parts.length === take.length
    const redo: Pending[] = []
    take.forEach((item, i) => {
      const part = kept ? parts[i]!.trim() : ""
      if (part && sameTags(item.text, part)) settle(item, part)
      else redo.push(item)
    })
    // The translator merged lines or lost placeholders: those go one at a time.
    for (const item of redo) settle(item, abandoned(item) ? undefined : await translateSegment(translator, item.text))
  } catch (error) {
    for (const item of take) if (open.get(item.key) === item) settle(item, undefined, error)
  }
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

async function translateSegment(translator: ChromeTranslator, text: string): Promise<string> {
  if (!TAG.test(text)) return translator.translate(text)
  const whole = await translator.translate(text)
  if (sameTags(text, whole)) return whole
  // Keep the structure: translate the text between placeholders separately.
  const parts = text.split(TAG)
  const translated = await Promise.all(
    parts.map(async (part) => {
      if (TAG.test(part) || !/\p{L}/u.test(part)) return part
      const lead = /^\s*/.exec(part)![0]
      const trail = /\s*$/.exec(part)![0]
      return lead + (await translator.translate(part.trim())) + trail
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
