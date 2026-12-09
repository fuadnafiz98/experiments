import { workspaceTools } from "@wag-workspace/workspace";
import { Effect } from "effect";
import { acceptsJson, session, snapshot, state } from "../../../lib/server";

export async function POST(request: Request) {
  if (!acceptsJson(request)) return new Response(null, { status: 415 });
  const workspace = await session();
  if (!workspace) return new Response(null, { status: 401 });
  const data = await request.json().catch(() => null);
  if (typeof data?.id !== "string" || typeof data?.apply !== "boolean") {
    return Response.json({ error: "Invalid review request" }, { status: 400 });
  }
  const authority = await state.authority;
  const result = await Effect.runPromise(Effect.result(workspaceTools(workspace, authority).review(data.id, data.apply)));
  if (result._tag === "Failure") return Response.json({ error: result.failure.message }, { status: 409 });
  return Response.json(snapshot(workspace, authority.allowed(workspace.identity.id)));
}
