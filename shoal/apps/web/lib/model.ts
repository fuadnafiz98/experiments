/** Demo or live mode, and the OpenRouter chat model for live mode. */
import { createOpenRouter } from "@openrouter/ai-sdk-provider";
import type { LanguageModel } from "ai";
import { type Extractor, modelExtractor, ruleExtractor } from "./extract";

export type ModelConfig = { mode: "demo" } | { mode: "live"; apiKey: string; modelId: string };

export function modelConfig(): ModelConfig {
  const apiKey = process.env.OPENROUTER_API_KEY?.trim();
  if (!apiKey || process.env.SHOAL_MODE === "demo") return { mode: "demo" };
  return { mode: "live", apiKey, modelId: process.env.SHOAL_CHAT_MODEL?.trim() || "openai/gpt-4.1-mini" };
}

export const chatModel = ({ apiKey, modelId }: Extract<ModelConfig, { mode: "live" }>): LanguageModel =>
  createOpenRouter({ apiKey, headers: { "X-OpenRouter-Title": "Shoal" } }).chat(modelId);

export function extractor(): Extractor {
  const config = modelConfig();
  return config.mode === "live" ? modelExtractor(chatModel(config)) : ruleExtractor;
}
