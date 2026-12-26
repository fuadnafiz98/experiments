/** Accept only same-site JSON requests from the playground pages. */
export async function jsonRequest<T>(request: Request): Promise<T | Response> {
  if (request.headers.get("sec-fetch-site") === "cross-site" || request.headers.get("content-type")?.split(";")[0] !== "application/json") {
    return Response.json({ error: "Expected a JSON request from the playground." }, { status: 415 });
  }
  const body = await request.json().catch(() => null);
  if (!body || typeof body !== "object") return Response.json({ error: "Expected a JSON object." }, { status: 400 });
  return body as T;
}
