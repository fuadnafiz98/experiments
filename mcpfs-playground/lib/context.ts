import { existsSync } from "node:fs";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { fixedContext } from "./agent";
import { cacheDir } from "./paths";

/** Catalog sizes for the context comparison. Scales above 2 are measured from tools/list output only. */
export const contextScales = [1, 2, 3, 5, 10];
export type ContextRow = { scale: number; services: number; tools: number; mcpfs: number; search: number; gateway: number };

export async function contextTable(): Promise<ContextRow[]> {
  const file = join(cacheDir, "context.json");
  if (existsSync(file)) return JSON.parse(await readFile(file, "utf8"));
  const rows: ContextRow[] = [];
  for (const scale of contextScales) {
    const [mcpfs, search, gateway] = await Promise.all([fixedContext("mcpfs", scale), fixedContext("search", scale), fixedContext("gateway", scale)]);
    rows.push({ scale, services: gateway.servers, tools: gateway.toolCount, mcpfs: mcpfs.fixedTokens, search: search.fixedTokens, gateway: gateway.fixedTokens });
  }
  await mkdir(cacheDir, { recursive: true });
  await writeFile(file, JSON.stringify(rows));
  return rows;
}
