import { type ChildProcess, spawn } from "node:child_process";
import { cpSync, mkdirSync, readdirSync, rmSync } from "node:fs";
import path from "node:path";

export interface Command {
  terminal: string;
  text: string;
  until?: string;
  timeout?: number;
}

/** Holds what one command printed and when. Times are milliseconds since the command began, `exit` is null while it runs on. */
export interface Take { terminal: string; text: string; folder: string; exit: number | null; ms: number; output: [number, string][] }

export const columns = 124, rows = 26;

const skipped = new Set(["node_modules", ".next", ".agent", ".venv", ".git", "__pycache__", ".pytest_cache"]);

/** Copies the repository without anything that is installed or built, so that a session starts as after a clone. */
export function freshCopy(repository: string, target: string): void {
  rmSync(target, { recursive: true, force: true });
  mkdirSync(target, { recursive: true });
  const copied = (source: string) => !skipped.has(path.basename(source)) && !source.endsWith(".mp4") && !/^\.env(?!\.example)/.test(path.basename(source)) && source !== path.join(repository, "shoal", "data");
  for (const part of ["reef", "shoal", "docs"]) for (const name of readdirSync(path.join(repository, part))) {
    const source = path.join(repository, part, name);
    if (copied(source)) cpSync(source, path.join(target, part, name), { recursive: true, filter: copied });
  }
  for (const name of ["AGENTS.md", "README.md"]) cpSync(path.join(repository, name), path.join(target, name));
}

/** Runs real commands in an interactive bash behind a pseudo-terminal and keeps every byte with its time. */
export class Shell {
  private readonly child: ChildProcess;
  private waiting: ((text: string, at: number) => void) | null = null;
  private folder = "";

  constructor(private readonly name: string, folder: string, environment: NodeJS.ProcessEnv) {
    this.child = spawn("script", ["-qfec", "bash --noprofile --norc -i", "/dev/null"], {
      cwd: folder, stdio: ["pipe", "pipe", "inherit"], detached: true,
      env: { ...environment, TERM: "xterm-256color", PS1: "$ ", PS2: "", PS0: "\\e]133;C\\a", PROMPT_COMMAND: "printf '\\e]133;D;%s;%s\\a' \"$?\" \"${PWD##*/}\"", HISTFILE: "" },
    });
    this.child.stdout!.setEncoding("utf8").on("data", (text: string) => this.waiting?.(text, performance.now()));
  }

  async open(): Promise<void> {
    await this.run({ terminal: this.name, text: `stty cols ${columns} rows ${rows}` });
  }

  run({ terminal, text, until, timeout = 300_000 }: Command): Promise<Take> {
    return new Promise((resolve, reject) => {
      let before = "", printed = "", startedAt = 0;
      const output: [number, string][] = [];
      const timer = setTimeout(() => { this.waiting = null; reject(new Error(`"${text}" did not end: ${printed.slice(-400)}`)); }, timeout);
      const finish = (exit: number | null, at: number, folder: string) => {
        clearTimeout(timer);
        this.waiting = null;
        const take = { terminal, text, folder: this.folder || folder, exit, ms: Math.round(at - startedAt), output };
        this.folder = folder;
        resolve(take);
      };
      const keep = (piece: string, at: number) => {
        const end = piece.match(/\x1b\]133;D;(\d+);([^\x07]*)\x07/);
        const shown = end ? piece.slice(0, end.index) : piece;
        if (shown) output.push([Math.round(at - startedAt), shown]);
        printed += shown;
        if (end) finish(Number(end[1]), at, end[2]!);
        else if (until && new RegExp(until).test(printed)) setTimeout(() => finish(null, at, this.folder), 1_200);
      };
      this.waiting = (piece, at) => {
        if (startedAt) return keep(piece, at);
        before += piece;
        const begin = before.indexOf("\x1b]133;C\x07");
        if (begin < 0) return;
        startedAt = at;
        keep(before.slice(begin + 8), at);
      };
      this.child.stdin!.write(`${text}\n`);
    });
  }

  close = (): Promise<void> => new Promise(resolve => {
    if (this.child.exitCode !== null) return resolve();
    this.child.once("exit", () => resolve());
    this.child.stdin!.write("\x03");
    setTimeout(() => this.child.stdin!.write("exit\n"), 2_500);
    setTimeout(() => { try { process.kill(-this.child.pid!, "SIGKILL"); } catch { resolve(); } }, 12_000).unref();
  });
}
