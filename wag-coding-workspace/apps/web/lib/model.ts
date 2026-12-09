import { createOpenRouter } from "@openrouter/ai-sdk-provider";
import { defaultFreeModel, isFreeModel } from "./free-models";

export function modelConfig(requestedModel?: string) {
  const apiKey = process.env.OPENROUTER_API_KEY?.trim();
  if (!apiKey || process.env.WORKSPACE_MODE === "demo") {
    return { mode: "demo" } as const;
  }
  const configuredModel = process.env.WORKSPACE_MODEL?.trim();
  const modelId = isFreeModel(requestedModel) ? requestedModel
    : isFreeModel(configuredModel) ? configuredModel
    : defaultFreeModel;
  return { mode: "live", apiKey, modelId } as const;
}

export function openRouterModel(config: Extract<ReturnType<typeof modelConfig>, { mode: "live" }>) {
  const provider = createOpenRouter({ apiKey: config.apiKey, headers: { "X-OpenRouter-Title": "WAG Coding Workspace" } });
  return provider.chat(config.modelId, {
    provider: {
      require_parameters: true,
      max_price: { prompt: "0", completion: "0", request: "0" },
    },
  });
}
