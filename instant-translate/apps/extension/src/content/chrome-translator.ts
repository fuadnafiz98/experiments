import type { Segment } from "../shared/messages"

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
 * Calls to Chrome's translator go through one queue here, so text on screen (priority 0) is never
 * stuck behind the rest of the page (priority 1). Two calls run at once to hide the hand-over cost.
 */
const CONCURRENCY = 2
const jobs: { priority: number; seq: number; run: () => void }[] = []
let running = 0
let seq = 0

function schedule<T>(priority: number, signal: AbortSignal, task: () => Promise<T>): Promise<T | undefined> {
  return new Promise((resolve, reject) => {
    const run = () => {
      running++
      const work = signal.aborted ? Promise.resolve(undefined) : task()
      work.then(resolve, reject).finally(() => {
        running--
        next()
      })
    }
    jobs.push({ priority, seq: seq++, run })
    jobs.sort((a, b) => a.priority - b.priority || a.seq - b.seq)
    next()
  })
}

function next(): void {
  while (running < CONCURRENCY && jobs.length) jobs.shift()!.run()
}

/** Plain lines are sent to the translator together, one per line, up to these limits. */
const CHUNK = { lines: 16, chars: 1200 }

/**
 * Translates segments, reporting each as soon as it is done. Plain segments are translated several
 * at a time, one per line, and one by one when the translator doesn't keep the lines apart.
 * Segments with inline placeholders are translated as one sentence when the translator keeps the
 * placeholders, and piece by piece otherwise.
 */
export async function translateWithChrome(
  segments: Segment[],
  source: string,
  target: string,
  signal: AbortSignal,
  onSegment: (segment: Segment, text: string) => void,
  priority = 1,
): Promise<void> {
  const translator = await translatorFor(source, target)
  const emit = (segment: Segment, text: string | undefined) => {
    if (text !== undefined && !signal.aborted) onSegment(segment, text)
  }
  const one = (segment: Segment) =>
    schedule(priority, signal, () => translateSegment(translator, segment.text)).then((text) => emit(segment, text))

  const chunks: Segment[][] = []
  const work: Promise<void>[] = []
  let chunk: Segment[] = []
  let chars = 0
  for (const segment of segments) {
    if (TAG.test(segment.text)) {
      work.push(one(segment))
      continue
    }
    if (chunk.length && (chunk.length >= CHUNK.lines || chars + segment.text.length > CHUNK.chars)) {
      chunks.push(chunk)
      chunk = []
      chars = 0
    }
    chunk.push(segment)
    chars += segment.text.length
  }
  if (chunk.length) chunks.push(chunk)

  for (const lines of chunks) {
    if (lines.length === 1) {
      work.push(one(lines[0]!))
      continue
    }
    const joined = lines.map((segment) => segment.text).join("\n")
    work.push(
      schedule(priority, signal, () => translator.translate(joined)).then(async (result) => {
        if (result === undefined) return
        const parts = result.replace(/\n+$/, "").split("\n")
        if (parts.length === lines.length && parts.every((part) => part.trim())) {
          lines.forEach((segment, i) => emit(segment, parts[i]!.trim()))
        } else {
          await Promise.all(lines.map(one))
        }
      }),
    )
  }
  await Promise.all(work)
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
