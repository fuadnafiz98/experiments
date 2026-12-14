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
  /** The whole paragraph, when the segments are pieces of it sent on their own to show sooner. */
  paragraph?: string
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
  /** `onDevice`: also serve translations made by Chrome's translator (the page is using it). */
  | { type: "preload"; host: string; url: string; onDevice: boolean }
  /** Saved translations for some of a batch, before Chrome's translator does the rest. */
  | { type: "lookup"; batchId: number; host: string; segments: Segment[] }
  /** Translations Chrome's translator made, to save for later visits. */
  /** `claude`: translations Claude made, put together from pieces; otherwise Chrome's. */
  | { type: "store"; host: string; url: string; entries: [string, string][]; claude?: boolean }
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
  /** Saved translations found for a lookup, by segment id. */
  | { type: "found"; batchId: number; entries: [number, string][] }

export type EngineInUse = "chrome" | "claude"

export type TabState =
  | { status: "idle" }
  | { status: "translating"; done: number; total: number; engine: EngineInUse; warning?: string }
  | { status: "translated"; done: number; total: number; engine: EngineInUse; warning?: string }
  | { status: "error"; message: string }
  /** Chrome's translator waits for a click on the page before it can start on this site. */
  | { status: "needsClick"; language: string }
  | { status: "downloading"; percent: number }

/** Popup or background -> content script (chrome.tabs.sendMessage). */
export type TabCommand =
  | { type: "translate" }
  | { type: "restore" }
  | { type: "toggle" }
  | { type: "getState" }
  /** The page's language, so the popup can download Chrome's language pack after a click. */
  | { type: "getLanguage" }

/** Content script -> background (chrome.runtime.sendMessage). */
/** Work for Chrome's translator in the extension's hidden page, which every site can use. */
export type OffscreenRequest =
  | { type: "availability"; source: string; target: string }
  | { type: "translate"; source: string; target: string; text: string }

export type OffscreenResponse = { availability: AIAvailability } | { text: string } | { error: string; name: string }

export type RuntimeMessage =
  | { type: "state"; state: TabState }
  | { type: "extensionTranslator"; request: OffscreenRequest }
  | { type: "openOptions" }
  | { type: "clearCache" }
