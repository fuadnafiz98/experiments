/** The branch of the memory that holds the drafts of the agent, see drafts.ts: when it is made and when it goes. */
import type { DatabaseSync } from "node:sqlite";
import type { Id } from "./contract";
import { createParts, namespaceExists } from "./index-writes";
import { sandboxNamespace, singleNamespace } from "./namespaces";
import { enqueue, exclusively } from "./queue";
import { reef } from "./reef";
import { type Route, routeOf, saveRoute, sealedKeyName, sealedName, storedRoute } from "./routing";

const branch = (from: string, to: string) => reef().namespace(to).branchFrom({ source_namespace: from }, { maxRetries: 0 });

/** Makes the branch when the first draft needs it. It shares its rows with the memory until one of them changes. */
export const openSandbox = (db: DatabaseSync): Promise<void> => exclusively(db, singleNamespace.memory, async () => {
  if (storedRoute(db, sandboxNamespace)) return;
  const memory = routeOf(db, singleNamespace.memory);
  const open = `${sandboxNamespace}-${Date.now().toString(36)}`;
  const route: Route = { open, sealed: memory.sealed && sealedName(open) };
  // A company without any record yet starts with an empty copy.
  if (await namespaceExists(memory.open)) {
    await branch(memory.open, route.open);
    if (memory.sealed) await branch(memory.sealed, route.sealed!);
  } else {
    route.sealed = sealedKeyName() && sealedName(open);
    await createParts(db, "memory", route);
  }
  saveRoute(db, sandboxNamespace, route);
});

export const draftIds = (db: DatabaseSync, condition = "1", ...values: string[]) =>
  (db.prepare(`SELECT id FROM memory WHERE drafted_by IS NOT NULL AND ${condition} ORDER BY ts DESC, id`).all(...values) as { id: Id }[]).map(({ id }) => id);

/** Without drafts nobody needs the branch, and a new one starts from the memory of its day. */
export function closeSandboxIfEmpty(db: DatabaseSync): void {
  const route = storedRoute(db, sandboxNamespace);
  if (!route || draftIds(db).length) return;
  db.prepare("DELETE FROM index_namespaces WHERE name = ?").run(sandboxNamespace);
  // In the same lane, so that no earlier write arrives afterwards and creates it again.
  enqueue(db, [{ lane: sandboxNamespace, work: { type: "drop", namespaces: [route.open, ...route.sealed ? [route.sealed] : []] } }]);
}
