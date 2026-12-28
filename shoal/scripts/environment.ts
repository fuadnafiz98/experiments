import { existsSync } from "node:fs";
import path from "node:path";

/** Loads the settings of the web app for a script. Variables that are already set win. */
export function loadEnvironment(): void {
  const file = path.resolve(import.meta.dirname, "../apps/web/.env.local");
  if (existsSync(file)) process.loadEnvFile(file);
}
