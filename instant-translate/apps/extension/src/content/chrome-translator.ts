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
 * Translates segments one by one, in order. Segments with inline placeholders are translated as one
 * sentence when the translator keeps the placeholders, and piece by piece otherwise.
 */
export async function translateWithChrome(
  segments: Segment[],
  source: string,
  target: string,
  signal: AbortSignal,
  onSegment: (segment: Segment, text: string) => void,
): Promise<void> {
  const translator = await translatorFor(source, target)
  for (const segment of segments) {
    if (signal.aborted) return
    onSegment(segment, await translateSegment(translator, segment.text))
  }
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
