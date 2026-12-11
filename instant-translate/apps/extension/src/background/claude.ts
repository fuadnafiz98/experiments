import Anthropic from "@anthropic-ai/sdk"
import type { PageContext, Segment } from "../shared/messages"
import { buildPageContext, buildSystemPrompt, formatSegments, SegmentStreamParser } from "../shared/protocol"
import { languageName } from "../shared/languages"
import type { Settings } from "../shared/settings"

let client: { key: string; instance: Anthropic } | null = null

function clientFor(apiKey: string): Anthropic {
  if (client?.key !== apiKey) {
    client = {
      key: apiKey,
      // The key belongs to the person using the extension and stays in this browser profile.
      instance: new Anthropic({ apiKey, dangerouslyAllowBrowser: true, maxRetries: 2 }),
    }
  }
  return client.instance
}

export class TranslationError extends Error {
  constructor(
    message: string,
    /** Fatal errors stop the page translation (for example a rejected API key). */
    readonly fatal: boolean,
  ) {
    super(message)
  }
}

interface TranslateOptions {
  segments: Segment[]
  context: PageContext
  settings: Settings
  apiKey: string
  signal: AbortSignal
  onSegment: (segment: Segment, translation: string) => void
}

function requestParams(options: TranslateOptions, fast: boolean): Anthropic.Beta.MessageCreateParamsStreaming {
  const { settings, context, segments } = options
  const model = settings.model
  const params: Anthropic.Beta.MessageCreateParamsStreaming = {
    model,
    max_tokens: 16000,
    stream: true,
    // Stable per language and instructions, so repeated batches from the same page reuse the cache.
    system: [
      {
        type: "text",
        text: buildSystemPrompt(languageName(settings.targetLanguage), settings.customInstructions),
        cache_control: { type: "ephemeral" },
      },
    ],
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
  const { segments, signal, onSegment, apiKey } = options
  const parser = new SegmentStreamParser((index, text) => {
    const segment = segments[index - 1]
    if (segment && text) onSegment(segment, text)
  })
  const { betas, ...body } = requestParams(options, fast)
  const stream = clientFor(apiKey).beta.messages.stream({ ...body, ...(betas ? { betas } : {}) }, { signal })
  for await (const event of stream) {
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
}

/** Streams a batch through Claude, calling `onSegment` as each translated line completes. */
export async function translateBatch(options: TranslateOptions): Promise<void> {
  const fast = options.settings.fastMode
  try {
    await run(options, fast)
  } catch (error) {
    if (fast && error instanceof Anthropic.RateLimitError) {
      // Fast output has its own rate limit; fall back to standard speed.
      return run(options, false)
    }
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
    return new TranslationError("Claude's rate limit was reached. Some text will stay untranslated.", false)
  }
  if (error instanceof Anthropic.APIConnectionError) {
    return new TranslationError("Can't reach the Claude API. Check your connection.", false)
  }
  if (error instanceof Anthropic.APIError) {
    return new TranslationError(`Claude API error ${error.status ?? ""}: ${error.message}`.trim(), false)
  }
  return new TranslationError(error instanceof Error ? error.message : String(error), false)
}
