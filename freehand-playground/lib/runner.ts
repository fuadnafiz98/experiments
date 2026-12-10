import { existsSync } from "node:fs";
import { join } from "node:path";
import options from "../harness/options.json";

export const python = () => process.env.FREEHAND_PYTHON?.trim() || join(process.cwd(), ".venv", "bin", "python");

export function runnerStatus() {
  const ready = existsSync(/* turbopackIgnore: true */ python());
  return { ready, models: ready && process.env.FREEHAND_OPENROUTER_API_KEY?.trim() ? options.models : {} };
}
