// A deterministic stand-in model. It plays the script named in the latest
// user message, so every session is independent of the others and both
// frameworks play exactly the same steps. The Python twin is
// bench/compare/eve-python/directive_model.py; keep them in step.
//
// A user message "bench {json}" sets the script for its turn:
//   tools     how many tool steps to run before answering (default 1)
//   tool      which tool to call: "get_weather" or "approve_action"
//   tokens    how many text tokens the answer has (default 8)
//   delay_ms  pause after each text token (default 0)
// Each model call counts the tool results after that user message: while
// fewer than `tools`, it asks for one more tool call; then it streams the
// answer as `tokens` deltas.

interface Directive {
  readonly tools: number;
  readonly tool: string;
  readonly tokens: number;
  readonly delay_ms: number;
}

const DEFAULTS: Directive = { tools: 1, tool: "get_weather", tokens: 8, delay_ms: 0 };

function textOf(content: unknown): string {
  if (typeof content === "string") return content;
  if (!Array.isArray(content)) return "";
  return content
    .map((part: any) => (part && part.type === "text" ? String(part.text) : ""))
    .join("");
}

export function planStep(prompt: readonly any[]): { directive: Directive; done: number } {
  let last = -1;
  let directive = DEFAULTS;
  for (let i = prompt.length - 1; i >= 0; i--) {
    const m = prompt[i];
    if (m.role !== "user") continue;
    const text = textOf(m.content);
    const at = text.indexOf("bench {");
    if (at < 0) continue;
    last = i;
    try {
      const end = text.indexOf("}", at);
      directive = { ...DEFAULTS, ...JSON.parse(text.slice(at + 6, end + 1)) };
    } catch {
      directive = DEFAULTS;
    }
    break;
  }
  let done = 0;
  for (let i = last + 1; i < prompt.length; i++) {
    const m = prompt[i];
    if (m.role !== "tool" || !Array.isArray(m.content)) continue;
    for (const part of m.content) if (part?.type === "tool-result") done++;
  }
  return { directive, done };
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
const usage = {
  inputTokens: { total: 10, noCache: 10, cacheRead: 0, cacheWrite: 0 },
  outputTokens: { total: 5, text: 5, reasoning: 0 },
};
let callSeq = 0;

export function directiveModel(): any {
  return {
    specificationVersion: "v4",
    provider: "bench",
    modelId: "directive",
    supportedUrls: {},
    async doGenerate() {
      throw new Error("the benchmark model only streams");
    },
    async doStream(options: { prompt: any[]; abortSignal?: AbortSignal }) {
      const { directive, done } = planStep(options.prompt);
      const signal = options.abortSignal;
      // Pull-based, like a provider's HTTP body: the next chunk is produced
      // only when eve reads, and cancelling the stream stops it.
      const chunks: (() => Promise<any> | any)[] = [() => ({ type: "stream-start", warnings: [] })];
      if (done < directive.tools) {
        const id = `call_${process.pid}_${++callSeq}`;
        const input = JSON.stringify({ city: "Oslo" });
        chunks.push(
          () => ({ type: "tool-input-start", id, toolName: directive.tool }),
          () => ({ type: "tool-input-delta", id, delta: input }),
          () => ({ type: "tool-input-end", id }),
          () => ({ type: "tool-call", toolCallId: id, toolName: directive.tool, input }),
          () => ({ type: "finish", usage, finishReason: { unified: "tool-calls", raw: "tool_calls" } }),
        );
      } else {
        chunks.push(() => ({ type: "text-start", id: "t0" }));
        for (let i = 0; i < directive.tokens; i++) {
          chunks.push(async () => {
            // The pause comes after each token, as in the Python twin.
            if (i > 0 && directive.delay_ms > 0) await sleep(directive.delay_ms);
            return { type: "text-delta", id: "t0", delta: i === 0 ? "w0" : ` w${i}` };
          });
        }
        chunks.push(async () => {
          if (directive.tokens > 0 && directive.delay_ms > 0) await sleep(directive.delay_ms);
          return { type: "text-end", id: "t0" };
        });
        chunks.push(() => ({ type: "finish", usage, finishReason: { unified: "stop", raw: "stop" } }));
      }
      let next = 0;
      const stream = new ReadableStream({
        async pull(controller) {
          if (signal?.aborted) {
            controller.error(signal.reason ?? new Error("aborted"));
            return;
          }
          if (next >= chunks.length) {
            controller.close();
            return;
          }
          controller.enqueue(await chunks[next++]());
        },
      }, { highWaterMark: 0 });
      return { stream };
    },
  };
}
