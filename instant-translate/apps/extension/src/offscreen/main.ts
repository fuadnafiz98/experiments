/**
 * A hidden extension page that runs Chrome's on-device translator for every site.
 *
 * Chrome lets each site use its translator only after a click on that site. This page belongs to
 * the extension, so one click in the toolbar popup unlocks it for good, and pages never wait for
 * a click of their own. The translator is only offered in window contexts, so the service worker
 * can't run it itself.
 */
import type { OffscreenRequest, OffscreenResponse } from "../shared/messages"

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

async function handle(request: OffscreenRequest): Promise<OffscreenResponse> {
  if (typeof Translator === "undefined") return { availability: "unavailable" }
  try {
    if (request.type === "availability") {
      const availability = await Translator.availability({ sourceLanguage: request.source, targetLanguage: request.target })
      return { availability }
    }
    const translator = await translatorFor(request.source, request.target)
    return { text: await translator.translate(request.text) }
  } catch (error) {
    return { error: error instanceof Error ? error.message : String(error), name: error instanceof DOMException ? error.name : "Error" }
  }
}

chrome.runtime.onMessage.addListener((message: { target?: string; request?: OffscreenRequest }, _sender, sendResponse) => {
  if (message.target !== "offscreen" || !message.request) return false
  void handle(message.request).then(sendResponse)
  return true
})
