export type ModelId = "claude-opus-5-5" | "claude-sonnet-5-5" | "claude-haiku-5-5"
export type AutoTranslate = "sites" | "foreign"
/** "chrome": Chrome's free on-device translator. "claude": context-aware translation with an API key. */
export type Engine = "chrome" | "claude"

export interface Settings {
  engine: Engine
  targetLanguage: string
  model: ModelId
  /** Opus 5.5 only: faster output at a higher price. */
  fastMode: boolean
  /** Translate text on screen and newly shown menus, dialogs and tooltips with Claude Haiku 5.5. */
  quickModel: boolean
  /** With Claude: show Chrome's on-device translation at once, then replace it with Claude's. */
  instantPreview: boolean
  /** "sites": only hosts in `alwaysTranslate`. "foreign": every page not already in the target language. */
  autoTranslate: AutoTranslate
  /** Keep Chrome's own page translation off the sites this extension translates automatically. */
  keepChromeTranslateOff: boolean
  alwaysTranslate: string[]
  neverTranslate: string[]
  customInstructions: string
}

export const DEFAULT_SETTINGS: Settings = {
  engine: "chrome",
  targetLanguage: "en",
  model: "claude-opus-5-5",
  fastMode: false,
  quickModel: false,
  instantPreview: true,
  autoTranslate: "sites",
  keepChromeTranslateOff: true,
  alwaysTranslate: [],
  neverTranslate: [],
  customInstructions: "",
}

export const MODELS: { id: ModelId; name: string; description: string }[] = [
  {
    id: "claude-opus-5-5",
    name: "Claude Opus 5.5",
    description: "Best wording and context. Supports fast output.",
  },
  {
    id: "claude-sonnet-5-5",
    name: "Claude Sonnet 5.5",
    description: "Quick, with strong quality.",
  },
  {
    id: "claude-haiku-5-5",
    name: "Claude Haiku 5.5",
    description: "Quickest and lowest cost.",
  },
]

/** Preferences sync across the user's browsers; the API key stays on this device. */
export async function getSettings(): Promise<Settings> {
  const stored = await chrome.storage.sync.get({ ...DEFAULT_SETTINGS } as Record<string, unknown>)
  return { ...DEFAULT_SETTINGS, ...(stored as Partial<Settings>) }
}

export async function updateSettings(patch: Partial<Settings>): Promise<Settings> {
  await chrome.storage.sync.set(patch)
  return getSettings()
}

export async function getApiKey(): Promise<string> {
  const { apiKey } = await chrome.storage.local.get({ apiKey: "" })
  return typeof apiKey === "string" ? apiKey : ""
}

export async function setApiKey(apiKey: string): Promise<void> {
  await chrome.storage.local.set({ apiKey: apiKey.trim() })
}

export function onSettingsChanged(callback: (settings: Settings) => void): () => void {
  const listener = (_changes: unknown, area: string) => {
    if (area === "sync") void getSettings().then(callback)
  }
  chrome.storage.onChanged.addListener(listener)
  return () => chrome.storage.onChanged.removeListener(listener)
}

export function hostOf(url: string | undefined): string {
  if (!url) return ""
  try {
    const { protocol, hostname } = new URL(url)
    return protocol === "http:" || protocol === "https:" ? hostname : ""
  } catch {
    return ""
  }
}
