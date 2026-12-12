import { runAgent, type RunEvent } from "../../../lib/agent";
import { availableModels } from "../../../lib/models";
import { isMounted, mountStatus } from "../../../lib/mount";
import { jsonRequest } from "../../../lib/request";
import { modes, tasks, type Mode, type TaskId } from "../../../lib/tasks";

export const runtime = "nodejs";
let active = 0;

export async function POST(request: Request) {
  const input = await jsonRequest<{ task?: unknown; mode?: unknown; model?: unknown }>(request);
  if (input instanceof Response) return input;
  const { task, mode, model } = input;
  if (typeof task !== "string" || !Object.hasOwn(tasks, task) || typeof mode !== "string" || !Object.hasOwn(modes, mode) || typeof model !== "string") {
    return Response.json({ error: "Choose a task, a mode, and a model." }, { status: 400 });
  }
  if (!(await availableModels()).some(choice => choice.id === model)) return Response.json({ error: "That model is not available." }, { status: 400 });
  if (!isMounted()) return Response.json({ error: "Mount the catalog first." }, { status: 409 });
  if (active >= 3) return Response.json({ error: "The playground is busy. Try again in a moment." }, { status: 429 });
  active++;
  const scale = mountStatus().scale ?? 1;
  const encoder = new TextEncoder();
  const controller = new AbortController();
  const abort = () => controller.abort();
  request.signal.addEventListener("abort", abort, { once: true });
  const timer = setTimeout(abort, 180_000);
  const stream = new ReadableStream<Uint8Array>({
    async start(output) {
      const emit = (event: RunEvent) => output.enqueue(encoder.encode(JSON.stringify(event) + "\n"));
      try {
        await runAgent({ task: task as TaskId, mode: mode as Mode, model, scale, signal: controller.signal, paceMs: 500, emit });
      } catch {
        if (!request.signal.aborted) emit({ type: "error", text: "The run was stopped after three minutes.", metrics: { turns: 0, toolCalls: 0, promptTokens: 0, completionTokens: 0, peakPromptTokens: 0, elapsedMs: 0, estimated: true } });
      } finally {
        active--;
        clearTimeout(timer);
        request.signal.removeEventListener("abort", abort);
        try { output.close(); } catch { /* the client left */ }
      }
    },
    cancel: abort,
  });
  return new Response(stream, { headers: { "Content-Type": "application/x-ndjson; charset=utf-8", "Cache-Control": "no-store", "X-Accel-Buffering": "no" } });
}
