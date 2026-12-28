import { createOpenRouter } from "@openrouter/ai-sdk-provider";
import { type Extractor, modelExtractor, ruleExtractor } from "./extract";
import { type ChatModel, fallbackModel } from "./fallback-model";

/** Free models that can choose tools and answer from their results, best first. */
export const freeModels = [
  "nvidia/nemotron-3-ultra-550b-a55b:free",
  "nvidia/nemotron-3.5-super-vl:free",
  "nvidia/nemotron-3.5-lightning:free",
  "recursive/flint-v1.1:free",
  "z-ai/glm-5.3:free",
];

export type ModelConfig = { mode: "demo" } | {
  mode: "live"; apiKey: string; modelIds: string[];
  baseURL?: string;
  budgetMs: number;
  demoFallback: boolean;
};

/** SHOAL_CHAT_URL names an OpenAI-compatible server, up to `/v1`, that is asked instead of OpenRouter and never gets its key. */
export function modelConfig(): ModelConfig {
  const baseURL = process.env.SHOAL_CHAT_URL?.trim().replace(/\/+$/, "") || undefined;
  const apiKey = baseURL ? process.env.SHOAL_CHAT_KEY?.trim() || "none" : process.env.OPENROUTER_API_KEY?.trim();
  if (!apiKey || process.env.SHOAL_MODE === "demo") return { mode: "demo" };
  const listed = (process.env.SHOAL_CHAT_MODELS || process.env.SHOAL_CHAT_MODEL || "").split(",").map(id => id.trim()).filter(Boolean);
  if (baseURL && !listed.length) throw new Error("SHOAL_CHAT_URL needs SHOAL_CHAT_MODELS as well.");
  const seconds = Number(process.env.SHOAL_ANSWER_SECONDS);
  return {
    mode: "live", apiKey, baseURL, modelIds: listed.length ? listed : freeModels,
    budgetMs: (seconds > 0 ? seconds : 120) * 1_000, demoFallback: process.env.SHOAL_DEMO_FALLBACK === "1",
  };
}

export function chatModels({ apiKey, baseURL, modelIds }: Extract<ModelConfig, { mode: "live" }>): ChatModel[] {
  const provider = createOpenRouter({ apiKey, ...(baseURL ? { baseURL } : {}), headers: { "X-OpenRouter-Title": "Shoal" } });
  return modelIds.map(id => provider.chat(id));
}

export function extractor(): Extractor {
  const config = modelConfig();
  return config.mode === "live" ? modelExtractor(fallbackModel(chatModels(config))) : ruleExtractor;
}
