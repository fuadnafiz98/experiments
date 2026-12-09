import { makeAuthority } from "@wag-workspace/workload";
import type { Workspace } from "@wag-workspace/workspace";
import { makeBackend } from "./backend";

function makeLocalBackend() {
  const origin = new URL(process.env.WORKSPACE_ORIGIN ?? process.env.RENDER_EXTERNAL_URL ?? "http://localhost:3000").origin;
  const sessions = new Map<string, Workspace>();
  return makeBackend(origin, makeAuthority(origin), {
    get: id => sessions.get(id),
    save: (id, workspace) => { sessions.set(id, workspace); },
    prune(cutoff, locked) {
      const expired: string[] = [];
      for (const [id, workspace] of sessions) {
        if (workspace.touched > cutoff || locked.has(id)) continue;
        sessions.delete(id);
        expired.push(workspace.identity.id);
      }
      return expired;
    },
    count: () => sessions.size,
  });
}

const globals = globalThis as typeof globalThis & { wagBackend?: ReturnType<typeof makeLocalBackend> };
export function handleRequest(request: Request) {
  return (globals.wagBackend ??= makeLocalBackend())(request);
}
