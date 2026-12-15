import { execFile } from "node:child_process";
import { existsSync } from "node:fs";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { cacheDir, python, root } from "./paths";

export type McpTool = { name: string; description?: string; inputSchema: Record<string, unknown>; annotations?: Record<string, unknown> };
export type ServerTools = { server: string; tools: McpTool[] };
export type FunctionTool = { type: "function"; function: { name: string; description: string; parameters: Record<string, unknown> } };
export type CatalogTool = McpTool & { server: string; functionName: string };

const loaded = new Map<number, Promise<CatalogTool[]>>();

/** Every tool at a catalog scale, read from the servers' tools/list output. Cached on disk. */
export function catalogTools(scale: number): Promise<CatalogTool[]> {
  let result = loaded.get(scale);
  if (!result) {
    result = load(scale);
    loaded.set(scale, result);
    result.catch(() => loaded.delete(scale));
  }
  return result;
}

async function load(scale: number) {
  const file = join(cacheDir, `tools-scale-${scale}.json`);
  let text: string;
  if (existsSync(file)) text = await readFile(file, "utf8");
  else {
    text = await new Promise<string>((resolve, reject) => {
      execFile(python, ["-I", join(root, "catalog", "export_tools.py"), "--scale", String(scale)], { maxBuffer: 256 * 1024 * 1024 },
        (error, stdout) => error ? reject(error) : resolve(stdout));
    });
    await mkdir(cacheDir, { recursive: true });
    await writeFile(file, text);
  }
  const servers = JSON.parse(text) as ServerTools[];
  return servers.flatMap(({ server, tools }) => tools.map(tool => ({ ...tool, server, functionName: functionName(server, tool.name) })));
}

/** Gateways commonly namespace tools as server__tool to keep names unique. */
export function functionName(server: string, tool: string) {
  return `${server}__${tool}`.replace(/[^a-zA-Z0-9_-]/g, "_").slice(0, 64);
}

export function asFunction(tool: CatalogTool): FunctionTool {
  return { type: "function", function: { name: tool.functionName, description: tool.description ?? "", parameters: tool.inputSchema } };
}

/** A keyword search over names and descriptions, as used by tool-search gateways. */
export function searchTools(tools: CatalogTool[], query: string, limit = 8) {
  const words = query.toLowerCase().split(/[^a-z0-9]+/).filter(word => word.length > 1);
  const stem = (word: string) => word.replace(/(ies|es|s)$/, "");
  return tools
    .map(tool => {
      const name = `${tool.server} ${tool.name}`.toLowerCase().replace(/[_-]/g, " ");
      const description = (tool.description ?? "").toLowerCase();
      const score = words.reduce((total, word) => total + (name.includes(stem(word)) ? 3 : 0) + (description.includes(stem(word)) ? 1 : 0), 0);
      return { tool, score };
    })
    .filter(entry => entry.score > 0)
    .sort((a, b) => b.score - a.score || a.tool.functionName.localeCompare(b.tool.functionName))
    .slice(0, limit)
    .map(({ tool }) => tool);
}
