import { existsSync } from "node:fs";
import path from "node:path";

const besideShoal = () => [path.resolve("../reef"), path.resolve("../../../reef"), ...(import.meta.dirname ? [path.resolve(import.meta.dirname, "../../../../reef")] : [])];

/**
 * Returns the folder that has the Python package `reef` in it, or null when there is none.
 * SHOAL_REEF_DIR names another folder than the one in the repository.
 */
export function reefFolder(): string | null {
  const chosen = process.env.SHOAL_REEF_DIR?.trim();
  return (chosen ? [path.resolve(chosen)] : besideShoal()).find(folder => existsSync(path.join(folder, "reef", "api.py"))) ?? null;
}

/** Returns the Python to run Reef with: REEF_PYTHON, the virtual environment of that folder, or the one of the system. */
export function reefPython(folder: string): string {
  const virtual = path.join(folder, ".venv", "bin", "python");
  return process.env.REEF_PYTHON?.trim() || (existsSync(virtual) ? virtual : "python3");
}

/** Whether that Reef has a command, for example `chunkstore`. */
export const hasReefCommand = (folder: string, name: string): boolean => existsSync(path.join(folder, "reef", `${name}.py`));
