import { getEncoding, type Tiktoken } from "js-tiktoken";

let encoder: Tiktoken | undefined;

/** Estimate tokens with the o200k_base encoding. Live runs report the provider's own counts. */
export function countTokens(text: string) {
  encoder ??= getEncoding("o200k_base");
  return encoder.encode(text).length;
}

export function countJson(value: unknown) {
  return countTokens(JSON.stringify(value));
}
