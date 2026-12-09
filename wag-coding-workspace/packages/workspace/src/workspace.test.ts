import assert from "node:assert/strict";
import { test } from "node:test";
import { Effect } from "effect";
import { makeAuthority } from "@wag-workspace/workload";
import { createWorkspace, workspaceTools } from "./index";

test("writes require scoped approval and reject stale edits", async () => {
  const authority = await makeAuthority("https://workspace.example");
  const workspace = createWorkspace();
  authority.register(workspace.identity);
  const files = workspaceTools(workspace, authority);
  const first = await Effect.runPromise(files.propose("README.md", "First replacement"));
  const stale = await Effect.runPromise(files.propose("README.md", "Second replacement"));
  assert.equal(first.status, "pending");
  assert.equal(stale.status, "pending");
  assert.notEqual(workspace.files.get("README.md"), "First replacement");
  authority.update(workspace.identity.id, ["workspace:read"]);
  await assert.rejects(Effect.runPromise(files.review(first.id!, true)), /Scope denied/);
  authority.update(workspace.identity.id, ["workspace:read", "workspace:write"]);
  await Effect.runPromise(files.review(first.id!, true));
  assert.equal(workspace.files.get("README.md"), "First replacement");
  await assert.rejects(Effect.runPromise(files.review(stale.id!, true)), /file changed/);
  await Effect.runPromise(files.review(stale.id!, false));
  assert.equal(workspace.changes.size, 0);
  assert.ok(workspace.audit.some(event => event.action === "Change applied"));
});
