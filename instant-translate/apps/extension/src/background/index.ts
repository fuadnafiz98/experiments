import Anthropic from "@anthropic-ai/sdk"
import * as cache from "./cache"
import { translateBatch, TranslationError, warmConnection } from "./claude"
import type { PortRequest, PortResponse, RuntimeMessage, TabCommand, TabState } from "../shared/messages"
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

chrome.runtime.onInstalled.addListener(async ({ reason }) => {
  if (reason === "install" && !(await getApiKey())) await chrome.runtime.openOptionsPage()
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
      post({ type: "preloaded", entries: await cache.siteTranslations(language, instructions, request.host) })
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
          if (valid) cache.put(language, instructions, host, segment.text, text)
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

chrome.runtime.onMessage.addListener((message: RuntimeMessage, sender, sendResponse) => {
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
  } else if (state.status === "error") {
    text = "!"
    color = "#a11d13"
  }
  await chrome.action.setBadgeText({ tabId, text }).catch(() => undefined)
  await chrome.action.setBadgeBackgroundColor({ tabId, color }).catch(() => undefined)
}
