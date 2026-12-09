import { scopes, type Scope } from "@wag-workspace/workload";
import { acceptsJson, session, snapshot, state } from "../../../lib/server";

export async function GET() {
  const workspace = await session(true);
  if (!workspace) return Response.json({ error: "Workspace capacity reached" }, { status: 503 });
  const authority = await state.authority;
  return Response.json(snapshot(workspace, authority.allowed(workspace.identity.id)), {
    headers: { "Cache-Control": "no-store" },
  });
}

export async function PATCH(request: Request) {
  if (!acceptsJson(request)) return new Response(null, { status: 415 });
  const workspace = await session();
  if (!workspace) return new Response(null, { status: 401 });
  const data = await request.json().catch(() => null);
  if (!Array.isArray(data?.allowed) || !data.allowed.every((scope: Scope) => scopes.includes(scope))) {
    return Response.json({ error: "Invalid scopes" }, { status: 400 });
  }
  const authority = await state.authority;
  authority.update(workspace.identity.id, data.allowed);
  workspace.audit = [{ action: "Policy updated", detail: data.allowed.join(", ") || "All scopes revoked", time: new Date().toISOString() }, ...workspace.audit].slice(0, 60);
  return Response.json(snapshot(workspace, authority.allowed(workspace.identity.id)));
}
