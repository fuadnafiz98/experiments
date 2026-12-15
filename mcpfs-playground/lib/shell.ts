import { execFile } from "node:child_process";
import { mountPoint } from "./paths";

/**
 * The mcpfs agent gets one tool: a shell whose working directory is the mount.
 * Commands are limited to reading the mount and running mounted tools. Pipes
 * between allowed programs are fine; redirection, command substitution,
 * background jobs and command lists are rejected.
 */
const programs = new Set(["ls", "cat", "head", "tail", "grep", "wc", "sort", "uniq", "cut", "tr", "jq", "getfattr", "echo", "printf", "search", "./search", "find"]);
const outputLimit = 6000;

export function checkCommand(command: string): string | null {
  if (command.length > 2000) return "Commands are limited to 2,000 characters.";
  if (/[;&<>`\n]|\$\(|\|\|/.test(command)) return "Use one command or a pipeline. Lists, redirection and substitution are not available.";
  for (const segment of splitPipeline(command)) {
    const program = segment.trim().split(/\s+/)[0] ?? "";
    if (!program) return "Each side of a pipe needs a command.";
    const tool = /^(\.\/)?([a-z0-9][a-z0-9_.-]*\/)?tools\/[^/\s]+$/i.test(program);
    if (!programs.has(program) && !tool) return `${program} is not available. Use ls, cat, grep, search, or a script under tools/.`;
    if (program === "find" && /-(exec|delete|ok)/.test(segment)) return "find can only list paths here.";
  }
  if (/(^|\s)\.\.(\/|\s|$)|(^|\s)\//.test(command)) return "Stay inside the mount. Use relative paths.";
  return null;
}

function splitPipeline(command: string) {
  const parts: string[] = [];
  let current = "";
  let quote = "";
  for (const char of command) {
    if (quote) { if (char === quote) quote = ""; current += char; continue; }
    if (char === "'" || char === "\"") { quote = char; current += char; continue; }
    if (char === "|") { parts.push(current); current = ""; continue; }
    current += char;
  }
  parts.push(current);
  return parts;
}

export type ShellResult = { output: string; exitCode: number };

export function runShell(command: string, cwd = mountPoint): Promise<ShellResult> {
  const problem = checkCommand(command);
  if (problem) return Promise.resolve({ output: problem, exitCode: 126 });
  const normalized = command.replace(/(^|\|\s*)search\b/g, "$1./search");
  return new Promise(resolve => {
    execFile("bash", ["--noprofile", "--norc", "-o", "pipefail", "-c", normalized], {
      cwd, timeout: 15_000, maxBuffer: 4 * 1024 * 1024,
      env: { NODE_ENV: process.env.NODE_ENV, PATH: "/usr/local/bin:/usr/bin:/bin", LANG: "C.UTF-8" },
    }, (error, stdout, stderr) => {
      const exitCode = error ? (typeof error.code === "number" ? error.code : 1) : 0;
      resolve({ output: clip(stdout + (stderr ? (stdout ? "\n" : "") + stderr : "")), exitCode });
    });
  });
}

export function clip(text: string, limit = outputLimit) {
  if (text.length <= limit) return text;
  return text.slice(0, limit) + `\n[output truncated: ${text.length - limit} more characters. Narrow the command, for example with head or grep.]`;
}

/** Run one mounted tool with a JSON object, without a shell. Used by the gateway modes. */
export function runMountedTool(server: string, tool: string, input: unknown): Promise<ShellResult> {
  const path = `${mountPoint}/${server}/tools/${tool}`;
  return new Promise(resolve => {
    execFile(path, [JSON.stringify(input ?? {})], {
      timeout: 15_000, maxBuffer: 4 * 1024 * 1024, env: { NODE_ENV: process.env.NODE_ENV, PATH: "/usr/local/bin:/usr/bin:/bin" },
    }, (error, stdout, stderr) => {
      const exitCode = error ? (typeof error.code === "number" ? error.code : 1) : 0;
      resolve({ output: clip(stdout || stderr), exitCode });
    });
  });
}
