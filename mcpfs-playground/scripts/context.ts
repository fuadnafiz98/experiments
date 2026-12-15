/** Print the fixed context each mode sends before the first tool call, for catalogs of 1,853 to 18,530 tools. */
import { contextTable } from "../lib/context";

const rows = await contextTable();
const fmt = (n: number) => n.toLocaleString("en-US");
console.log("| Tools | Servers | mcpfs | Gateway, tool search | Gateway, all tools |");
console.log("| --- | --- | --- | --- | --- |");
for (const row of rows) console.log(`| ${fmt(row.tools)} | ${row.services} | ${fmt(row.mcpfs)} | ${fmt(row.search)} | ${fmt(row.gateway)} |`);
console.log("\nTokens counted with o200k_base over the system prompt and tool definitions.");
