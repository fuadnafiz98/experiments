import { streamText } from "ai";
import { MockLanguageModelV4 } from "ai/test";
import assert from "node:assert/strict";
import { createServer } from "node:http";
import type { AddressInfo } from "node:net";
import { mock, test } from "node:test";
import { searchesBeforeGivingUp } from "./agent/live";
import { fallbackModel } from "./fallback-model";
import { chatModels } from "./model";

test("a call after the time limit fails without leaving an unhandled rejection", async () => {
  const unhandled: unknown[] = [];
  const note = (error: unknown) => unhandled.push(error);
  process.on("unhandledRejection", note);
  try {
    const refuse = async ({ abortSignal }: { abortSignal?: AbortSignal }): Promise<never> => {
      await Promise.resolve();
      abortSignal?.throwIfAborted();
      throw new Error("The model was asked without a limit");
    };
    const model = fallbackModel([new MockLanguageModelV4({ modelId: "slow", doStream: refuse, doGenerate: refuse })]);
    const late = { prompt: [], abortSignal: AbortSignal.abort(new DOMException("Too late", "TimeoutError")) };
    await assert.rejects(async () => model.doStream(late), /Too late/);
    await assert.rejects(async () => model.doGenerate(late), /Too late/);
    await new Promise(resolve => setTimeout(resolve, 20));
  } finally {
    process.off("unhandledRejection", note);
  }
  assert.deepEqual(unhandled, []);
});

test("a time limit in the middle of an answer ends it without an unhandled rejection", async () => {
  const unhandled: unknown[] = [];
  const note = (error: unknown) => unhandled.push(error);
  process.on("unhandledRejection", note);
  const server = createServer((_, response) => {
    response.writeHead(200, { "content-type": "text/event-stream" });
    const send = () => response.write(`data: ${JSON.stringify({ id: "1", object: "chat.completion.chunk", created: 1, model: "slow", choices: [{ index: 0, delta: { role: "assistant", content: "Still thinking about the answer. " } }] })}\n\n`);
    send();
    const timer = setInterval(send, 10);
    response.on("close", () => clearInterval(timer));
  });
  await new Promise<void>(resolve => server.listen(0, "127.0.0.1", resolve));
  const parts: string[] = [];
  try {
    const { port } = server.address() as AddressInfo;
    const models = chatModels({ mode: "live", apiKey: "none", baseURL: `http://127.0.0.1:${port}/v1`, modelIds: ["slow"], budgetMs: 1_000, demoFallback: false });
    const { fullStream } = streamText({ model: searchesBeforeGivingUp(fallbackModel(models)), prompt: "Why?", maxRetries: 0, abortSignal: AbortSignal.timeout(300), onError: () => {} });
    for await (const { type } of fullStream) {
      parts.push(type);
      if (type === "abort" || type === "error") break;
    }
    await new Promise(resolve => setTimeout(resolve, 100));
  } finally {
    process.off("unhandledRejection", note);
    server.closeAllConnections();
    server.close();
  }
  assert.ok(parts.includes("text-delta") && ["abort", "error"].includes(parts.at(-1)!));
  assert.deepEqual(unhandled.map(String), []);
});

test("cancelling an answer after the time limit has cut its connection leaves no unhandled rejection", async () => {
  const unhandled: unknown[] = [];
  const note = (error: unknown) => unhandled.push(error);
  const settled = () => new Promise(resolve => setTimeout(resolve, 5));
  const chunk = (content: string) => new TextEncoder().encode(`data: ${JSON.stringify({ id: "1", object: "chat.completion.chunk", created: 1, model: "slow", choices: [{ index: 0, delta: { content }, finish_reason: null }] })}\n\n`);
  process.on("unhandledRejection", note);
  try {
    for (let unread = 0; unread < 6; unread++) {
      const limit = new AbortController();
      const cutOff = new DOMException("Too late", "TimeoutError");
      const body = new ReadableStream<Uint8Array>({
        start(controller) {
          controller.enqueue(chunk("Long enough to be passed on to the reader, which takes sixty letters. "));
          for (let sent = 0; sent < unread; sent++) controller.enqueue(chunk(`More ${sent}. `));
          limit.signal.addEventListener("abort", () => controller.error(cutOff));
        },
      });
      const fetching = mock.method(globalThis, "fetch", async () => new Response(body, { headers: { "content-type": "text/event-stream" } }));
      const models = chatModels({ mode: "live", apiKey: "none", modelIds: ["slow"], budgetMs: 1_000, demoFallback: false });
      const { stream } = await fallbackModel(models).doStream({ prompt: [{ role: "user", content: [{ type: "text", text: "Why?" }] }], abortSignal: limit.signal });
      fetching.mock.restore();
      await settled();
      limit.abort(cutOff);
      await settled();
      await stream.cancel(cutOff).catch(() => {});
      await settled();
    }
  } finally {
    process.off("unhandledRejection", note);
    mock.restoreAll();
  }
  assert.deepEqual(unhandled.map(String), []);
});
