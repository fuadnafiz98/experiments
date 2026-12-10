import { discoverOllama, runnerStatus } from "../../../lib/runner";

export async function GET() {
  const status = runnerStatus();
  const ollama = status.ready ? await discoverOllama() : null;
  return Response.json({ ...status, ollamaModels: ollama?.models ?? [] }, {
    headers: { "Cache-Control": "no-store" },
  });
}
