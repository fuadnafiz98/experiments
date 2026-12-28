import { execFile } from "node:child_process";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { promisify } from "node:util";

export const runtime = "nodejs";
const execute = promisify(execFile);
const dataRoot = () => path.resolve(/*turbopackIgnore: true*/ process.env.RAG_DATA_DIR || ".rag-data");
const acceptedModels = ["nvidia/nemotron-3.5-lightning:free", "meta/muse-ember-1.1:free"];
async function readJson(file: string, fallback: unknown) {
  try {
    return JSON.parse(await readFile(file, "utf8"));
  } catch {
    return fallback;
  }
}

export async function GET(request: Request) {
  const root = dataRoot();
  const benchmark = path.join(root, "benchmark");
  const caseId = new URL(request.url).searchParams.get("case");
  if (caseId) {
    if (!/^[a-z0-9-]{1,80}$/.test(caseId)) return Response.json([], { status: 400 });
    const output = await readJson(path.join(benchmark, "examples", caseId + ".json"), []);
    return Response.json(output);
  }
  const [cases, summary] = await Promise.all([
    readJson(path.join(root, "cases.json"), []),
    readJson(path.join(benchmark, "summary.json"), { metrics: [] }),
  ]);
  return Response.json({ cases, summary, live: Boolean(process.env.OPENROUTER_API_KEY) });
}

export async function POST(request: Request) {
  const data = await request.json().catch(() => null);
  const question = typeof data?.question === "string" ? data.question.trim() : "";
  const model = data?.model;
  if (!question || question.length > 1500 || (model && !acceptedModels.includes(model))) {
    return Response.json({ error: "Enter a question and choose a supported model." }, { status: 400 });
  }
  if (model && !process.env.OPENROUTER_API_KEY) {
    return Response.json({ error: "Set OPENROUTER_API_KEY in the server environment to enable live answers." }, { status: 400 });
  }
  const args = ["-m", "enterprise.cli"];
  if (process.env.RAG_EMBED_CACHE) args.push("--cache", process.env.RAG_EMBED_CACHE);
  args.push("ask", path.join(dataRoot(), "index"), "--", question);
  if (model) args.splice(args.indexOf("--"), 0, "--model", model, "--citation-chain");
  try {
    const { stdout } = await execute(process.env.RAG_PYTHON || "python3", args, {
      cwd: process.cwd(), timeout: 240_000, maxBuffer: 2 * 1024 * 1024,
      env: { ...process.env, OPENBLAS_NUM_THREADS: "1" },
    });
    return Response.json(JSON.parse(stdout));
  } catch (error) {
    const detail = error instanceof Error && "stderr" in error ? String(error.stderr).trim() : "";
    const missing = detail.includes("No such file or directory") || detail.includes("No module named");
    return Response.json({
      error: missing ? "The corpus index or Python dependencies are missing. See the project README for setup." :
        "The comparison did not complete. Check the pipeline logs and provider configuration.",
    }, { status: 503 });
  }
}
