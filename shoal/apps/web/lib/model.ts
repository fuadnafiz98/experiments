/** Demo or live mode, and the OpenRouter chat models for live mode. */
import { createOpenRouter } from "@openrouter/ai-sdk-provider";
import { type Extractor, modelExtractor, ruleExtractor } from "./extract";
import { type ChatModel, fallbackModel } from "./fallback-model";

/** Free models that chose tools and answered from their results when checked in December 2026, best first. */
export const freeModels = [
  "nvidia/nemotron-3-ultra-550b-a55b:free",
  "nvidia/nemotron-3.5-super-vl:free",
  "nvidia/nemotron-3.5-lightning:free",
  "recursive/flint-v1.1:free",
  "z-ai/glm-5.3:free",
];

export type ModelConfig = { mode: "demo" } | {
  mode: "live"; apiKey: string; modelIds: string[];
  /** The longest an answer may take. */
  budgetMs: number;
  /** Answer with the scripted planner when no model does. */
  demoFallback: boolean;
};

export function modelConfig(): ModelConfig {
  const apiKey = process.env.OPENROUTER_API_KEY?.trim();
  if (!apiKey || process.env.SHOAL_MODE === "demo") return { mode: "demo" };
  const listed = (process.env.SHOAL_CHAT_MODELS || process.env.SHOAL_CHAT_MODEL || "").split(",").map(id => id.trim()).filter(Boolean);
  const seconds = Number(process.env.SHOAL_ANSWER_SECONDS);
  return {
    mode: "live", apiKey, modelIds: listed.length ? listed : freeModels,
    budgetMs: (seconds > 0 ? seconds : 120) * 1_000, demoFallback: process.env.SHOAL_DEMO_FALLBACK === "1",
  };
}

export function chatModels({ apiKey, modelIds }: Extract<ModelConfig, { mode: "live" }>): ChatModel[] {
  const provider = createOpenRouter({ apiKey, headers: { "X-OpenRouter-Title": "Shoal" } });
  return modelIds.map(id => provider.chat(id));
}

export function extractor(): Extractor {
  const config = modelConfig();
  return config.mode === "live" ? modelExtractor(fallbackModel(chatModels(config))) : ruleExtractor;
}
