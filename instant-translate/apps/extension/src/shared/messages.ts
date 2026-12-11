/** A piece of page text to translate. `text` may hold <gN>…</gN> and <xN/> placeholders. */
export interface Segment {
  id: number
  text: string
  /** Kind of interface text, e.g. "button" or "tooltip"; empty for running text. */
  hint?: string
}

export interface PageContext {
  title: string
  url: string
  sourceLanguage: string
  description: string
}

/** Content script -> background, over the "translate" port. */
export type PortRequest =
  | {
      type: "translate"
      batchId: number
      segments: Segment[]
      context: PageContext
      /** "quick": text on screen or just shown (menus, tooltips); may go to the quick model. */
      lane: "quick" | "normal"
      /** Second attempt for these segments: accept translations even if placeholders don't match. */
      retry: boolean
    }
  | { type: "preload"; host: string }
  | { type: "ping" }
  | { type: "cancel" }

/** Background -> content script, over the "translate" port. */
export type PortResponse =
  | { type: "segment"; batchId: number; id: number; text: string; cached: boolean }
  /** The start of a translation that is still streaming. */
  | { type: "partial"; batchId: number; id: number; text: string }
  | { type: "done"; batchId: number }
  /** `retryable`: a rate limit, overload or network error; the page sends the text again later. */
  | { type: "error"; batchId: number; message: string; fatal: boolean; retryable: boolean }
  /** Translations saved for this site, so text seen before can be applied without a request. */
  | { type: "preloaded"; entries: [string, string][] }

export type EngineInUse = "chrome" | "claude"

export type TabState =
  | { status: "idle" }
  | { status: "translating"; done: number; total: number; engine: EngineInUse; warning?: string }
  | { status: "translated"; done: number; total: number; engine: EngineInUse; warning?: string }
  | { status: "error"; message: string }

/** Popup or background -> content script (chrome.tabs.sendMessage). */
export type TabCommand =
  | { type: "translate" }
  | { type: "restore" }
  | { type: "toggle" }
  | { type: "getState" }
  /** The page's language, so the popup can download Chrome's language pack after a click. */
  | { type: "getLanguage" }

/** Content script -> background (chrome.runtime.sendMessage). */
export type RuntimeMessage =
  | { type: "state"; state: TabState }
  | { type: "openOptions" }
  | { type: "clearCache" }
