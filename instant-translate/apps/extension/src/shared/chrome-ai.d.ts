// Chrome's built-in on-device Translator and LanguageDetector APIs (Chrome 138+, window contexts only).
type AIAvailability = "unavailable" | "downloadable" | "downloading" | "available"

interface AIDownloadMonitor extends EventTarget {
  addEventListener(type: "downloadprogress", listener: (event: Event & { loaded: number }) => void): void
}

interface TranslatorOptions {
  sourceLanguage: string
  targetLanguage: string
  monitor?: (monitor: AIDownloadMonitor) => void
  signal?: AbortSignal
}

interface ChromeTranslator {
  translate(input: string, options?: { signal?: AbortSignal }): Promise<string>
  destroy(): void
}

declare var Translator:
  | {
      availability(options: { sourceLanguage: string; targetLanguage: string }): Promise<AIAvailability>
      create(options: TranslatorOptions): Promise<ChromeTranslator>
    }
  | undefined

declare var LanguageDetector:
  | {
      availability(): Promise<AIAvailability>
      create(): Promise<{ detect(input: string): Promise<{ detectedLanguage: string; confidence: number }[]> }>
    }
  | undefined
