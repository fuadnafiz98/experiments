import { spawn } from "node:child_process";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import options from "../../../harness/options.json";
import { discoverOllama, python, runnerStatus } from "../../../lib/runner";

export const runtime = "nodejs";
let active = 0;

export async function POST(request: Request) {
  if (request.headers.get("sec-fetch-site") === "cross-site" ||
      request.headers.get("content-type")?.split(";")[0] !== "application/json") {
    return Response.json({ error: "Expected a JSON request from the playground." }, { status: 415 });
  }
  const input = await request.json().catch(() => null) as { task?: unknown; model?: unknown } | null;
  const { task, model } = input ?? {};
  const status = runnerStatus();
  if (typeof task !== "string" || !Object.hasOwn(options.tasks, task) ||
      typeof model !== "string" || model.length > 263) {
    return Response.json({ error: "Choose an available task and model." }, { status: 400 });
  }
  if (!status.ready) return Response.json({ error: "Install the Freehand runner before starting a task." }, { status: 503 });
  const ollama = model.startsWith("ollama:") ? await discoverOllama() : null;
  if (model.startsWith("ollama:") && !ollama) {
    return Response.json({ error: "Ollama is unavailable. Start it on the machine running the playground." }, { status: 503 });
  }
  if (ollama ? !ollama.models.includes(model.slice("ollama:".length)) :
      model !== "offline" && !Object.hasOwn(status.models, model)) {
    return Response.json({ error: "Choose an available task and model." }, { status: 400 });
  }
  if (active >= 2) return Response.json({ error: "The playground is busy. Try again in a moment." }, { status: 429 });
  active++;
  let directory: string;
  try {
    directory = await mkdtemp(join(tmpdir(), "freehand-run-"));
  } catch {
    active--;
    return Response.json({ error: "Could not create a temporary workspace." }, { status: 503 });
  }
  const env: NodeJS.ProcessEnv = {
    NODE_ENV: process.env.NODE_ENV,
    PATH: process.env.PATH,
    HTTPS_PROXY: ollama ? undefined : process.env.HTTPS_PROXY,
    HTTP_PROXY: ollama ? undefined : process.env.HTTP_PROXY,
    NO_PROXY: process.env.NO_PROXY,
    SSL_CERT_FILE: process.env.SSL_CERT_FILE,
    FREEHAND_OPENROUTER_API_KEY: model === "offline" || ollama ? undefined : process.env.FREEHAND_OPENROUTER_API_KEY,
    FREEHAND_OLLAMA_API_BASE: ollama?.apiBase,
    TMPDIR: directory,
  };
  const child = spawn(python(), ["-u", resolve("harness/run.py")], { env, stdio: ["pipe", "pipe", "ignore"] });
  const encoder = new TextEncoder();
  let stopped = false;
  let closed = false;
  let cancelled = false;
  let forceStop: ReturnType<typeof setTimeout> | undefined;
  const stop = () => {
    if (stopped || closed) return;
    stopped = true;
    child.kill("SIGTERM");
    forceStop = setTimeout(() => child.kill("SIGKILL"), 1500);
  };
  const abort = () => {
    cancelled = true;
    stop();
  };
  const timer = setTimeout(stop, 90000);
  request.signal.addEventListener("abort", abort, { once: true });
  if (request.signal.aborted) abort();

  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      const error = (text: string) => {
        if (!cancelled) controller.enqueue(encoder.encode(JSON.stringify({ type: "error", text }) + "\n"));
      };
      child.stdout.on("data", (chunk: Buffer) => {
        if (!closed && !cancelled && !stopped) controller.enqueue(chunk);
      });
      child.stdin.on("error", () => {});
      child.on("error", () => { error("Could not start the Freehand runner."); });
      child.once("close", (_code, signal) => {
        closed = true;
        active--;
        clearTimeout(timer);
        clearTimeout(forceStop);
        request.signal.removeEventListener("abort", abort);
        void rm(directory, { recursive: true, force: true }).catch(() => {});
        if (!cancelled && !request.signal.aborted) {
          if (stopped || signal) error("The run timed out or was stopped.");
          controller.close();
        }
      });
      child.stdin.end(JSON.stringify({ task, model }) + "\n");
    },
    cancel: abort,
  });
  return new Response(stream, {
    headers: {
      "Content-Type": "application/x-ndjson; charset=utf-8",
      "Cache-Control": "no-store",
      "X-Accel-Buffering": "no",
    },
  });
}
