/** Several chat models used as one: the first that answers wins, and one that fails rests for a while. */
import type { LanguageModel } from "ai";
import type { ModelCall } from "./contract";

export type ChatModel = Extract<LanguageModel, { specificationVersion: "v4" }>;
type CallOptions = Parameters<ChatModel["doStream"]>[0];
type StreamPart = Awaited<ReturnType<ChatModel["doStream"]>>["stream"] extends ReadableStream<infer Part> ? Part : never;
type Usage = Extract<StreamPart, { type: "finish" }>["usage"];

/** Its message is written for the person who asked, and never repeats what the provider sent. */
export class ModelsUnavailableError extends Error {}
class EmptyAnswerError extends Error {}
class SilentModelError extends Error {}
class MisplacedToolCallError extends Error {}

interface Options {
  onCall?: (call: ModelCall) => void;
  /** How long a model may take until its first word or tool call. */
  silenceMs?: number;
  /** The first pause after a failure. It doubles with every failure in a row. */
  pauseMs?: number;
}

/** Shared by all requests, so the next question does not start with a model that is known to be busy. */
const resting = new Map<string, { until: number; failures: number; problem: string }>();
const longestPauseMs = 60_000;
const attemptsPerModel = 3;

interface ProviderError { statusCode?: number; responseHeaders?: Record<string, string>; responseBody?: string; message?: string }

/** Errors inside a stream have no status code, only the provider's own `code`. */
const statusOf = (error: unknown): number | undefined => {
  const { statusCode, code } = (error ?? {}) as ProviderError & { code?: unknown };
  return statusCode !== undefined && statusCode !== 200 ? statusCode : typeof code === "number" ? code : undefined;
};

function reason(error: unknown): string {
  if (error instanceof EmptyAnswerError) return "empty answer";
  if (error instanceof SilentModelError) return "no answer in time";
  if (error instanceof MisplacedToolCallError) return "tool call written as text";
  const status = statusOf(error);
  if (status === 429) return "rate limited";
  if (status === 402 || status === 403) return `not allowed for this key (${status})`;
  if (status === 404) return "not available (404)";
  return status ? `failed (${status})` : "connection failed";
}

function pauseAfter(error: unknown, failures: number, pauseMs: number): number {
  const asked = Number((error as ProviderError)?.responseHeaders?.["retry-after"]) * 1_000;
  if (asked > 0) return Math.min(asked, longestPauseMs);
  // These do not go away by themselves.
  if ([400, 402, 403, 404].includes(statusOf(error) ?? 0)) return longestPauseMs;
  return Math.min(pauseMs * 2 ** (failures - 1), longestPauseMs);
}

function throwIfHopeless(error: unknown): void {
  if (statusOf(error) === 401) throw new ModelsUnavailableError("OpenRouter rejected the API key. Check OPENROUTER_API_KEY.");
  const { responseBody, message } = (error ?? {}) as ProviderError;
  if (/per-day/.test(`${responseBody} ${message}`)) throw new ModelsUnavailableError("The daily limit for free models is used up. It resets at midnight UTC.");
}

export function fallbackModel(models: ChatModel[], { onCall, silenceMs = 40_000, pauseMs = 2_000 }: Options = {}): ChatModel {
  async function firstThatAnswers<T>(signal: AbortSignal | undefined, run: (model: ChatModel, signal: AbortSignal, started: number) => Promise<T>): Promise<T> {
    for (let attempt = 0; attempt < models.length * attemptsPerModel; attempt++) {
      const [next] = [...models].sort((a, b) => readyAt(a) - readyAt(b));
      const wait = readyAt(next) - Date.now();
      // A model that needs a long rest has failed for this question.
      if (wait > 15_000) break;
      if (wait > 0) await sleep(wait, signal);
      const started = performance.now();
      const silence = new AbortController();
      const timer = setTimeout(() => silence.abort(new SilentModelError()), silenceMs);
      try {
        const attemptSignal = AbortSignal.any([silence.signal, ...(signal ? [signal] : [])]);
        const result = await orAbort(run(next, attemptSignal, started), attemptSignal);
        resting.delete(next.modelId);
        return result;
      } catch (error) {
        signal?.throwIfAborted();
        const failures = (resting.get(next.modelId)?.failures ?? 0) + 1;
        resting.set(next.modelId, { failures, until: Date.now() + pauseAfter(error, failures, pauseMs), problem: reason(error) });
        onCall?.({ model: next.modelId, ms: Math.round(performance.now() - started), inputTokens: null, outputTokens: null, error: reason(error) });
        throwIfHopeless(error);
      } finally {
        clearTimeout(timer);
      }
    }
    const list = models.map(model => `${model.modelId}: ${resting.get(model.modelId)?.problem ?? "not asked"}`).join("; ");
    throw new ModelsUnavailableError(`No chat model answered. ${list}. Try again in a minute.`);
  }

  const succeeded = (model: ChatModel, started: number, usage: Usage | undefined) =>
    onCall?.({ model: model.modelId, ms: Math.round(performance.now() - started), inputTokens: usage?.inputTokens.total ?? null, outputTokens: usage?.outputTokens.total ?? null, error: null });

  return {
    specificationVersion: "v4",
    provider: "shoal.fallback",
    modelId: models.map(model => model.modelId).join(","),
    supportedUrls: {},
    doGenerate: options => firstThatAnswers(options.abortSignal, async (model, signal, started) => {
      const result = await model.doGenerate({ ...options, abortSignal: signal });
      if (!result.content.some(part => part.type === "tool-call" || (part.type === "text" && part.text.trim()))) throw new EmptyAnswerError();
      succeeded(model, started, result.usage);
      return result;
    }),
    doStream: options => firstThatAnswers(options.abortSignal, (model, signal, started) =>
      startStream(model, { ...options, abortSignal: signal }, usage => succeeded(model, started, usage))),
  };

  /** Models that are ready keep the configured order, because sorting is stable. */
  function readyAt(model: ChatModel): number {
    const until = resting.get(model.modelId)?.until ?? 0;
    return until <= Date.now() ? 0 : until;
  }
}

/** Some models write a tool call in their own format instead of making it. That is no answer. */
const writtenToolCall = /<(?:arg_key|tool_call|function=|invoke )/;
const openingLength = 60;

/** Reads until the first words or tool call. Up to there a failure is invisible, so another model can take over. */
async function startStream(model: ChatModel, options: CallOptions, onEnd: (usage: Usage | undefined) => void) {
  const result = await model.doStream(options);
  const reader = result.stream.getReader();
  const held: StreamPart[] = [];
  let opening = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (value?.type === "error") throw value.error;
    if (value?.type === "text-delta") opening = (opening + value.delta).trimStart();
    if (writtenToolCall.test(opening)) throw new MisplacedToolCallError();
    const ended = done || value.type === "finish";
    if (ended && !opening) throw new EmptyAnswerError();
    if (value) held.push(value);
    if (ended || value.type === "tool-call" || opening.length >= openingLength) break;
  }
  let usage: Usage | undefined;
  const stream = new ReadableStream<StreamPart>({
    async pull(controller) {
      const { done, value } = held.length ? { done: false, value: held.shift()! } : await reader.read();
      if (value?.type === "finish") usage = value.usage;
      if (!done) return controller.enqueue(value!);
      onEnd(usage);
      controller.close();
    },
    cancel: cause => reader.cancel(cause),
  });
  return { ...result, stream };
}

/** Rejects as soon as the signal aborts, even if the work ignores it. */
function orAbort<T>(work: Promise<T>, signal: AbortSignal): Promise<T> {
  return new Promise((resolve, reject) => {
    const stop = () => reject(signal.reason as Error);
    if (signal.aborted) return stop();
    signal.addEventListener("abort", stop, { once: true });
    work.then(resolve, reject).finally(() => signal.removeEventListener("abort", stop));
  });
}

const sleep = (ms: number, signal: AbortSignal | undefined) =>
  orAbort(new Promise<void>(resolve => setTimeout(resolve, ms)), signal ?? new AbortController().signal);
