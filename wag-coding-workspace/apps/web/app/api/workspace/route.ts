import { session } from "../../../lib/server";

export async function GET(request: Request) {
  const workspace = await session();
  if (!workspace) return new Response(null, { status: 401 });
  const path = new URL(request.url).searchParams.get("path") ?? "";
  const contents = workspace.files.get(path);
  return contents === undefined
    ? Response.json({ error: "File not found" }, { status: 404 })
    : Response.json({ path, contents }, { headers: { "Cache-Control": "no-store" } });
}
