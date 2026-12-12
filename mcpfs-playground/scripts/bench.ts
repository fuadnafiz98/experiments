/**
 * Run the playground tasks in each mode and print a comparison.
 *
 *   npm run bench -- --model offline
 *   npm run bench -- --model openrouter:openrouter/free --task invoice
 *   npm run bench -- --model ollama:qwen3:8b --modes mcpfs,search
 *
 * The catalog must be mounted first (npm run mount, or let --scale mount it).
 */
import { mkdir, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { runAgent, type Metrics, type RunEvent } from "../lib/agent";
import { isMounted, mountStatus, startMount, stopMount } from "../lib/mount";
import { root } from "../lib/paths";
import { tasks, type Mode, type TaskId } from "../lib/tasks";

const args = process.argv.slice(2);
const option = (name: string, fallback: string) => {
  const index = args.indexOf(`--${name}`);
  return index >= 0 && args[index + 1] ? args[index + 1] : fallback;
};
const model = option("model", "offline");
const scale = Number(option("scale", "1"));
const taskIds = option("task", Object.keys(tasks).join(",")).split(",") as TaskId[];
const modeIds = option("modes", "mcpfs,search,gateway").split(",") as Mode[];
const verbose = args.includes("--verbose");

type Row = { task: TaskId; mode: Mode; correct: boolean | null; error?: string; metrics?: Metrics; fixedTokens: number };

async function main() {
  let mountedHere = false;
  if (!isMounted() || mountStatus().scale !== scale) {
    console.error(`Mounting the catalog at scale ${scale}...`);
    await startMount(scale);
    mountedHere = true;
  }
  const rows: Row[] = [];
  try {
    for (const task of taskIds) {
      if (!(task in tasks)) throw new Error(`Unknown task ${task}. Choose from ${Object.keys(tasks).join(", ")}.`);
      for (const mode of modeIds) {
        const row: Row = { task, mode, correct: null, fixedTokens: 0 };
        await runAgent({
          task, mode, model, scale,
          emit: (event: RunEvent) => {
            if (event.type === "start") row.fixedTokens = event.fixedTokens;
            if (event.type === "finish") { row.correct = event.correct; row.metrics = event.metrics; }
            if (event.type === "error") { row.error = event.text; row.metrics = event.metrics; }
            if (verbose && event.type === "call") console.error(`  [${mode}] ${event.name} ${event.input}`);
            if (verbose && event.type === "warning") console.error(`  [${mode}] warning: ${event.text}`);
          },
        });
        rows.push(row);
        const m = row.metrics;
        console.error(`${task.padEnd(12)} ${mode.padEnd(8)} ${row.error ? "error: " + row.error.slice(0, 120) : row.correct ? "correct" : "wrong"}${m ? `  ${m.turns} turns, ${m.promptTokens.toLocaleString("en-US")} input tokens` : ""}`);
      }
    }
  } finally {
    if (mountedHere) await stopMount();
  }

  const fmt = (n?: number) => n === undefined ? "–" : n.toLocaleString("en-US");
  const lines = [
    `Model: ${model} · catalog scale ${scale}${model === "offline" ? " · token counts estimated with o200k_base" : ""}`,
    "",
    "| Task | Mode | Result | Turns | Tool calls | Input tokens | Largest request | Fixed context |",
    "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ...rows.map(row => `| ${row.task} | ${row.mode} | ${row.error ? "error" : row.correct ? "correct" : "wrong"} | ${fmt(row.metrics?.turns)} | ${fmt(row.metrics?.toolCalls)} | ${fmt(row.metrics?.promptTokens)} | ${fmt(row.metrics?.peakPromptTokens)} | ${fmt(row.fixedTokens)} |`),
  ];
  console.log(lines.join("\n"));
  await mkdir(join(root, "results"), { recursive: true });
  const file = join(root, "results", `${new Date().toISOString().replace(/[:.]/g, "-")}-${model.replace(/[^a-z0-9.-]+/gi, "_")}.json`);
  await writeFile(file, JSON.stringify({ model, scale, rows }, null, 2));
  console.error(`\nSaved ${file}`);
}

main().catch(error => { console.error(error instanceof Error ? error.message : error); process.exit(1); });
