/** A piece of page text to translate. `text` may hold <gN>…</gN> and <xN/> placeholders. */
export interface Segment {
  id: number
  text: string
}

export interface PageContext {
  title: string
  url: string
  sourceLanguage: string
  description: string
}

/** Content script -> background, over the "translate" port. */
export type PortRequest =
  | { type: "translate"; batchId: number; segments: Segment[]; context: PageContext }
  | { type: "cancel" }

/** Background -> content script, over the "translate" port. */
export type PortResponse =
  | { type: "segment"; batchId: number; id: number; text: string; cached: boolean }
  | { type: "done"; batchId: number }
  | { type: "error"; batchId: number; message: string; fatal: boolean }

export type TabState =
  | { status: "idle" }
  | { status: "translating"; done: number; total: number; warning?: string }
  | { status: "translated"; done: number; total: number; warning?: string }
  | { status: "error"; message: string }

/** Popup or background -> content script (chrome.tabs.sendMessage). */
export type TabCommand =
  | { type: "translate" }
  | { type: "restore" }
  | { type: "toggle" }
  | { type: "getState" }

/** Content script -> background (chrome.runtime.sendMessage). */
export type RuntimeMessage =
  | { type: "state"; state: TabState }
  | { type: "openOptions" }
  | { type: "clearCache" }
