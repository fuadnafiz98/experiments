import { randomUUID } from "node:crypto";
import { cookies } from "next/headers";
import { makeAuthority } from "@wag-workspace/workload";
import { createWorkspace, type Workspace } from "@wag-workspace/workspace";
import { modelConfig } from "./model";

const globals = globalThis as typeof globalThis & {
  codingWorkspace?: { authority: ReturnType<typeof makeAuthority>; sessions: Map<string, Workspace> };
};
const origin = new URL(process.env.WORKSPACE_ORIGIN ?? process.env.RENDER_EXTERNAL_URL ?? "http://localhost:3000").origin;

export const state = globals.codingWorkspace ??= { authority: makeAuthority(origin), sessions: new Map() };

export async function session(create = false) {
  const jar = await cookies();
  const id = jar.get("coding_workspace_session")?.value;
  const existing = id ? state.sessions.get(id) : undefined;
  if (existing && existing.touched > Date.now() - 86400000) {
    existing.touched = Date.now();
    return existing;
  }
  if (!create) return null;
  const authority = await state.authority;
  for (const [key, workspace] of state.sessions) {
    if (workspace.touched < Date.now() - 86400000) {
      authority.unregister(workspace.identity.id);
      state.sessions.delete(key);
    }
  }
  if (state.sessions.size >= 300) return null;
  const key = randomUUID();
  const workspace = createWorkspace();
  authority.register(workspace.identity);
  state.sessions.set(key, workspace);
  jar.set("coding_workspace_session", key, { httpOnly: true, sameSite: "strict", secure: origin.startsWith("https:"), path: "/", maxAge: 86400 });
  return workspace;
}

export function acceptsJson(request: Request) {
  return request.headers.get("sec-fetch-site") !== "cross-site"
    && request.headers.get("content-type")?.split(";")[0] === "application/json";
}

export function snapshot(workspace: Workspace, allowed: readonly string[]) {
  const config = modelConfig();
  return { identity: workspace.identity, allowed, paths: [...workspace.files.keys()],
    changes: [...workspace.changes.values()], audit: workspace.audit,
    mode: config.mode,
    model: config.mode === "live" ? config.modelId : undefined };
}
