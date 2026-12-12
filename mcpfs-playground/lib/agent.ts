import { asFunction, catalogTools, searchTools, type CatalogTool, type FunctionTool } from "./catalog";
import { chat, ollamaContext, parseArguments, type Message, type ToolCall } from "./models";
import { mountPoint } from "./paths";
import { clip, runMountedTool, runShell } from "./shell";
import { isCorrect, tasks, type Mode, type TaskId } from "./tasks";
import { countJson } from "./tokens";

export type RunEvent =
  | { type: "start"; mode: Mode; model: string; toolCount: number; fixedTokens: number }
  | { type: "turn"; turn: number; promptTokens: number; completionTokens: number; estimated: boolean; context: ContextParts }
  | { type: "call"; name: string; input: string }
  | { type: "result"; output: string; ok: boolean }
  | { type: "warning"; text: string }
  | { type: "finish"; answer: string; correct: boolean; expected: string[]; metrics: Metrics }
  | { type: "error"; text: string; metrics: Metrics };

/** What one request's input is made of, estimated with o200k_base. Live runs also report the provider's own total. */
export type ContextParts = { tools: number; instructions: number; conversation: number };

export type Metrics = { turns: number; toolCalls: number; promptTokens: number; completionTokens: number; peakPromptTokens: number; elapsedMs: number; estimated: boolean };

const maxTurns = 12;

const shellTool: FunctionTool = {
  type: "function",
  function: {
    name: "shell",
    description: "Run one command in the mounted MCP catalog. Available: ls, cat, head, tail, grep, wc, sort, cut, jq, getfattr, search, and tools/<name>. Pipes work; redirection does not.",
    parameters: { type: "object", properties: { command: { type: "string", description: "The command, for example: search --tools invoice" } }, required: ["command"] },
  },
};

const metaTools: FunctionTool[] = [
  {
    type: "function",
    function: {
      name: "search_tools",
      description: "Search the tool catalog by keywords. Returns up to 8 tools with their names, descriptions, and input schemas.",
      parameters: { type: "object", properties: { query: { type: "string", description: "Keywords, for example: list invoices" } }, required: ["query"] },
    },
  },
  {
    type: "function",
    function: {
      name: "call_tool",
      description: "Call a tool found with search_tools.",
      parameters: {
        type: "object",
        properties: { name: { type: "string", description: "The tool name from search_tools." }, arguments: { type: "object", description: "Arguments that match the tool's input schema." } },
        required: ["name", "arguments"],
      },
    },
  },
];

export function systemPrompt(mode: Mode, toolCount: number) {
  const common = "You answer questions about business systems by calling tools. Be brief. When you have the answer, reply with it in plain text and stop calling tools.";
  if (mode === "mcpfs") return `${common}

${toolCount.toLocaleString("en-US")} MCP tools from many services are mounted as a read-only filesystem, which is your working directory. Use the shell tool:
- search TEXT finds tools, resources, and skills by name or description. search --tools TEXT finds tools only.
- tools/NAME --help shows a tool's options. Tools with the same name on several servers are tools/SERVER:NAME. Each server also has its own folder, so SERVER/tools/NAME always works.
- tools/NAME --option value runs a tool and prints JSON. jq can filter it.
- skills/SERVICE/SKILL.md and resources/docs/SERVICE/*.md describe each service.`;
  if (mode === "search") return `${common}

${toolCount.toLocaleString("en-US")} tools are available through search_tools and call_tool. Search first, then call a tool with arguments that match its schema.`;
  return `${common} Tool names have the form SERVICE__TOOL.`;
}

type Setup = { tools: FunctionTool[]; catalog: CatalogTool[]; fixedTokens: number; toolTokens: number };
const setups = new Map<string, Promise<Setup>>();

function setup(mode: Mode, scale: number) {
  const key = `${mode}:${scale}`;
  let result = setups.get(key);
  if (!result) {
    result = (async () => {
      const catalog = await catalogTools(scale);
      const tools = mode === "mcpfs" ? [shellTool] : mode === "search" ? metaTools : catalog.map(asFunction);
      const toolTokens = countJson(tools);
      return { tools, catalog, toolTokens, fixedTokens: toolTokens + countJson(systemPrompt(mode, catalog.length)) };
    })();
    setups.set(key, result);
    result.catch(() => setups.delete(key));
  }
  return result;
}

export async function fixedContext(mode: Mode, scale: number) {
  const { fixedTokens, catalog } = await setup(mode, scale);
  return { fixedTokens, toolCount: catalog.length, servers: new Set(catalog.map(tool => tool.server)).size };
}

/** paceMs spaces out offline turns so a viewer can watch the context grow. */
export async function runAgent(options: { task: TaskId; mode: Mode; model: string; scale: number; signal?: AbortSignal; paceMs?: number; emit: (event: RunEvent) => void }) {
  const { mode, model, scale, signal, emit } = options;
  const task = tasks[options.task];
  const { tools, catalog, fixedTokens, toolTokens } = await setup(mode, scale);
  const byName = new Map(catalog.map(tool => [tool.functionName, tool]));
  const offline = model === "offline";
  const started = Date.now();
  const metrics: Metrics = { turns: 0, toolCalls: 0, promptTokens: 0, completionTokens: 0, peakPromptTokens: 0, elapsedMs: 0, estimated: offline };
  const messages: Message[] = [{ role: "system", content: systemPrompt(mode, catalog.length) }, { role: "user", content: task.prompt }];
  const outputs: string[] = [];
  const done = () => ({ ...metrics, elapsedMs: Date.now() - started });

  emit({ type: "start", mode, model, toolCount: catalog.length, fixedTokens });
  if (model.startsWith("ollama:") && fixedTokens > ollamaContext()) {
    emit({ type: "warning", text: `The tool list alone is about ${fixedTokens.toLocaleString("en-US")} tokens, more than Ollama's num_ctx of ${ollamaContext().toLocaleString("en-US")}. Ollama truncates the prompt, so the model cannot see every tool.` });
  }

  try {
    for (let turn = 1; turn <= maxTurns; turn++) {
      signal?.throwIfAborted();
      if (offline && options.paceMs && turn > 1) await new Promise(resolve => setTimeout(resolve, options.paceMs));
      const context: ContextParts = {
        tools: toolTokens,
        instructions: countJson(messages.slice(0, 2)),
        conversation: messages.length > 2 ? countJson(messages.slice(2)) : 0,
      };
      const estimate = context.tools + context.instructions + context.conversation;
      let content = "";
      let calls: ToolCall[] = [];
      let completion = 0;
      let prompt = estimate;
      if (offline) {
        const action = task.offline[mode](outputs);
        if ("answer" in action) content = action.answer;
        else calls = [{ id: `call-${turn}`, name: action.tool, arguments: JSON.stringify(action.input) }];
        completion = countJson(calls.length ? calls : content);
      } else {
        const reply = await chat(model, messages, tools, signal);
        content = reply.content;
        calls = reply.toolCalls;
        prompt = reply.promptTokens ?? estimate;
        completion = reply.completionTokens ?? countJson(calls.length ? calls : content);
        if (reply.promptTokens === undefined) metrics.estimated = true;
      }
      metrics.turns = turn;
      metrics.promptTokens += prompt;
      metrics.completionTokens += completion;
      metrics.peakPromptTokens = Math.max(metrics.peakPromptTokens, prompt);
      emit({ type: "turn", turn, promptTokens: prompt, completionTokens: completion, estimated: offline || metrics.estimated, context });

      if (!calls.length) {
        const correct = isCorrect(task, content);
        emit({ type: "finish", answer: content, correct, expected: task.expected, metrics: done() });
        return;
      }
      messages.push({ role: "assistant", content, tool_calls: calls });
      for (const call of calls) {
        metrics.toolCalls++;
        const input = parseArguments(call.arguments);
        emit({ type: "call", name: call.name, input: call.name === "shell" ? String(input.command ?? "") : JSON.stringify(input) });
        const { output, ok } = await execute(mode, call.name, input, catalog, byName);
        outputs.push(output);
        emit({ type: "result", output, ok });
        messages.push({ role: "tool", tool_call_id: call.id, name: call.name, content: output });
      }
    }
    emit({ type: "error", text: `The model did not answer within ${maxTurns} turns.`, metrics: done() });
  } catch (problem) {
    if (signal?.aborted) throw problem;
    emit({ type: "error", text: problem instanceof Error ? problem.message : String(problem), metrics: done() });
  }
}

async function execute(mode: Mode, name: string, input: Record<string, unknown>, catalog: CatalogTool[], byName: Map<string, CatalogTool>) {
  if (mode === "mcpfs") {
    if (name !== "shell") return { output: `Unknown tool ${name}. Use shell.`, ok: false };
    const { output, exitCode } = await runShell(String(input.command ?? ""), mountPoint);
    return { output: output || "(no output)", ok: exitCode === 0 };
  }
  if (mode === "search" && name === "search_tools") {
    const found = searchTools(catalog, String(input.query ?? ""));
    const output = found.length ? JSON.stringify(found.map(tool => ({ name: tool.functionName, description: tool.description, inputSchema: tool.inputSchema }))) : "No tools matched. Try other keywords.";
    return { output: clip(output, 12000), ok: true };
  }
  const target = mode === "search" && name === "call_tool" ? String(input.name ?? "") : name;
  const args = mode === "search" && name === "call_tool" ? input.arguments ?? {} : input;
  const tool = byName.get(target);
  if (!tool) return { output: `Unknown tool ${target}.`, ok: false };
  const { output, exitCode } = await runMountedTool(tool.server, tool.name, args);
  return { output, ok: exitCode === 0 };
}
