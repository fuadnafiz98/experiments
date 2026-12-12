import assert from "node:assert/strict";
import { createServer, type IncomingMessage } from "node:http";
import { after, before, test } from "node:test";
import { runAgent, type RunEvent } from "../lib/agent";
import { catalogTools, searchTools } from "../lib/catalog";
import { isMounted, startMount, stopMount } from "../lib/mount";
import { checkCommand, runShell } from "../lib/shell";
import { tasks, type Mode } from "../lib/tasks";

let mountedHere = false;
before(async () => {
  if (!isMounted()) { await startMount(1); mountedHere = true; }
});
after(async () => { if (mountedHere) await stopMount(); });

test("the shell allows reading the mount and running tools", () => {
  assert.equal(checkCommand("search --tools invoice"), null);
  assert.equal(checkCommand("tools/list_invoices --status open | jq .total"), null);
  assert.equal(checkCommand("tools/identity:list_users --limit 2"), null);
  assert.equal(checkCommand("payments/tools/get_invoice --id inv_9002"), null);
});

test("the shell rejects writes, lists, substitution and escapes", () => {
  for (const command of ["rm -rf .", "ls > out", "ls; id", "echo $(id)", "cat /etc/passwd", "cat ../x", "find . -delete", "ls && id", "bash -c id"]) {
    assert.notEqual(checkCommand(command), null, command);
  }
});

test("mounted tools return the seeded records", async () => {
  const { output, exitCode } = await runShell("tools/list_invoices --customer cus_0420 --status open | jq -c '[.items[].id]'");
  assert.equal(exitCode, 0);
  assert.equal(output.trim(), '["inv_9001","inv_9002"]');
});

test("the catalog has thousands of tools and tool search finds them", async () => {
  const tools = await catalogTools(1);
  assert.equal(tools.length, 1853);
  assert.ok(searchTools(tools, "list invoices").some(tool => tool.functionName === "payments__list_invoices"));
});

for (const task of Object.keys(tasks) as (keyof typeof tasks)[]) {
  test(`the offline example answers ${task} correctly in every mode`, async () => {
    const tokens: Partial<Record<Mode, number>> = {};
    for (const mode of ["mcpfs", "search", "gateway"] as Mode[]) {
      const events: RunEvent[] = [];
      await runAgent({ task, mode, model: "offline", scale: 1, emit: event => events.push(event) });
      const finish = events.find(event => event.type === "finish");
      assert.ok(finish && finish.type === "finish", JSON.stringify(events.filter(event => event.type === "error")));
      assert.ok(finish.correct, finish.answer);
      tokens[mode] = finish.metrics.promptTokens;
    }
    assert.ok(tokens.mcpfs! * 50 < tokens.gateway!);
  });
}

async function readBody(request: IncomingMessage) {
  let text = "";
  for await (const chunk of request) text += chunk;
  return JSON.parse(text);
}

test("OpenRouter requests send tools and tool results in OpenAI format", async () => {
  const bodies: any[] = [];
  const server = createServer(async (request, response) => {
    const body = await readBody(request);
    bodies.push({ body, auth: request.headers.authorization });
    const first = bodies.length === 1;
    response.setHeader("content-type", "application/json");
    response.end(JSON.stringify({
      choices: [{ message: first
        ? { content: null, tool_calls: [{ id: "c1", type: "function", function: { name: "shell", arguments: JSON.stringify({ command: "tools/list_invoices --customer cus_0420 --status open" }) } }] }
        : { content: "The largest is inv_9002 at $4,820.00." } }],
      usage: { prompt_tokens: first ? 400 : 900, completion_tokens: 20 },
    }));
  });
  await new Promise<void>(resolve => server.listen(0, "127.0.0.1", resolve));
  const { port } = server.address() as { port: number };
  process.env.OPENROUTER_API_KEY = "test-key";
  process.env.OPENROUTER_BASE_URL = `http://127.0.0.1:${port}`;
  try {
    const events: RunEvent[] = [];
    await runAgent({ task: "invoice", mode: "mcpfs", model: "openrouter:test/model", scale: 1, emit: event => events.push(event) });
    const finish = events.find(event => event.type === "finish");
    assert.ok(finish?.type === "finish" && finish.correct);
    assert.equal(finish.metrics.promptTokens, 1300);
    assert.equal(bodies[0].auth, "Bearer test-key");
    assert.equal(bodies[0].body.model, "test/model");
    assert.equal(bodies[0].body.tools[0].function.name, "shell");
    const toolMessage = bodies[1].body.messages.at(-1);
    assert.equal(toolMessage.role, "tool");
    assert.equal(toolMessage.tool_call_id, "c1");
    assert.match(toolMessage.content, /inv_9002/);
  } finally {
    server.close();
    delete process.env.OPENROUTER_API_KEY;
    delete process.env.OPENROUTER_BASE_URL;
  }
});

test("Ollama requests use the native chat API with num_ctx and warn when the tool list cannot fit", async () => {
  const bodies: any[] = [];
  const server = createServer(async (request, response) => {
    response.setHeader("content-type", "application/json");
    if (request.url === "/api/tags") return response.end(JSON.stringify({ models: [{ name: "qwen3:8b" }] }));
    const body = await readBody(request);
    bodies.push(body);
    response.end(JSON.stringify(bodies.length === 1
      ? { message: { content: "", tool_calls: [{ function: { name: "deployments__list_deployments", arguments: { service: "checkout", environment: "production", status: "failed", limit: 100 } } }] }, prompt_eval_count: 32768, eval_count: 30 }
      : { message: { content: "4 deployments failed." }, prompt_eval_count: 32768, eval_count: 8 }));
  });
  await new Promise<void>(resolve => server.listen(0, "127.0.0.1", resolve));
  const { port } = server.address() as { port: number };
  process.env.OLLAMA_URL = `http://127.0.0.1:${port}`;
  try {
    const events: RunEvent[] = [];
    await runAgent({ task: "deployments", mode: "gateway", model: "ollama:qwen3:8b", scale: 1, emit: event => events.push(event) });
    assert.ok(events.some(event => event.type === "warning"));
    const finish = events.find(event => event.type === "finish");
    assert.ok(finish?.type === "finish" && finish.correct);
    assert.equal(bodies[0].options.num_ctx, 32768);
    assert.equal(bodies[0].tools.length, 1853);
    const toolMessage = bodies[1].messages.at(-1);
    assert.equal(toolMessage.role, "tool");
    assert.equal(toolMessage.tool_name, "deployments__list_deployments");
    assert.equal(typeof bodies[1].messages.at(-2).tool_calls[0].function.arguments, "object");
  } finally {
    server.close();
    delete process.env.OLLAMA_URL;
  }
});
