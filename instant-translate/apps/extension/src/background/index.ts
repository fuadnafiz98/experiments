import Anthropic from "@anthropic-ai/sdk"
import * as cache from "./cache"
import { translateBatch, TranslationError, warmConnection } from "./claude"
import type { OffscreenRequest, OffscreenResponse, PortRequest, PortResponse, RuntimeMessage, TabCommand, TabState } from "../shared/messages"
import { placeholdersMatch } from "../shared/protocol"
import { getApiKey, getSettings, hostOf, type Settings } from "../shared/settings"

const tabStates = new Map<number, TabState>()
/** Partial lines are sent at most this often per segment. */
const PARTIAL_INTERVAL_MS = 60

// Settings and key are read once and kept until they change, instead of two storage reads per batch.
let config: Promise<[Settings, string]> | null = null
const loadConfig = () => (config ??= Promise.all([getSettings(), getApiKey()]))
chrome.storage.onChanged.addListener(() => {
  config = null
})

chrome.runtime.onConnect.addListener((port) => {
  if (port.name !== "translate") return
  warmConnection()
  void loadConfig()
  const controllers = new Set<AbortController>()
  const post = (message: PortResponse) => {
    try {
      port.postMessage(message)
    } catch {
      // The page went away.
    }
  }

  port.onDisconnect.addListener(() => {
    // Read it so Chrome doesn't log it: a page going into the back/forward
    // cache or closing is a normal way for the port to end.
    void chrome.runtime.lastError
    for (const controller of controllers) controller.abort()
  })

  port.onMessage.addListener(async (request: PortRequest) => {
    if (request.type === "ping") return
    if (request.type === "cancel") {
      for (const controller of controllers) controller.abort()
      controllers.clear()
      return
    }
    const [settings, apiKey] = await loadConfig()
    const instructions = settings.customInstructions
    const language = settings.targetLanguage

    if (request.type === "preload") {
      const none: Promise<[string, string][]> = Promise.resolve([])
      const [own, ownPage, onDevice, onDevicePage] = await Promise.all([
        cache.siteTranslations(language, instructions, request.host),
        cache.pageTranslations(language, instructions, request.url),
        request.onDevice ? cache.siteTranslations(language, cache.ON_DEVICE, request.host) : none,
        request.onDevice ? cache.pageTranslations(language, cache.ON_DEVICE, request.url) : none,
      ])
      // Claude's translations win over Chrome's for the same text.
      post({ type: "preloaded", entries: [...onDevice, ...onDevicePage, ...own, ...ownPage] })
      return
    }
    if (request.type === "store") {
      const namespace = request.claude ? instructions : cache.ON_DEVICE
      for (const [source, text] of request.entries) cache.put(language, namespace, request.host, source, text, request.url)
      return
    }
    if (request.type === "lookup") {
      const { segments, host } = request
      const [own, onDevice] = await Promise.all([
        cache.getMany(segments.map((s) => cache.cacheKey(language, instructions, host, s.text))),
        cache.getMany(segments.map((s) => cache.cacheKey(language, cache.ON_DEVICE, host, s.text))),
      ])
      const entries = segments.flatMap((s, i): [number, string][] => {
        const text = own[i] ?? onDevice[i]
        return text === undefined ? [] : [[s.id, text]]
      })
      post({ type: "found", batchId: request.batchId, entries })
      return
    }

    const { batchId, segments, context, lane, retry } = request
    if (!apiKey) {
      post({ type: "error", batchId, message: "Add your Claude API key in Settings to translate.", fatal: true, retryable: false })
      return
    }
    const host = hostOf(context.url)

    // Answer what is already known straight away, then translate the rest.
    const keys = segments.map((s) => cache.cacheKey(language, instructions, host, s.text))
    const cached = await cache.getMany(keys)
    const remaining = segments.filter((segment, i) => {
      const hit = cached[i]
      if (hit === undefined) return true
      post({ type: "segment", batchId, id: segment.id, text: hit, cached: true })
      return false
    })
    if (remaining.length === 0) {
      post({ type: "done", batchId })
      return
    }

    const controller = new AbortController()
    controllers.add(controller)
    const partialSentAt = new Map<number, number>()
    try {
      await translateBatch({
        segments: remaining,
        context,
        settings,
        model: lane === "quick" && settings.quickModel ? "claude-haiku-5-5" : settings.model,
        apiKey,
        signal: controller.signal,
        onSegment: (segment, text) => {
          // A line whose placeholders don't match the source is skipped, so the page asks again.
          // On the second attempt it is used but not saved.
          const valid = placeholdersMatch(segment.text, text)
          if (!valid && !retry) return
          // Pieces of a paragraph aren't kept for the page; the paragraph is, once put together.
          if (valid) cache.put(language, instructions, host, segment.text, text, context.paragraph ? "" : context.url)
          post({ type: "segment", batchId, id: segment.id, text, cached: false })
        },
        onPartial: (segment, text) => {
          if (/[<]/.test(segment.text)) return
          const now = Date.now()
          if (now - (partialSentAt.get(segment.id) ?? 0) < PARTIAL_INTERVAL_MS) return
          partialSentAt.set(segment.id, now)
          post({ type: "partial", batchId, id: segment.id, text })
        },
      })
      post({ type: "done", batchId })
    } catch (error) {
      if (error instanceof Anthropic.APIUserAbortError || controller.signal.aborted) return
      const known = error instanceof TranslationError ? error : null
      const message = error instanceof Error ? error.message : String(error)
      post({ type: "error", batchId, message, fatal: known?.fatal ?? false, retryable: known?.retryable ?? false })
    } finally {
      controllers.delete(controller)
    }
  })
})

let offscreen: Promise<void> | null = null

/** Opens the hidden page that runs Chrome's translator, once. */
function ensureOffscreen(): Promise<void> {
  offscreen ??= (async () => {
    const contexts = await chrome.runtime.getContexts({ contextTypes: [chrome.runtime.ContextType.OFFSCREEN_DOCUMENT] })
    if (contexts.length) return
    await chrome.offscreen.createDocument({
      url: "offscreen.html",
      reasons: [chrome.offscreen.Reason.WORKERS],
      justification: "Runs Chrome's on-device translator, which service workers can't use, for every site.",
    })
  })().catch((error: unknown) => {
    offscreen = null
    throw error
  })
  return offscreen
}

async function askOffscreen(request: OffscreenRequest): Promise<OffscreenResponse> {
  for (let attempt = 0; ; attempt++) {
    try {
      await ensureOffscreen()
      const response = (await chrome.runtime.sendMessage({ target: "offscreen", request })) as OffscreenResponse | undefined
      if (response) return response
      throw new Error("No answer from the translator page")
    } catch (error) {
      // The page was closed or is still loading: open it again once.
      offscreen = null
      if (attempt >= 1) return { error: error instanceof Error ? error.message : String(error), name: "Error" }
    }
  }
}

chrome.runtime.onMessage.addListener((message: RuntimeMessage, sender, sendResponse) => {
  if (message.type === "extensionTranslator") {
    void askOffscreen(message.request).then(sendResponse)
    return true
  }
  if (message.type === "state" && sender.tab?.id !== undefined && sender.frameId === 0) {
    tabStates.set(sender.tab.id, message.state)
    void updateBadge(sender.tab.id, message.state)
  } else if (message.type === "openOptions") {
    void chrome.runtime.openOptionsPage()
  } else if (message.type === "clearCache") {
    cache.clear().then(
      () => sendResponse({ ok: true }),
      () => sendResponse({ ok: false }),
    )
    return true
  }
  return false
})

chrome.tabs.onRemoved.addListener((tabId) => tabStates.delete(tabId))

chrome.commands.onCommand.addListener(async (command, tab) => {
  if (command !== "toggle-translation" || tab?.id === undefined) return
  const toggle: TabCommand = { type: "toggle" }
  await chrome.tabs.sendMessage(tab.id, toggle).catch(() => undefined)
})

async function updateBadge(tabId: number, state: TabState): Promise<void> {
  const settings = await getSettings()
  let text = ""
  // Badge colours are the theme's foreground and destructive tokens (light mode).
  let color = "#1a1a1a"
  if (state.status === "translating") {
    text = state.total ? `${Math.min(99, Math.floor((state.done / state.total) * 100))}%` : "…"
  } else if (state.status === "translated") {
    text = settings.targetLanguage.toUpperCase()
  } else if (state.status === "needsClick" || state.status === "downloading") {
    text = "…"
  } else if (state.status === "error") {
    text = "!"
    color = "#a11d13"
  }
  await chrome.action.setBadgeText({ tabId, text }).catch(() => undefined)
  await chrome.action.setBadgeBackgroundColor({ tabId, color }).catch(() => undefined)
}
