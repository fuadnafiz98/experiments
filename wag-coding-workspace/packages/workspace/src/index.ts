import { randomUUID } from "node:crypto";
import { Effect } from "effect";
import type { Audit, Authority, Identity, Scope } from "@wag-workspace/workload";
import { sampleFiles } from "./sample";

export type Change = { id: string; path: string; before: string | null; after: string };
export type Workspace = {
  identity: Identity;
  files: Map<string, string>;
  changes: Map<string, Change>;
  audit: Audit[];
  touched: number;
};

export function createWorkspace(): Workspace {
  return {
    identity: { id: randomUUID(), name: "Coding Agent" },
    files: new Map(Object.entries(sampleFiles)), changes: new Map(), audit: [], touched: Date.now(),
  };
}

function record(workspace: Workspace, action: string, detail: string) {
  workspace.audit = [{ action, detail, time: new Date().toISOString() }, ...workspace.audit].slice(0, 60);
}

export function workspaceTools(workspace: Workspace, authority: Authority) {
  const authorize = (scope: Scope) => authority.authorize(workspace.identity, scope, (action, detail) => record(workspace, action, detail));
  return {
    list: () => Effect.as(authorize("workspace:read"), [...workspace.files.keys()]),
    read: (path: string) => Effect.map(authorize("workspace:read"), () => {
      record(workspace, "File read", path);
      return workspace.files.get(path) ?? null;
    }),
    propose: (path: string, contents: string) => Effect.gen(function* () {
      yield* authorize("workspace:read");
      if (!/^(?:[\w-][\w.-]*\/)*[\w-][\w.-]*$/.test(path) || path.length > 160 || contents.length > 24000 || workspace.changes.size >= 24) {
        return yield* Effect.fail(new Error("Invalid file path, file size, or proposal limit"));
      }
      const before = workspace.files.get(path) ?? null;
      const storedChars = [...workspace.files.values()].reduce((total, file) => total + file.length, 0)
        + [...workspace.changes.values()].reduce((total, change) => total + (change.before?.length ?? 0) + change.after.length, 0);
      if (storedChars + (before?.length ?? 0) + contents.length > 240000) {
        return yield* Effect.fail(new Error("Workspace size limit reached"));
      }
      if (contents === before) return { status: "unchanged" as const, path };
      const change = { id: randomUUID(), path, before, after: contents };
      workspace.changes.set(change.id, change);
      record(workspace, "Change proposed", path);
      return { status: "pending" as const, id: change.id, path };
    }),
    review: (id: string, apply: boolean) => Effect.gen(function* () {
      const initial = workspace.changes.get(id);
      if (!initial) return yield* Effect.fail(new Error("Proposal no longer exists"));
      if (apply) {
        yield* authorize("workspace:write");
        if (!workspace.changes.has(id) || (workspace.files.get(initial.path) ?? null) !== initial.before) {
          return yield* Effect.fail(new Error("The file changed after this proposal was created"));
        }
        workspace.files.set(initial.path, initial.after);
      }
      workspace.changes.delete(id);
      record(workspace, apply ? "Change applied" : "Change discarded", initial.path);
    }),
  };
}
