import Anthropic from "@anthropic-ai/sdk"
import type { PageContext, Segment } from "../shared/messages"
import { buildPageContext, buildSystemPrompt, formatSegments, SegmentStreamParser } from "../shared/protocol"
import { languageName } from "../shared/languages"
import type { ModelId, Settings } from "../shared/settings"

/** A stream that sends nothing for this long is treated as stalled and retried. */
const STALL_TIMEOUT_MS = 20_000

let client: { key: string; instance: Anthropic } | null = null

function clientFor(apiKey: string): Anthropic {
  if (client?.key !== apiKey) {
    client = {
      key: apiKey,
      // The key belongs to the person using the extension and stays in this browser profile.
      instance: new Anthropic({ apiKey, dangerouslyAllowBrowser: true, maxRetries: 2, timeout: 60_000 }),
    }
  }
  return client.instance
}

let warmedAt = 0

/** Opens the HTTPS connection to the API ahead of the first request, so it doesn't pay the handshake. */
export function warmConnection(): void {
  if (Date.now() - warmedAt < 60_000) return
  warmedAt = Date.now()
  fetch("https://api.anthropic.com/v1/models", { method: "HEAD", cache: "no-store" }).catch(() => undefined)
}

export class TranslationError extends Error {
  constructor(
    message: string,
    /** Fatal errors stop the page translation (for example a rejected API key). */
    readonly fatal: boolean,
    /** Rate limits, overload and network errors: the page sends the text again after a pause. */
    readonly retryable = false,
  ) {
    super(message)
  }
}

interface TranslateOptions {
  segments: Segment[]
  context: PageContext
  settings: Settings
  model: ModelId
  apiKey: string
  signal: AbortSignal
  onSegment: (segment: Segment, translation: string) => void
  onPartial: (segment: Segment, partial: string) => void
}

function requestParams(options: TranslateOptions, fast: boolean): Anthropic.Beta.MessageCreateParamsStreaming {
  const { settings, context, segments, model } = options
  const params: Anthropic.Beta.MessageCreateParamsStreaming = {
    model,
    max_tokens: 16000,
    stream: true,
    // The prompt is shorter than the smallest cacheable prefix, so it isn't marked for caching.
    system: buildSystemPrompt(languageName(settings.targetLanguage), settings.customInstructions),
    messages: [
      {
        role: "user",
        content: `${buildPageContext(context)}\n\nSegments:\n${formatSegments(segments)}`,
      },
    ],
    // Translation needs little deliberation; low effort keeps the first line quick.
    output_config: { effort: "low" },
  }
  if (model === "claude-haiku-5-5") {
    params.thinking = { type: "disabled" }
  } else {
    if (model === "claude-sonnet-5-5") params.thinking = { type: "between_tools" }
    // If the model declines a batch, the API retries it on a fallback model in the same call.
    params.betas = ["server-side-fallback-2026-07-01"]
    params.fallbacks = "default"
  }
  if (fast && model === "claude-opus-5-5") params.speed = "fast"
  return params
}

async function run(options: TranslateOptions, fast: boolean): Promise<void> {
  const { segments, signal, onSegment, onPartial, apiKey } = options
  const parser = new SegmentStreamParser(
    (index, text) => {
      const segment = segments[index - 1]
      if (segment && text) onSegment(segment, text)
    },
    (index, text) => {
      const segment = segments[index - 1]
      if (segment) onPartial(segment, text)
    },
  )
  const controller = new AbortController()
  const abort = () => controller.abort()
  signal.addEventListener("abort", abort)
  let stalled = false
  let timer: ReturnType<typeof setTimeout> | undefined
  const watch = () => {
    clearTimeout(timer)
    timer = setTimeout(() => {
      stalled = true
      controller.abort()
    }, STALL_TIMEOUT_MS)
  }
  try {
    watch()
    const { betas, ...body } = requestParams(options, fast)
    const stream = clientFor(apiKey).beta.messages.stream(
      { ...body, ...(betas ? { betas } : {}) },
      { signal: controller.signal },
    )
    for await (const event of stream) {
      watch()
      if (event.type === "content_block_start" && event.content_block.type === "fallback") {
        parser.discardPartial()
      } else if (event.type === "content_block_delta" && event.delta.type === "text_delta") {
        parser.push(event.delta.text)
      }
    }
    parser.end()
    const message = await stream.finalMessage()
    if (message.stop_reason === "refusal") {
      throw new TranslationError("Claude declined to translate part of this page.", false)
    }
  } catch (error) {
    if (stalled && !signal.aborted) throw new TranslationError("Claude stopped responding; retrying.", false, true)
    throw error
  } finally {
    clearTimeout(timer)
    signal.removeEventListener("abort", abort)
  }
}

/** Streams a batch through Claude, calling `onSegment` as each translated line completes. */
export async function translateBatch(options: TranslateOptions): Promise<void> {
  const fast = options.settings.fastMode
  try {
    try {
      await run(options, fast)
    } catch (error) {
      // Fast output has its own rate limit; fall back to standard speed.
      if (fast && error instanceof Anthropic.RateLimitError) await run(options, false)
      else throw error
    }
  } catch (error) {
    throw describe(error)
  }
}

function describe(error: unknown): unknown {
  if (error instanceof TranslationError || error instanceof Anthropic.APIUserAbortError) return error
  if (error instanceof Anthropic.AuthenticationError) {
    return new TranslationError("Claude rejected the API key. Check it in Settings.", true)
  }
  if (error instanceof Anthropic.PermissionDeniedError) {
    return new TranslationError("This API key can't use the selected model. Choose another model in Settings.", true)
  }
  if (error instanceof Anthropic.NotFoundError) {
    return new TranslationError("The selected model isn't available. Choose another model in Settings.", true)
  }
  if (error instanceof Anthropic.RateLimitError) {
    return new TranslationError("Claude's rate limit was reached; slowing down.", false, true)
  }
  if (error instanceof Anthropic.APIConnectionError) {
    return new TranslationError("Can't reach the Claude API. Check your connection.", false, true)
  }
  if (error instanceof Anthropic.InternalServerError) {
    return new TranslationError("Claude is busy; retrying.", false, true)
  }
  if (error instanceof Anthropic.APIError) {
    return new TranslationError(`Claude API error ${error.status ?? ""}: ${error.message}`.trim(), false)
  }
  return new TranslationError(error instanceof Error ? error.message : String(error), false)
}
