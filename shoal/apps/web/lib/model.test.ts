import assert from "node:assert/strict";
import { createServer } from "node:http";
import type { AddressInfo } from "node:net";
import { afterEach, test } from "node:test";
import { chatModels, freeModels, modelConfig } from "./model";

const names = ["OPENROUTER_API_KEY", "SHOAL_MODE", "SHOAL_CHAT_URL", "SHOAL_CHAT_KEY", "SHOAL_CHAT_MODELS", "SHOAL_CHAT_MODEL"] as const;
const before = Object.fromEntries(names.map(name => [name, process.env[name]]));
const settings = (values: Partial<Record<(typeof names)[number], string>>) => {
  for (const name of names) delete process.env[name];
  Object.assign(process.env, values);
};
afterEach(() => settings(Object.fromEntries(Object.entries(before).filter(([, value]) => value !== undefined))));

test("without a key or an address the agent is scripted", () => {
  settings({});
  assert.deepEqual(modelConfig(), { mode: "demo" });
  settings({ SHOAL_CHAT_URL: "http://127.0.0.1:1/v1", SHOAL_CHAT_MODELS: "small", SHOAL_MODE: "demo" });
  assert.deepEqual(modelConfig(), { mode: "demo" });
});

test("a key alone asks the free models of OpenRouter", () => {
  settings({ OPENROUTER_API_KEY: "secret" });
  const config = modelConfig();
  assert.ok(config.mode === "live");
  assert.equal(config.baseURL, undefined);
  assert.deepEqual(config.modelIds, freeModels);
});

test("an address needs the names of its models", () => {
  settings({ SHOAL_CHAT_URL: "http://127.0.0.1:1/v1" });
  assert.throws(modelConfig, /SHOAL_CHAT_MODELS/);
});

test("another server gets the request and its own key, never the one for OpenRouter", async () => {
  const received: { url?: string; authorization?: string; model?: string }[] = [];
  const server = createServer(async (request, response) => {
    const chunks: Buffer[] = [];
    for await (const chunk of request) chunks.push(chunk as Buffer);
    received.push({ url: request.url, authorization: request.headers.authorization, model: JSON.parse(Buffer.concat(chunks).toString()).model });
    response.writeHead(200, { "content-type": "application/json" }).end(JSON.stringify({
      id: "1", object: "chat.completion", created: 1, model: "small",
      choices: [{ index: 0, finish_reason: "stop", message: { role: "assistant", content: "Hello" } }],
      usage: { prompt_tokens: 1, completion_tokens: 1, total_tokens: 2 },
    }));
  });
  await new Promise<void>(resolve => server.listen(0, "127.0.0.1", resolve));
  try {
    for (const SHOAL_CHAT_KEY of ["", "local"]) {
      settings({ OPENROUTER_API_KEY: "secret", SHOAL_CHAT_URL: `http://127.0.0.1:${(server.address() as AddressInfo).port}/v1/`, SHOAL_CHAT_MODELS: "small", SHOAL_CHAT_KEY });
      const config = modelConfig();
      assert.ok(config.mode === "live");
      const [model] = chatModels(config);
      const { content } = await model!.doGenerate({ prompt: [{ role: "user", content: [{ type: "text", text: "Hi" }] }] });
      assert.ok(content.some(part => part.type === "text" && part.text === "Hello"));
    }
  } finally {
    server.close();
  }
  assert.deepEqual(received, ["none", "local"].map(key => ({ url: "/v1/chat/completions", authorization: `Bearer ${key}`, model: "small" })));
});
