/** Where the Reef that Shoal starts, tests with and backs up is on this machine. */
import { existsSync } from "node:fs";
import path from "node:path";

/** Scripts run in the root of Shoal and the web app in apps/web, so the repository's own Reef is one or three folders up. */
const besideShoal = () => [path.resolve("../reef"), path.resolve("../../../reef"), ...(import.meta.dirname ? [path.resolve(import.meta.dirname, "../../../../reef")] : [])];

/** The folder that has the Python package `reef` in it. SHOAL_REEF_DIR names another than the repository's. Null when there is none. */
export function reefFolder(): string | null {
  const chosen = process.env.SHOAL_REEF_DIR?.trim();
  return (chosen ? [path.resolve(chosen)] : besideShoal()).find(folder => existsSync(path.join(folder, "reef", "api.py"))) ?? null;
}

/** REEF_PYTHON, the virtual environment of that Reef, or whatever Python there is. */
export function reefPython(folder: string): string {
  const virtual = path.join(folder, ".venv", "bin", "python");
  return process.env.REEF_PYTHON?.trim() || (existsSync(virtual) ? virtual : "python3");
}

/** Whether that Reef has a command, for example `chunkstore`. */
export const hasReefCommand = (folder: string, name: string): boolean => existsSync(path.join(folder, "reef", `${name}.py`));
