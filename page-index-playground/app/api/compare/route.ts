import { compare, type Provider } from "../../../lib/retrieval";

export async function POST(request: Request) {
  const data = await request.json().catch(() => null);
  if (!data || typeof data.question !== "string" || !data.question.trim() || data.question.length > 2000 ||
      !["offline", "openai", "openrouter", "ollama"].includes(data.provider) ||
      !["exact", "qdrant", "chroma"].includes(data.backend) ||
      !Number.isInteger(data.limit) || data.limit < 3 || data.limit > 10 ||
      !Number.isInteger(data.chunkSize) || data.chunkSize < 180 || data.chunkSize > 600) {
    return Response.json({ error: "Enter a question and choose valid retrieval settings." }, { status: 400 });
  }
  return Response.json(await compare({
    question: data.question.trim(), caseId: typeof data.caseId === "string" ? data.caseId : undefined,
    provider: data.provider as Provider, backend: data.backend, limit: data.limit, chunkSize: data.chunkSize,
  }));
}
