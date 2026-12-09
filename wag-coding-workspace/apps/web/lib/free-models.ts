export const defaultFreeModel = "openrouter/free";

export const freeModels = {
  [defaultFreeModel]: "Automatic (free)",
  "google/gemma-4-26b-a4b-it:free": "Gemma 4 26B (free)",
  "nvidia/nemotron-3.5-lightning:free": "Nemotron Lightning (free)",
} as const;

export type FreeModel = keyof typeof freeModels;

export function isFreeModel(value: unknown): value is FreeModel {
  return typeof value === "string" && Object.hasOwn(freeModels, value);
}
