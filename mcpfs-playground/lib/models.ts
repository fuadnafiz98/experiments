import type { FunctionTool } from "./catalog";

export type ToolCall = { id: string; name: string; arguments: string };
export type Message =
  | { role: "system" | "user"; content: string }
  | { role: "assistant"; content: string; tool_calls?: ToolCall[] }
  | { role: "tool"; content: string; tool_call_id: string; name: string };
export type Reply = { content: string; toolCalls: ToolCall[]; promptTokens?: number; completionTokens?: number };
export type ModelChoice = { id: string; label: string; provider: "offline" | "openrouter" | "ollama" };

/** Free OpenRouter models with tool calling. Set OPENROUTER_MODELS to a comma-separated list to change them. */
const defaultOpenRouter = ["openrouter/free", "google/gemma-4-26b-a4b-it:free", "nvidia/nemotron-3.5-lightning:free"];

export function openRouterModels(): string[] {
  if (!process.env.OPENROUTER_API_KEY?.trim()) return [];
  const configured = process.env.OPENROUTER_MODELS?.split(",").map(model => model.trim()).filter(Boolean);
  return configured?.length ? configured : defaultOpenRouter;
}

export function ollamaOrigin() {
  const origin = new URL(process.env.OLLAMA_URL?.trim() || "http://127.0.0.1:11434");
  if (!["http:", "https:"].includes(origin.protocol)) throw new Error("OLLAMA_URL must be an http or https URL.");
  return origin.origin;
}

export const ollamaContext = () => Number(process.env.OLLAMA_NUM_CTX) || 32768;

export async function ollamaModels(): Promise<string[]> {
  try {
    const response = await fetch(new URL("/api/tags", ollamaOrigin()), { cache: "no-store", signal: AbortSignal.timeout(1500) });
    if (!response.ok) return [];
    const catalog = await response.json() as { models?: { name?: unknown }[] };
    return (catalog.models ?? []).flatMap(model => typeof model.name === "string" ? [model.name] : []).sort();
  } catch {
    return [];
  }
}

export async function availableModels(): Promise<ModelChoice[]> {
  return [
    { id: "offline", label: "Offline example", provider: "offline" },
    ...openRouterModels().map(id => ({ id: `openrouter:${id}`, label: id, provider: "openrouter" as const })),
    ...(await ollamaModels()).map(id => ({ id: `ollama:${id}`, label: id, provider: "ollama" as const })),
  ];
}

export async function chat(model: string, messages: Message[], tools: FunctionTool[], signal?: AbortSignal): Promise<Reply> {
  if (model.startsWith("openrouter:")) return openRouter(model.slice("openrouter:".length), messages, tools, signal);
  if (model.startsWith("ollama:")) return ollama(model.slice("ollama:".length), messages, tools, signal);
  throw new Error(`Unknown model ${model}.`);
}

async function openRouter(model: string, messages: Message[], tools: FunctionTool[], signal?: AbortSignal): Promise<Reply> {
  const key = process.env.OPENROUTER_API_KEY?.trim();
  if (!key) throw new Error("Set OPENROUTER_API_KEY to use OpenRouter.");
  const base = process.env.OPENROUTER_BASE_URL?.trim() || "https://openrouter.ai/api/v1";
  const response = await fetch(`${base}/chat/completions`, {
    method: "POST",
    headers: { Authorization: `Bearer ${key}`, "Content-Type": "application/json", "X-Title": "mcpfs playground" },
    body: JSON.stringify({ model, messages, tools, tool_choice: "auto", max_tokens: 1200, temperature: 0 }),
    signal,
  });
  const text = await response.text();
  if (!response.ok) throw new Error(`OpenRouter returned ${response.status}: ${summarize(text)}`);
  const body = JSON.parse(text) as {
    error?: { message?: string };
    choices?: { message?: { content?: string | null; tool_calls?: { id: string; function: { name: string; arguments: string } }[] } }[];
    usage?: { prompt_tokens?: number; completion_tokens?: number };
  };
  if (body.error) throw new Error(`OpenRouter: ${body.error.message ?? "request failed"}`);
  const message = body.choices?.[0]?.message;
  if (!message) throw new Error("OpenRouter returned no message.");
  return {
    content: message.content ?? "",
    toolCalls: (message.tool_calls ?? []).map(call => ({ id: call.id, name: call.function.name, arguments: call.function.arguments || "{}" })),
    promptTokens: body.usage?.prompt_tokens,
    completionTokens: body.usage?.completion_tokens,
  };
}

/** Ollama's native API, so the run can set num_ctx and read prompt_eval_count. */
async function ollama(model: string, messages: Message[], tools: FunctionTool[], signal?: AbortSignal): Promise<Reply> {
  const response = await fetch(new URL("/api/chat", ollamaOrigin()), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      model, stream: false, tools,
      options: { num_ctx: ollamaContext(), temperature: 0 },
      messages: messages.map(message => {
        if (message.role === "tool") return { role: "tool", content: message.content, tool_name: message.name };
        if (message.role === "assistant" && message.tool_calls?.length) {
          return { role: "assistant", content: message.content, tool_calls: message.tool_calls.map(call => ({ function: { name: call.name, arguments: parseArguments(call.arguments) } })) };
        }
        return { role: message.role, content: message.content };
      }),
    }),
    signal,
  });
  const text = await response.text();
  if (!response.ok) throw new Error(`Ollama returned ${response.status}: ${summarize(text)}`);
  const body = JSON.parse(text) as {
    message?: { content?: string; tool_calls?: { function: { name: string; arguments: unknown } }[] };
    prompt_eval_count?: number; eval_count?: number;
  };
  return {
    content: body.message?.content ?? "",
    toolCalls: (body.message?.tool_calls ?? []).map((call, index) => ({
      id: `ollama-${Date.now()}-${index}`,
      name: call.function.name,
      arguments: typeof call.function.arguments === "string" ? call.function.arguments : JSON.stringify(call.function.arguments ?? {}),
    })),
    promptTokens: body.prompt_eval_count,
    completionTokens: body.eval_count,
  };
}

export function parseArguments(text: string): Record<string, unknown> {
  try {
    const value = JSON.parse(text || "{}");
    return value && typeof value === "object" && !Array.isArray(value) ? value : {};
  } catch {
    return {};
  }
}

function summarize(text: string) {
  try {
    const body = JSON.parse(text);
    return String(body?.error?.message ?? body?.error ?? text).slice(0, 400);
  } catch {
    return text.slice(0, 400);
  }
}
