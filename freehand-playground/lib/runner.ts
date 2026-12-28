import { existsSync } from "node:fs";
import { join } from "node:path";
import options from "../harness/options.json";

export const python = () => process.env.FREEHAND_PYTHON?.trim() || join(process.cwd(), ".venv", "bin", "python");

export function runnerStatus() {
  const ready = existsSync(/* turbopackIgnore: true */ python());
  return { ready, models: ready && process.env.FREEHAND_OPENROUTER_API_KEY?.trim() ? options.models : {} };
}

export async function discoverOllama() {
  try {
    const origin = new URL(process.env.FREEHAND_OLLAMA_URL?.trim() || "http://127.0.0.1:11434");
    if (!["http:", "https:"].includes(origin.protocol) ||
        !["127.0.0.1", "localhost", "[::1]"].includes(origin.hostname) ||
        origin.username || origin.password || origin.search || origin.hash ||
        !["/", "/v1", "/v1/"].includes(origin.pathname)) return null;

    const response = await fetch(new URL("/api/tags", origin), {
      cache: "no-store", redirect: "error", signal: AbortSignal.timeout(1500),
    });
    if (!response.ok) return null;
    const catalog = await response.json() as { models?: { name?: unknown; remote_host?: unknown }[] };
    if (!Array.isArray(catalog?.models)) return null;
    const models = catalog.models.flatMap(entry =>
      typeof entry?.name === "string" && /^[a-z0-9][a-z0-9._:/-]{0,255}$/i.test(entry.name) &&
      !entry.remote_host && !entry.name.endsWith(":cloud") ? [entry.name] : []);
    return { apiBase: new URL("/v1", origin).href, models: [...new Set(models)].sort() };
  } catch {
    return null;
  }
}
